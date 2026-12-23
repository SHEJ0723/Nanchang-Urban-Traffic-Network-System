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

## 统一响应格式

```json
{"code": 0, "message": "ok", "data": [...], "meta": {"batch_id": "B20261014-01", "stat_date": "2026-10-14", "data_time": "...", "source_version": "SYNTH-V1", "synthetic": true}}
```

所有业务查询使用 `PRAGMA query_only = ON` 只读连接；仅 `/api/qa/ask` 与 `/api/qa/feedback` 写 `qa_log` 表。

## 接口清单（16 个业务端点）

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

## 调用示例

```bash
curl "http://127.0.0.1:8000/api/traffic/map?hour=8"
curl -X POST "http://127.0.0.1:8000/api/qa/ask" -H "Content-Type: application/json" -d "{\"question\":\"早高峰哪条路最堵？\"}"
```

## 测试

```bash
python3 D:/实验项目/04_测试/test_api.py
```
结果写入 `04_测试/api_test_result.json`（2026-12-23 实测 18/18 通过，单次响应 3–42 ms）。

## 与前端联调（已完成）

前端已通过 `01_前端/js/api-client.js` 接入本 API：6 个页面全部异步取数，字段由 `normalizeMap` / `normalizeTrend` 统一映射；服务不可用时 2.5s 超时并自动降级到 `mock-data.js` 离线演示。
契约测试：`node D:/实验项目/04_测试/test_frontend_contract.js`（7/7 通过），后端接口测试 `python3 D:/实验项目/04_测试/test_api.py`（18/18 通过）。
