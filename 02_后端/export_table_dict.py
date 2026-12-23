# -*- coding: utf-8 -*-
"""
export_table_dict.py —— 从 SQLite 实际库导出 21 张表的结构字典（供 RAG 知识库使用）

特点：
- 表名、字段、类型、主键、索引、行数全部从数据库实时读取，不手工抄写，保证与库一致；
- 分层、用途与字段说明为人工维护的元数据，写在 TABLE_META 中；
- 输出 Markdown 到 00_项目文档/数据库表结构字典.md，每张表一个小节，便于 rag_index 切片与引用溯源。
"""
import sqlite3
import re
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config as cfg

OUT_PATH = cfg.PROJECT_ROOT / "00_项目文档" / "数据库表结构字典.md"

# 层的展示顺序：ODS -> 维度 -> DWD -> DWS -> ADS -> 智能问答
LAYER_ORDER = ["ODS 原始层", "维度层", "DWD 明细与质量层", "DWS 汇总层", "ADS 应用层", "QA 智能问答资产"]

# 21 张表的元数据：表名 -> (分层, 用途, {字段: 说明})
TABLE_META = {
    "ods_source_manifest": ("ODS 原始层", "数据源登记表，记录官方公开数据的来源 URL、SHA-256 与下载时间，用于留痕复核", {
        "source_id": "自增主键",
        "source_name": "数据源名称",
        "publisher": "发布机构",
        "file_name": "原始文件名",
        "source_url": "文件下载地址",
        "page_url": "发布页面地址",
        "sha256": "文件 SHA-256 校验值",
        "file_bytes": "文件字节数",
        "fetched_at": "下载时间",
        "note": "备注",
    }),
    "ods_trajectory": ("ODS 原始层", "合成车辆轨迹原始表，不含真实车牌，vehicle_hash 为带盐哈希", {
        "row_id": "自增行号",
        "batch_id": "批次号",
        "vehicle_hash": "车辆带盐哈希（不可逆）",
        "ts": "采样时间",
        "lon": "经度",
        "lat": "纬度",
        "speed": "瞬时速度（km/h）",
        "segment_id": "所属路段编号",
    }),
    "ods_card_trip": ("ODS 原始层", "合成刷卡出行原始表，card_hash 不可逆，无个人身份信息", {
        "row_id": "自增行号",
        "batch_id": "批次号",
        "card_hash": "卡号带盐哈希",
        "enter_ts": "进站时间",
        "exit_ts": "出站时间",
        "enter_zone": "起始交通小区",
        "exit_zone": "目的交通小区",
    }),
    "ods_bus_line": ("ODS 原始层", "官方公开公交线路表（江西省交通运输厅），南昌线路 161 条", {
        "row_id": "自增行号",
        "batch_id": "批次号",
        "company": "运营公司",
        "line_name": "线路名称",
        "origin_stop": "起点站",
        "dest_stop": "终点站",
        "source_name": "来源名称",
        "fetched_at": "采集时间",
    }),
    "ods_bus_station": ("ODS 原始层", "官方公开客运站表，仅保留名称与地址，不导入联系人与电话", {
        "row_id": "自增行号",
        "batch_id": "批次号",
        "station_name": "客运站名称",
        "address": "地址",
        "source_name": "来源名称",
        "fetched_at": "采集时间",
    }),
    "ods_metro_station": ("ODS 原始层", "依据南昌地铁官方示意图整理的线路站点与换乘关系", {
        "row_id": "自增行号",
        "line_no": "线路编号",
        "station_name": "站点名称",
        "is_transfer": "是否换乘站（1 是 / 0 否）",
        "source_name": "来源名称",
        "note": "备注",
    }),
    "dim_road_segment": ("维度层", "路段维度表，记录 18 条路段的基础属性与折线坐标", {
        "segment_id": "路段编号（主键）",
        "name": "路段名称",
        "district": "所属行政区",
        "road_class": "道路等级",
        "length_km": "路段长度（km）",
        "speed_limit": "限速（km/h）",
        "free_speed": "自由流速度（km/h）",
        "tidal": "潮汐特征（晨汐/晚汐/无）",
        "geom_json": "折线坐标 JSON",
        "source_version": "路网版本",
    }),
    "dim_zone": ("维度层", "交通小区维度表，标注赣江东岸与西岸", {
        "zone_id": "交通小区编号（主键）",
        "zone_name": "小区名称",
        "river_bank": "赣江岸别（west 西岸 / east 东岸）",
    }),
    "dwd_trajectory_clean": ("DWD 明细与质量层", "清洗后轨迹明细表，已通过 CL-01~CL-08 校验", {
        "row_id": "自增行号",
        "batch_id": "批次号",
        "vehicle_hash": "车辆带盐哈希",
        "ts": "采样时间",
        "lon": "经度",
        "lat": "纬度",
        "speed": "瞬时速度（km/h）",
        "segment_id": "所属路段编号",
        "clean_note": "清洗备注",
    }),
    "dwd_flow_volume": ("DWD 明细与质量层", "路段 × 15 分钟断面流量表", {
        "batch_id": "批次号",
        "segment_id": "路段编号",
        "window_start": "15 分钟窗口起始时间",
        "sample_count": "窗口内有效样本数",
        "avg_speed": "窗口平均速度（km/h）",
        "volume": "换算断面流量（辆/小时）",
    }),
    "dwd_quality_report": ("DWD 明细与质量层", "数据质量报告，记录 CL-01~CL-08 每条规则的输入、输出、剔除、隔离与命中行数", {
        "batch_id": "批次号",
        "rule_code": "规则编号（CL-01~CL-08）",
        "table_name": "作用表名",
        "input_rows": "输入行数",
        "output_rows": "通过行数",
        "rejected_rows": "剔除行数",
        "isolated_rows": "隔离行数",
        "hit_rows": "命中行数",
        "checked_at": "检查时间",
    }),
    "dwd_batch_audit": ("DWD 明细与质量层", "批次审计表，记录流水线各阶段的输入输出与状态", {
        "batch_id": "批次号",
        "stage": "阶段名称",
        "status": "阶段状态（SUCCESS/FAILED）",
        "rows_in": "入参行数",
        "rows_out": "产出或有效行数",
        "started_at": "开始时间",
        "finished_at": "结束时间",
        "note": "说明",
    }),
    "dws_segment_hourly": ("DWS 汇总层", "路段小时级指标表，含平均速度、拥堵指数 TPI、行程时间与拥堵等级", {
        "batch_id": "批次号",
        "segment_id": "路段编号",
        "stat_date": "统计日期",
        "stat_hour": "统计小时（0~23）",
        "avg_speed": "平均速度（km/h）",
        "tpi": "拥堵指数 TPI（自由流速度 ÷ 平均速度）",
        "travel_time_s": "行程时间（秒）",
        "congestion_level": "拥堵等级（smooth 畅通 / slow 缓行 / jam 拥堵 / heavy 严重拥堵 / insufficient 数据不足）",
        "sample_count": "有效样本数（少于 10 判定为数据不足）",
        "volume": "小时流量",
    }),
    "dws_od_matrix": ("DWS 汇总层", "OD 出行矩阵，按小时记录各交通小区之间的出行量与是否跨江", {
        "batch_id": "批次号",
        "stat_date": "统计日期",
        "stat_hour": "统计小时",
        "origin_zone": "起点小区",
        "dest_zone": "终点小区",
        "trip_count": "出行量",
        "cross_river": "是否跨江（1 是 / 0 否）",
    }),
    "ads_congestion_rank": ("ADS 应用层", "小时拥堵排名表，按 TPI 降序给出各路段名次", {
        "batch_id": "批次号",
        "stat_date": "统计日期",
        "stat_hour": "统计小时",
        "segment_id": "路段编号",
        "tpi": "拥堵指数 TPI",
        "rank_no": "排名序号（按 TPI 降序）",
    }),
    "ads_batch_summary": ("ADS 应用层", "批次总览与对账表，记录轨迹对账等式各项与对账是否通过", {
        "batch_id": "批次号（主键）",
        "stat_date": "统计日期",
        "synth_version": "合成数据版本",
        "input_rows": "输入行数",
        "output_rows": "输出行数",
        "rejected_rows": "剔除行数",
        "isolated_rows": "隔离行数",
        "reconcile_ok": "对账是否通过（1 通过）",
        "segment_cnt": "路段数量",
        "public_lines": "公开公交线路数量",
        "created_at": "创建时间",
    }),
    "qa_knowledge_doc": ("QA 智能问答资产", "RAG 知识库文档切片表，保存切片正文、章节与来源路径", {
        "chunk_id": "切片编号（主键）",
        "doc_id": "文档编号",
        "title": "文档标题",
        "source_type": "来源类型（glossary/requirement/design/manual/schema 等）",
        "source_ref": "来源相对路径",
        "section": "章节标题",
        "chunk_index": "切片序号",
        "chunk_text": "切片正文",
        "updated_at": "更新时间",
    }),
    "qa_embedding": ("QA 智能问答资产", "向量索引表，保存切片向量、模型名与维度", {
        "chunk_id": "切片编号",
        "doc_id": "文档编号",
        "embedding": "256 维向量 JSON",
        "model_name": "向量模型名称",
        "dim": "向量维度",
        "built_at": "构建时间",
    }),
    "qa_index_meta": ("QA 智能问答资产", "索引元信息表，记录模型、切片参数、阈值与构建时间", {
        "meta_key": "元信息键",
        "meta_value": "元信息值",
    }),
    "qa_eval_case": ("QA 智能问答资产", "问答评测集表，保存问题、期望意图、期望要点与是否应拒答", {
        "case_id": "自增主键",
        "question": "评测问题",
        "expected_intent": "期望意图（doc/data/hybrid/refuse）",
        "expected_answer_points": "期望答案要点 JSON",
        "should_refuse": "是否应拒答（1 是）",
        "category": "题目类别",
        "note": "备注",
    }),
    "qa_log": ("QA 智能问答资产", "问答日志表，只追加不覆盖，记录脱敏后的问题、回答、引用与校验结果", {
        "question_id": "自增主键",
        "batch_id": "批次号",
        "user_query": "用户问题（敏感信息已脱敏）",
        "intent": "识别意图（doc/data/hybrid/refuse）",
        "answer": "回答内容",
        "citations": "引用依据",
        "data_time": "数据时间或口径说明",
        "refused": "是否拒答（1 是）",
        "latency_ms": "响应耗时（毫秒）",
        "feedback": "用户反馈（up/down）",
        "created_at": "记录时间",
        "retrieved_chunks": "召回切片编号与得分",
        "generated_sql": "参数化只读查询语句",
        "rag_mode": "问答模式",
        "output_check": "输出校验结果",
    }),
}


