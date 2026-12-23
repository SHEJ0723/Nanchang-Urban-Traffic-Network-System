# -*- coding: utf-8 -*-
"""
api/main.py —— 南昌城市交通网系统 REST API（FastAPI）
对齐需求文档第 7 章表 14 与前端 6 个页面；所有业务查询使用只读数据库连接。
启动：
  /d/Anacondapath/python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
"""
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config as cfg
import rag_index as rag
from . import db, qa

BACKEND_DIR = __import__("pathlib").Path(__file__).resolve().parent.parent


@asynccontextmanager
async def lifespan(app):
    """服务启动时确保表结构与 RAG 知识库索引存在（CREATE IF NOT EXISTS，不影响已有数据）"""
    conn = db.get_write_conn()
    conn.executescript((BACKEND_DIR / "db_schema.sql").read_text(encoding="utf-8"))
    qa.ensure_qa_log_columns(conn)
    conn.commit()
    conn.close()
    # 知识库为空时自动离线构建一次；已建索引则直接复用，保证启动幂等
    check = db.get_read_conn()
    empty = check.execute("SELECT COUNT(*) FROM qa_knowledge_doc").fetchone()[0] == 0
    check.close()
    if empty:
        rag.rebuild_index()
    yield


STATIC_DIR = BACKEND_DIR / "api" / "static"

app = FastAPI(
    title="南昌城市交通网系统 REST API",
    description="基于大数据的城市交通网系统 · 数据层查询与智能问答接口（合成演示数据）",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,      # 使用本地化 Swagger 静态资源，不依赖境外 CDN
    redoc_url=None,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# 教学原型：允许本地 HTML 文件与预览页跨域调用
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BATCH = cfg.DEFAULT_BATCH_ID
PERIOD_HOURS = {"am": (7, 9), "noon": (11, 14), "pm": (17, 19)}
LEVEL_COLORS = {"smooth": "#22c55e", "slow": "#eab308", "jam": "#f97316", "heavy": "#ef4444", "insufficient": "#94a3b8"}


class QARequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=300)
    batch_id: Optional[str] = None


class FeedbackRequest(BaseModel):
    question_id: int
    rating: str = Field(..., pattern="^(up|down)$")
    comment: Optional[str] = None


def _hour_meta(hour):
    return db.meta_base(data_time=f"{cfg.DEMO_DATE} {hour:02d}:00:00", stat_hour=hour)


# ------------------------------------------------------------------
# 1. 健康检查与服务信息
# ------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def index():
    """根路径直接跳转到本地化 API 文档页"""
    return RedirectResponse(url="/docs")


@app.get("/docs", include_in_schema=False)
def local_swagger_docs():
    """离线可用的 Swagger UI 文档页（静态资源本地化）"""
    return FileResponse(STATIC_DIR / "swagger" / "index.html", media_type="text/html")


@app.get("/api/health", tags=["总览"])
def health():
    conn = db.get_read_conn()
    summary = dict(conn.execute("SELECT * FROM ads_batch_summary WHERE batch_id = ?", (BATCH,)).fetchone() or {})
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("dim_road_segment", "dwd_trajectory_clean", "dws_segment_hourly", "ods_bus_line", "qa_log")}
    conn.close()
    return db.ok({"status": "UP", "batch_summary": summary, "table_counts": counts})


# ------------------------------------------------------------------
# 2. 路段与基础数据
# ------------------------------------------------------------------
@app.get("/api/segments", tags=["路段与查询"])
def get_segments(district: Optional[str] = None, road_class: Optional[str] = None):
    conn = db.get_read_conn()
    sql = "SELECT * FROM dim_road_segment WHERE 1=1"
    params = []
    if district:
        sql += " AND district LIKE ?"
        params.append(f"%{district}%")
    if road_class:
        sql += " AND road_class = ?"
        params.append(road_class)
    sql += " ORDER BY segment_id"
    rows = db.rows_to_dicts(conn.execute(sql, params))
    conn.close()
    for r in rows:
        import json
        r["coords"] = json.loads(r.pop("geom_json"))
    return db.ok(rows, db.meta_base(data_time="静态路网字典", count=len(rows)))


