# -*- coding: utf-8 -*-
"""
api/qa.py —— 智能问答服务（规则路由 + 只读数据查询原型）
对应需求文档第 6 章：意图路由、知识库引用、只读查询、越界拒答、问答日志。
后续接入 RAG 与大模型时，只需替换 answer() 内部实现，对外接口保持不变。
"""
import re
import time
from datetime import datetime

from . import db

# 涉敏与越界问题模式：命中即拒答，不查询、不生成
REFUSE_RE = re.compile(r"车牌|身份证|手机号|某个人|定位谁|天气预报|明天.*下雨|股票|医疗|隐私数据")


def classification(query):
    """简单意图路由：doc / data / refuse / unknown"""
    q = query.lower()
    if REFUSE_RE.search(q):
        return "refuse"
    if any(k in q for k in ("最堵", "排名", "拥堵指数是多少", "均速", "速度是多少", "tpi", "几", "多少", "哪条")):
        return "data"
    if any(k in q for k in ("怎么算", "口径", "规则", "来源", "清洗", "脱敏", "阈值", "算法")):
        return "doc"
    return "unknown"


def answer(query, batch_id=None):
    """生成带引用与日志的问答结果"""
    t0 = time.perf_counter()
    batch_id = batch_id or __import__("config").DEFAULT_BATCH_ID
    intent = classification(query)
    citations = []
    data_time = "口径文档 · 不依赖实时数据"
    refused = 0

    if intent == "refuse":
        answer_text = ("该问题超出本系统的数据范围或涉及个人敏感信息，我不能提供回答。"
                       "本系统仅基于合成交通数据回答路网指标、口径说明与数据质量类问题，"
                       "不包含任何真实个人轨迹或车辆信息。")
        citations, refused, data_time = [], 1, "拒答策略 · 安全边界"

    elif intent == "doc":
        q = query.lower()
        if any(k in q for k in ("拥堵指数", "怎么算", "口径", "tpi")):
            answer_text = ("拥堵指数 TPI = 自由流速度 V_free ÷ 时段平均速度 V_avg。"
                           "分级阈值：TPI < 1.3 畅通，1.3–1.8 缓行，1.8–2.5 拥堵，≥ 2.5 严重拥堵；"
                           "有效样本低于 10 条的路段标记为数据不足，不参与拥堵排名。")
            citations = ["需求文档 3.3 路网建模与交通指标计算", "config.py CONGESTION_LEVELS"]
        elif any(k in q for k in ("清洗", "规则", "质量")):
            conn = db.get_read_conn()
            rows = db.rows_to_dicts(conn.execute(
                "SELECT rule_code, hit_rows FROM dwd_quality_report WHERE batch_id = ? ORDER BY rule_code",
                (batch_id,)))
            conn.close()
            summary = "、".join(f"{r['rule_code']} 命中 {r['hit_rows']}" for r in rows)
            answer_text = f"清洗共配置 8 条规则（CL-01~CL-08），对账等式为 输入 = 输出 + 剔除 + 隔离。本批次命中情况：{summary}。"
            citations = ["需求文档 3.2 数据清洗与质量校验规则", "dwd_quality_report / " + batch_id]
            data_time = f"批次 {batch_id}"
        elif any(k in q for k in ("来源", "脱敏", "真实", "隐私")):
            conn = db.get_read_conn()
            cnt = conn.execute("SELECT COUNT(*) FROM ods_source_manifest").fetchone()[0]
            conn.close()
            answer_text = (f"系统数据由公开静态下载与合成两部分组成：已登记 {cnt} 份江西省交通运输厅官方公开文件"
                           "（公交、客运站、地铁线路示意图），轨迹与刷卡明细全部为固定种子合成并做哈希脱敏，"
                           "不含真实个人或车辆信息。")
            citations = ["需求文档 4.1 数据源总表", "ods_source_manifest"]
            data_time = "数据版本 SYNTH-V1"
        else:
            answer_text = "知识库暂未收录该口径说明，为避免编造结论，我选择不作答。你可以询问拥堵指数口径、清洗规则或数据来源。"
            citations, refused, data_time = [], 1, "无命中 · 拒答保护"

    elif intent == "data":
        conn = db.get_read_conn()
        # 默认取早高峰 08:00 的排名与指标
        row = conn.execute("""SELECT r.segment_id, s.name, r.tpi, h.avg_speed, h.congestion_level, h.stat_hour
                              FROM ads_congestion_rank r
                              JOIN dim_road_segment s ON s.segment_id = r.segment_id
                              JOIN dws_segment_hourly h ON h.segment_id = r.segment_id
                                   AND h.stat_date = r.stat_date AND h.stat_hour = r.stat_hour AND h.batch_id = r.batch_id
                              WHERE r.batch_id = ? AND r.stat_hour = 8 AND r.rank_no = 1""", (batch_id,)).fetchone()
        top3 = db.rows_to_dicts(conn.execute("""SELECT r.tpi, s.name FROM ads_congestion_rank r
                                                JOIN dim_road_segment s ON s.segment_id = r.segment_id
                                                WHERE r.batch_id = ? AND r.stat_hour = 8 ORDER BY r.rank_no LIMIT 3""",
                                              (batch_id,)))
        conn.close()
        if row:
            details = "、".join(f"{x['name']}（TPI {x['tpi']:.2f}）" for x in top3)
            answer_text = (f"以演示日期 08:00 为例，拥堵指数最高的路段为{row['name']}，"
                           f"TPI {row['tpi']:.2f}，平均速度 {row['avg_speed']:.1f} km/h，状态为{row['congestion_level']}。"
                           f"TOP3 依次为：{details}。该结果来自合成数据，仅供方法演示。")
            citations = ["dws_segment_hourly / 08:00", "ads_congestion_rank / 08:00"]
            data_time = "合成数据 · 2026-10-14 08:00:00"
        else:
            answer_text = "当前批次未查询到对应时段的指标数据，无法作答。"
            citations, refused, data_time = [], 1, "无数据 · 拒答保护"

    else:
        answer_text = ("未在知识库与数据表中匹配到可靠依据，为避免编造结论，我选择不作答。"
                       "可以尝试询问「拥堵指数怎么算」「早高峰哪条路最堵」「清洗规则有哪些」或「数据来源是什么」。")
        citations, refused, data_time = [], 1, "无命中 · 拒答保护"

    latency_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "answer": answer_text,
        "intent": intent,
        "citations": citations,
        "data_time": data_time,
        "refused": bool(refused),
        "latency_ms": latency_ms,
    }


def write_log(query, result, batch_id=None, feedback=None):
    """写入 qa_log（唯一允许写库的接口）"""
    batch_id = batch_id or __import__("config").DEFAULT_BATCH_ID
    conn = db.get_write_conn()
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS qa_log (
        question_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL,
        user_query TEXT NOT NULL, intent TEXT NOT NULL, answer TEXT NOT NULL,
        citations TEXT, data_time TEXT, refused INTEGER NOT NULL DEFAULT 0,
        latency_ms INTEGER NOT NULL DEFAULT 0, feedback TEXT, created_at TEXT NOT NULL)""")
    cur.execute("""INSERT INTO qa_log
        (batch_id, user_query, intent, answer, citations, data_time, refused, latency_ms, feedback, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (batch_id, query, result["intent"], result["answer"],
         " | ".join(result["citations"]), result["data_time"],
         1 if result["refused"] else 0, result["latency_ms"], feedback,
         datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    qid = cur.lastrowid
    conn.commit()
    conn.close()
    return qid