def column_desc(table, col):
    meta = TABLE_META.get(table, ("", "", {}))[2]
    return meta.get(col, "")


def short_title(table):
    """取用途首句并去掉括号补充，生成不超过 16 字的小节标题"""
    purpose = TABLE_META.get(table, ("", "", {}))[1]
    t = purpose.split("，")[0].split("；")[0]
    t = re.sub(r"（[^）]*）", "", t).strip()
    return t[:16]


def export():
    conn = sqlite3.connect(f"file:{cfg.DB_PATH}?mode=ro", uri=True)
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    # 按分层与表名排序
    def sort_key(t):
        layer = TABLE_META.get(t, ("其他", "", {}))[0]
        order = LAYER_ORDER.index(layer) if layer in LAYER_ORDER else len(LAYER_ORDER)
        return (order, t)

    tables.sort(key=sort_key)
    missing_meta = [t for t in tables if t not in TABLE_META]
    if missing_meta:
        print("[WARN] 以下表缺少元数据说明：", missing_meta)

    lines = []
    lines.append("# 数据库表结构字典")
    lines.append("")
    lines.append(f"- 数据库：`02_后端/database/nanchang_traffic.db`（SQLite），批次 `{cfg.DEFAULT_BATCH_ID}`，演示日期 {cfg.DEMO_DATE}")
    lines.append(f"- 共 {len(tables)} 张表，按 ODS 原始层、维度层、DWD 明细与质量层、DWS 汇总层、ADS 应用层、QA 智能问答资产分层组织；所有业务表带 batch_id，支持按批次幂等重跑")
    lines.append(f"- 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}（由 `02_后端/export_table_dict.py` 从实际库自动导出，字段、类型、索引与行数均实时读取）")
    lines.append("")
    lines.append("## 一、逐表结构")
    lines.append("")

    total_rows = 0
    stat = []
    for idx, t in enumerate(tables, 1):
        layer, purpose, _ = TABLE_META.get(t, ("其他", "", {}))
        cols = list(conn.execute(f"PRAGMA table_info({t})"))
        cnt = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        total_rows += cnt
        stat.append((idx, t, layer, cnt))
        pk_cols = [c[1] for c in cols if c[5] > 0]
        idx_rows = [r[0] for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,))]
        lines.append(f"### 1.{idx} {t}（{layer}）")
        lines.append("")
        lines.append(f"表名：{t}；分层：{layer}；用途：{purpose}；当前行数：{cnt}")
        lines.append("")
        if pk_cols:
            lines.append("主键：" + "、".join(pk_cols))
            lines.append("")
        if idx_rows:
            short = []
            for s in idx_rows:
                name = s.split("INDEX", 1)[1].split(" ON ")[0].strip() if "INDEX" in s else s
                short.append(name)
            lines.append("索引：" + "、".join(short))
            lines.append("")
        lines.append("字段清单：")
        for c in cols:
            cid, name, ctype, notnull, dflt, pk = c
            desc = column_desc(t, name)
            flags = []
            if pk:
                flags.append("主键")
            if notnull and not pk:
                flags.append("非空")
            flag_txt = ("，" + "/".join(flags)) if flags else ""
            lines.append(f"- {name}（{ctype}{flag_txt}）：{desc}" if desc else f"- {name}（{ctype}{flag_txt}）")
        lines.append("")
    conn.close()

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[OK] 已导出 {len(tables)} 张表 / {total_rows} 行到 {OUT_PATH}")
    for idx, t, layer, cnt in stat:
        print(f"  {idx:>2}. {t:<24} {layer:<14} {cnt} 行")


if __name__ == "__main__":
    export()