@app.get("/api/traffic/map", tags=["路段与查询"])
def get_traffic_map(hour: int = Query(8, ge=0, le=23), stat_date: str = cfg.DEMO_DATE):
    """态势大屏地图与指标卡主接口：返回指定小时全路段指标"""
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("""
        SELECT s.segment_id, s.name, s.district, s.road_class, s.length_km, s.speed_limit,
               s.free_speed, s.tidal, s.geom_json, h.avg_speed, h.tpi, h.travel_time_s,
               h.congestion_level, h.sample_count, h.volume
        FROM dws_segment_hourly h JOIN dim_road_segment s ON s.segment_id = h.segment_id
        WHERE h.batch_id = ? AND h.stat_date = ? AND h.stat_hour = ?
        ORDER BY h.tpi DESC""", (BATCH, stat_date, hour)))
    conn.close()
    import json
    for r in rows:
        r["coords"] = json.loads(r.pop("geom_json"))
        r["level"] = r["congestion_level"]
        r["levelColor"] = LEVEL_COLORS.get(r["level"], "#38bdf8")
    return db.ok(rows, _hour_meta(hour))


@app.get("/api/traffic/hourly", tags=["路段与查询"])
def get_traffic_hourly(segment_id: Optional[str] = None, hour: Optional[int] = Query(None, ge=0, le=23),
                       start_hour: int = Query(0, ge=0, le=23), end_hour: int = Query(23, ge=0, le=23)):
    """按路段与时间范围查询小时级指标（对应需求文档 GET /api/traffic/hourly）"""
    conn = db.get_read_conn()
    sql = "SELECT * FROM dws_segment_hourly WHERE batch_id = ? AND stat_hour BETWEEN ? AND ?"
    params = [BATCH, start_hour, end_hour]
    if segment_id:
        sql += " AND segment_id = ?"
        params.append(segment_id)
    if hour is not None:
        sql += " AND stat_hour = ?"
        params.append(hour)
    sql += " ORDER BY stat_hour, segment_id"
    rows = db.rows_to_dicts(conn.execute(sql, params))
    conn.close()
    return db.ok(rows, db.meta_base(data_time=f"{cfg.DEMO_DATE} {start_hour:02d}:00–{end_hour:02d}:59", count=len(rows)))


@app.get("/api/traffic/trend", tags=["拥堵分析"])
def get_traffic_trend():
    """24 小时全网平均 TPI、平均车速与拥堵路段数"""
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("""
        SELECT stat_hour, ROUND(AVG(tpi), 2) AS avg_tpi, ROUND(AVG(avg_speed), 1) AS avg_speed,
               SUM(CASE WHEN congestion_level IN ('jam','heavy') THEN 1 ELSE 0 END) AS jam_count
        FROM dws_segment_hourly WHERE batch_id = ? GROUP BY stat_hour ORDER BY stat_hour""", (BATCH,)))
    conn.close()
    return db.ok(rows, db.meta_base(data_time=f"{cfg.DEMO_DATE} 00:00–23:59", count=len(rows)))


# ------------------------------------------------------------------
# 3. 拥堵分析与告警
# ------------------------------------------------------------------
@app.get("/api/congestion/rank", tags=["拥堵分析"])
def get_congestion_rank(hour: int = Query(8, ge=0, le=23), top_n: int = Query(10, ge=1, le=18)):
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("""
        SELECT r.stat_hour, r.rank_no, r.segment_id, r.tpi, s.name, s.district, h.avg_speed, h.congestion_level
        FROM ads_congestion_rank r
        JOIN dim_road_segment s ON s.segment_id = r.segment_id
        JOIN dws_segment_hourly h ON h.segment_id = r.segment_id AND h.stat_date = r.stat_date
             AND h.stat_hour = r.stat_hour AND h.batch_id = r.batch_id
        WHERE r.batch_id = ? AND r.stat_hour = ? ORDER BY r.rank_no LIMIT ?""", (BATCH, hour, top_n)))
    conn.close()
    return db.ok(rows, _hour_meta(hour))


@app.get("/api/congestion/level-share", tags=["拥堵分析"])
def get_level_share(hour: int = Query(8, ge=0, le=23)):
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("""
        SELECT congestion_level AS level, COUNT(*) AS cnt
        FROM dws_segment_hourly WHERE batch_id = ? AND stat_hour = ? GROUP BY congestion_level""",
        (BATCH, hour)))
    conn.close()
    total = sum(r["cnt"] for r in rows)
    for r in rows:
        r["ratio"] = round(r["cnt"] / total, 4) if total else 0
        r["color"] = LEVEL_COLORS.get(r["level"], "#94a3b8")
    return db.ok(rows, _hour_meta(hour))


