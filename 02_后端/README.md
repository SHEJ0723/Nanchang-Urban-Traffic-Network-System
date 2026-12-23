# 02_后端 · 数据层与清洗入库（V1.0）

## 技术方案（已确认选项）

- **数据来源**：公开静态下载＋合成（官方公开文件来自江西省交通运输厅「交通出行数据」；轨迹与刷卡明细为固定种子合成）
- **数据形态**：静态批量＋批次重跑（batch_id 幂等）
- **技术栈**：Python 3.14（Anaconda，标准库 sqlite3 + xlrd）+ SQLite；REST 服务使用 FastAPI（见 `api/`）

## 文件说明

| 文件 | 职责 |
|---|---|
| `config.py` | 路径、批次、随机种子、18 条南昌路段字典、拥堵阈值、官方数据源清单 |
| `db_schema.sql` | SQLite 分层建表 DDL（ODS/DWD/DWS/ADS + 维度表 + 索引） |
| `generate_synthetic.py` | 固定种子合成轨迹与刷卡 CSV，注入可控异常，输出 SHA-256 清单 |
| `ingest_public.py` | 官方公开 Excel/图片登记与入库（过滤南昌数据、丢弃联系人电话） |
| `clean_and_load.py` | CL-01~CL-08 清洗校验、对账等式、质量报告与批次审计 |
| `compute_metrics.py` | DWS 路段小时指标、OD 矩阵、ADS 拥堵排名 |
| `run_pipeline.py` | 一键顺序执行全流程（支持 `--skip-generate` / `--reset` 幂等覆盖） |
| `export_table_dict.py` | 从 SQLite 实库导出 21 张表的结构字典 `00_项目文档/数据库表结构字典.md`（供 RAG 知识库使用） |
| `rag_index.py` | 离线知识库切片与 256 维 TF-IDF 向量索引（9 份文档 / 245 切片，含表结构字典 22 片） |
| `api/` | FastAPI REST 服务（18 端点）与智能问答，详见 `api/README.md` |
| `database/nanchang_traffic.db` | 生成的 SQLite 数据库 |

## 运行方式

```bash
cd D:/实验项目/02_后端
python3 run_pipeline.py            # 全流程
python3 run_pipeline.py --skip-generate  # 复用已有 CSV 重跑清洗与指标
python3 export_table_dict.py       # 重新导出 21 张表结构字典
python3 rag_index.py               # 重建 RAG 知识库与向量索引
```

## 数据库分层

```
ods_source_manifest / ods_trajectory / ods_card_trip / ods_bus_line / ods_bus_station / ods_metro_station
        ↓ CL-01~CL-08 清洗 + 对账
dim_road_segment / dim_zone / dwd_trajectory_clean / dwd_flow_volume / dwd_quality_report / dwd_batch_audit
        ↓ 指标计算
dws_segment_hourly / dws_od_matrix
        ↓
ads_congestion_rank / ads_batch_summary
```

## 实测结果（批次 B20261014-01，2026-12-23）

| 项目 | 结果 |
|---|---|
| 轨迹对账 | `102000 = 99322（输出）+ 960（剔除）+ 1718（隔离）`，通过 |
| CL-01 主键重复 | 隔离 1718 |
| CL-02 时间戳异常 | 剔除 296 |
| CL-03 坐标越界 | 剔除 140 |
| CL-04 漂移速度 | 剔除 250 |
| CL-05 速度极值 | 剔除 274 |
| CL-06 路网几何无效 | 0 |
| CL-07 刷卡时序异常 | 剔除 200 |
| CL-08 敏感字段原文检出 | 0 |
| 15 分钟流量窗口 | 1728 行（18 路段 × 96 窗口） |
| DWS 小时指标 / ADS 排名 | 432 / 432 行 |
| DWS OD 矩阵 | 1536 行 |
| 官方公开数据 | 南昌公交 161 条、南昌客运站 8 个、地铁关键站点 18 条 |

> 说明：异常注入与规则命中数量不完全相等，因采用「首条命中规则决定处理方式」的顺序清洗，部分异常样本先被前序规则截获；详细命中数见 `dwd_quality_report`。

## 合规说明

- 官方公开文件原件与 SHA-256 保存在 `03_数据/raw/` 与 `ods_source_manifest`；
- 客运站仅导入名称与地址，联系人与电话未导入、未落库；
- 轨迹与刷卡为合成数据，车辆/卡片标识为模拟代号，不含真实个人信息。
