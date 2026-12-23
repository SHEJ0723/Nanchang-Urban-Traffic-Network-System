# REST API 接口文档（V1.0）

## 启动方式

```bash
/d/Anacondapath/python.exe D:/实验项目/02_后端/api/start.py
# 或：cd D:/实验项目/02_后端 && /d/Anacondapath/python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

- 服务地址：`http://127.0.0.1:8000`（根路径自动跳转到 `/docs`）
- Swagger 交互文档：`http://127.0.0.1:8000/docs`，静态资源已本地化至 `api/static/swagger/`，**完全离线可用**，不依赖境外 CDN
- 启动时会执行 `db_schema.sql`（CREATE IF NOT EXISTS）确保表结构齐全
- 运行依赖：Anaconda Python 3.14.6（FastAPI 0.141.1 / Uvicorn 0.52.4 / Pydantic 2.13.4）
- 完整启动手册（环境要求、从零重建、验证清单、故障排查）见 `00_项目文档/项目启动文档.md`

## 统一响应格式

```json
{"code": 0, "message": "ok", "data": [...], "meta": {"batch_id": "B20261014-01", "stat_date": "2026-10-14", "data_time": "...", "source_version": "SYNTH-V1", "synthetic": true}}
```

所有业务查询使用 `PRAGMA query_only = ON` 只读连接；仅 `/api/qa/ask` 与 `/api/qa/feedback` 写 `qa_log` 表。

## 接口清单（18 个业务端点）

| 方法 | 路径 | 主要参数 | 对应前端页面 |
|---|---|---|---|
| GET | `/api/health` | — | 服务状态与批次总览 |
| GET | `/api/segments` | `district`、`road_class` | 路段查询 |
| GET | `/api/traffic/map` | `hour`(0–23)、`stat_date` | 态势大屏地图、路段查询 |
| GET | `/api/traffic/hourly` | `segment_id`、`hour`、`start_hour`、`end_hour` | 路段查询详情 |
| GET | `/api/traffic/trend` | — | 大屏 24h 趋势、拥堵分析 |
| GET | `/api/congestion/rank` | `hour`、`top_n` | 大屏 TOP8、拥堵分析 |
| GET | `/api/congestion/level-share` | `hour` | 等级构成环形图 |
| GET | `/api/congestion/alarms` | `hour`、`threshold`(默认1.8) | 告警列表 |
| GET | `/api/transit/routes` | `keyword`、`limit` | 公共交通查询（官方公开数据） |
| GET | `/api/transit/stations` | `kind=metro\|bus` | 地铁/客运站（官方公开数据） |
| GET | `/api/od/matrix` | `period=am\|noon\|pm` | OD 热力矩阵 |
| GET | `/api/od/flows` | `period`、`top_n` | 主要流向与跨江构成 |
| GET | `/api/quality/summary` | — | 数据质量页面 |
| POST/GET | `/api/qa/ask` | POST JSON `{"question":"..."}` / GET `?question=` | 智能问答 |
| POST | `/api/qa/feedback` | `{"question_id":1,"rating":"up"}` | 问答反馈 |
| GET | `/api/qa/logs` | `limit` | 问答日志审计 |
| GET | `/api/qa/kb` | — | 知识库索引元信息与切片统计 |
| POST | `/api/qa/reindex` | — | 离线全量重建知识库切片与向量索引 |

## 调用示例

```bash
curl "http://127.0.0.1:8000/api/traffic/map?hour=8"
curl -X POST "http://127.0.0.1:8000/api/qa/ask" -H "Content-Type: application/json" -d "{\"question\":\"早高峰哪条路最堵？\"}"
```

## 测试

```bash
python3 D:/实验项目/04_测试/test_api.py
/d/Anacondapath/python.exe D:/实验项目/04_测试/eval_qa.py
/d/Anacondapath/python.exe D:/实验项目/04_测试/eval_rag_threshold.py
```
结果写入 `04_测试/api_test_result.json`（18/18 通过）与 `04_测试/qa_eval_result.json`（25 题评测：意图/要点/引用/拒答均 1.000，幻觉率 0，平均约 27 ms（19–29 ms 波动））；21 张表专项评测见 `04_测试/qa_schema_eval_result.json`（44/44 通过）。

## 智能问答 RAG 实现（方案 A）

- 离线知识库：`python3 02_后端/export_table_dict.py` 导出 21 张表结构字典；`python3 02_后端/rag_index.py` 从 **9 份真实项目文档**切片（260 字/重叠 40 字；表结构字典按单表切片共 22 片），构建 `hash-tfidf-zh256-v1` 256 维向量索引，共 **245 个切片**，写入 `qa_knowledge_doc` / `qa_embedding` / `qa_index_meta`；模型或文档变更时全量重建。
- 问答链路（`api/qa.py`）：输入脱敏 → 越界拒答 → 意图路由（doc/data/hybrid/refuse）→ RAG 召回与关键词重排（`MIN_SCORE=0.30`）或 8 个白名单参数化只读模板 → 带 `[n]` 引用生成 → 无依据数值输出校验 → 写 `qa_log`。
- 评测集：`03_数据/qa_eval_cases.json` 共 25 题，导入 `qa_eval_case` 表。

## 与前端联调（已完成）

前端已通过 `01_前端/js/api-client.js` 接入本 API：6 个页面全部异步取数，字段由 `normalizeMap` / `normalizeTrend` 统一映射；服务不可用时 2.5s 超时并自动降级到 `mock-data.js` 离线演示。
契约测试：`node D:/实验项目/04_测试/test_frontend_contract.js`（7/7 通过），后端接口测试 `python3 D:/实验项目/04_测试/test_api.py`（18/18 通过）。