@app.get("/api/congestion/alarms", tags=["拥堵分析"])
def get_alarms(hour: int = Query(8, ge=0, le=23), threshold: float = Query(1.8, ge=1.0, le=4.0)):
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("""
        SELECT s.segment_id, s.name, h.stat_hour, h.tpi, h.congestion_level, h.avg_speed
        FROM dws_segment_hourly h JOIN dim_road_segment s ON s.segment_id = h.segment_id
        WHERE h.batch_id = ? AND h.stat_hour = ? AND h.tpi >= ?
        ORDER BY h.tpi DESC""", (BATCH, hour, threshold)))
    conn.close()
    for r in rows:
        r["threshold"] = threshold
        r["suggestion"] = "建议错峰出行或绕行相邻主干道"
    return db.ok(rows, _hour_meta(hour))


# ------------------------------------------------------------------
# 4. 公共交通（官方公开静态数据）
# ------------------------------------------------------------------
@app.get("/api/transit/routes", tags=["公共交通"])
def get_transit_routes(keyword: Optional[str] = None, limit: int = Query(50, ge=1, le=200)):
    conn = db.get_read_conn()
    sql = "SELECT company, line_name, origin_stop, dest_stop, source_name, fetched_at FROM ods_bus_line WHERE batch_id = ?"
    params = [BATCH]
    if keyword:
        sql += " AND (line_name LIKE ? OR origin_stop LIKE ? OR dest_stop LIKE ?)"
        params += [f"%{keyword}%"] * 3
    sql += " ORDER BY line_name LIMIT ?"
    params.append(limit)
    rows = db.rows_to_dicts(conn.execute(sql, params))
    conn.close()
    return db.ok(rows, db.meta_base(data_time="江西省交通运输厅公开静态数据", count=len(rows), official=True))


@app.get("/api/transit/stations", tags=["公共交通"])
def get_transit_stations(kind: str = Query("metro", pattern="^(metro|bus)$")):
    conn = db.get_read_conn()
    if kind == "metro":
        rows = db.rows_to_dicts(conn.execute("SELECT line_no, station_name, is_transfer, note FROM ods_metro_station ORDER BY line_no, row_id"))
        source = "南昌地铁运营线路示意图（江西省交通运输厅）"
    else:
        rows = db.rows_to_dicts(conn.execute("SELECT station_name, address, fetched_at FROM ods_bus_station WHERE batch_id = ? ORDER BY row_id", (BATCH,)))
        source = "江西省交通运输厅全省客运站信息"
    conn.close()
    return db.ok(rows, db.meta_base(data_time=source, count=len(rows), official=True))


# ------------------------------------------------------------------
# 5. OD 通勤分析
# ------------------------------------------------------------------
@app.get("/api/od/matrix", tags=["OD 分析"])
def get_od_matrix(period: str = Query("am", pattern="^(am|noon|pm)$")):
    h0, h1 = PERIOD_HOURS[period]
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("""
        SELECT origin_zone, dest_zone, SUM(trip_count) AS trip_count, MAX(cross_river) AS cross_river
        FROM dws_od_matrix WHERE batch_id = ? AND stat_hour BETWEEN ? AND ?
        GROUP BY origin_zone, dest_zone ORDER BY origin_zone, dest_zone""", (BATCH, h0, h1)))
    conn.close()
    return db.ok(rows, db.meta_base(data_time=f"{cfg.DEMO_DATE} {period} ({h0:02d}–{h1:02d})", period=period))


@app.get("/api/od/flows", tags=["OD 分析"])
def get_od_flows(period: str = Query("am", pattern="^(am|noon|pm)$"), top_n: int = Query(8, ge=1, le=30)):
    h0, h1 = PERIOD_HOURS[period]
    conn = db.get_read_conn()
    top = db.rows_to_dicts(conn.execute("""
        SELECT origin_zone, dest_zone, SUM(trip_count) AS trip_count, MAX(cross_river) AS cross_river
        FROM dws_od_matrix WHERE batch_id = ? AND stat_hour BETWEEN ? AND ? AND origin_zone <> dest_zone
        GROUP BY origin_zone, dest_zone ORDER BY trip_count DESC LIMIT ?""", (BATCH, h0, h1, top_n)))
    comp = db.rows_to_dicts(conn.execute("""
        SELECT CASE WHEN cross_river = 1 THEN '跨江出行' ELSE '同岸出行' END AS category,
               SUM(trip_count) AS trip_count
        FROM dws_od_matrix WHERE batch_id = ? AND stat_hour BETWEEN ? AND ? AND origin_zone <> dest_zone
        GROUP BY cross_river""", (BATCH, h0, h1)))
    conn.close()
    return db.ok({"top_flows": top, "cross_river_share": comp},
                 db.meta_base(data_time=f"{cfg.DEMO_DATE} {period} ({h0:02d}–{h1:02d})", period=period))


# ------------------------------------------------------------------
# 6. 数据质量与审计
# ------------------------------------------------------------------
@app.get("/api/quality/summary", tags=["数据质量"])
def get_quality_summary():
    conn = db.get_read_conn()
    summary = dict(conn.execute("SELECT * FROM ads_batch_summary WHERE batch_id = ?", (BATCH,)).fetchone() or {})
    rules = db.rows_to_dicts(conn.execute("SELECT * FROM dwd_quality_report WHERE batch_id = ? ORDER BY rule_code", (BATCH,)))
    audits = db.rows_to_dicts(conn.execute("SELECT * FROM dwd_batch_audit WHERE batch_id = ? ORDER BY started_at", (BATCH,)))
    sources = db.rows_to_dicts(conn.execute("SELECT source_name, publisher, file_name, sha256, fetched_at FROM ods_source_manifest"))
    conn.close()
    return db.ok({"summary": summary, "rules": rules, "audits": audits, "sources": sources},
                 db.meta_base(data_time="质量报告与批次审计", reconcile_ok=bool(summary.get("reconcile_ok"))))


# ------------------------------------------------------------------
# 7. 智能问答（带引用、拒答与日志）
# ------------------------------------------------------------------
@app.post("/api/qa/ask", tags=["智能问答"])
def post_qa_ask(body: QARequest):
    result = qa.answer(body.question, body.batch_id or BATCH)
    qid = qa.write_log(body.question, result, body.batch_id or BATCH)
    result["question_id"] = qid
    return db.ok(result, db.meta_base(data_time=result["data_time"], intent=result["intent"]))


@app.get("/api/qa/ask", tags=["智能问答"])
def get_qa_ask(question: str = Query(..., min_length=1, max_length=300)):
    """GET 形式便于浏览器直接联调；生产调用推荐使用 POST /api/qa/ask"""
    result = qa.answer(question, BATCH)
    qid = qa.write_log(question, result, BATCH)
    result["question_id"] = qid
    return db.ok(result, db.meta_base(data_time=result["data_time"], intent=result["intent"]))


@app.post("/api/qa/feedback", tags=["智能问答"])
def post_qa_feedback(body: FeedbackRequest):
    conn = db.get_write_conn()
    cur = conn.cursor()
    cur.execute("UPDATE qa_log SET feedback = ? WHERE question_id = ?",
                ((body.rating + ("|" + body.comment if body.comment else "")), body.question_id))
    updated = cur.rowcount
    conn.commit()
    conn.close()
    if not updated:
        raise HTTPException(status_code=404, detail="question_id 不存在")
    return db.ok({"question_id": body.question_id, "feedback": body.rating})


@app.get("/api/qa/logs", tags=["智能问答"])
def get_qa_logs(limit: int = Query(20, ge=1, le=100)):
    conn = db.get_read_conn()
    rows = db.rows_to_dicts(conn.execute("SELECT * FROM qa_log ORDER BY question_id DESC LIMIT ?", (limit,)))
    conn.close()
    return db.ok(rows, db.meta_base(data_time="问答日志", count=len(rows)))


@app.get("/api/qa/kb", tags=["智能问答"])
def get_qa_kb():
    """返回知识库索引元信息与文档切片统计（对应需求文档 qa_knowledge_doc / qa_embedding）"""
    conn = db.get_read_conn()
    docs = db.rows_to_dicts(conn.execute("""
        SELECT doc_id, title, source_type, source_ref, COUNT(*) AS chunk_count,
               MIN(chunk_index) AS min_chunk, MAX(chunk_index) AS max_chunk
        FROM qa_knowledge_doc GROUP BY doc_id ORDER BY title"""))
    emb_cnt = conn.execute("SELECT COUNT(*) FROM qa_embedding").fetchone()[0]
    case_cnt = conn.execute("SELECT COUNT(*) FROM qa_eval_case").fetchone()[0]
    conn.close()
    return db.ok({"meta": rag.index_meta(), "documents": docs,
                  "embedding_count": emb_cnt, "eval_case_count": case_cnt},
                 db.meta_base(data_time="知识库索引元信息", count=len(docs)))


@app.post("/api/qa/reindex", tags=["智能问答"])
def post_qa_reindex():
    """离线全量重建知识库切片与向量索引（模型或文档更新后调用）"""
    meta = rag.rebuild_index()
    return db.ok(meta, db.meta_base(data_time="知识库重建完成", count=int(meta["chunk_count"])))
