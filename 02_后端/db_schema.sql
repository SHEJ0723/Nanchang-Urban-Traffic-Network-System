-- ============================================================
-- 南昌城市交通网系统 · SQLite 分层数据库结构
-- 层次：ODS(原始) -> DWD(明细/质量) -> DWS(汇总指标) -> ADS(应用结果)
-- 所有业务表带 batch_id，支持按批次重跑与幂等去重
-- ============================================================

-- 1. 数据源登记（官方公开数据留痕）
CREATE TABLE IF NOT EXISTS ods_source_manifest (
    source_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name   TEXT NOT NULL,
    publisher     TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    source_url    TEXT NOT NULL,
    page_url      TEXT,
    sha256        TEXT NOT NULL,
    file_bytes    INTEGER NOT NULL,
    fetched_at    TEXT NOT NULL,
    note          TEXT
);

-- 2. ODS 原始层：合成车辆轨迹（不含真实车牌，vehicle_hash 为带盐哈希）
CREATE TABLE IF NOT EXISTS ods_trajectory (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id      TEXT NOT NULL,
    vehicle_hash  TEXT NOT NULL,
    ts            TEXT NOT NULL,
    lon           REAL,
    lat           REAL,
    speed         REAL,
    segment_id    TEXT
);
CREATE INDEX IF NOT EXISTS idx_ods_traj_batch ON ods_trajectory(batch_id);
CREATE INDEX IF NOT EXISTS idx_ods_traj_key ON ods_trajectory(batch_id, vehicle_hash, ts);

-- 3. ODS 原始层：合成刷卡出行（card_hash 不可逆，无个人身份信息）
CREATE TABLE IF NOT EXISTS ods_card_trip (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id      TEXT NOT NULL,
    card_hash     TEXT NOT NULL,
    enter_ts      TEXT NOT NULL,
    exit_ts       TEXT NOT NULL,
    enter_zone    TEXT NOT NULL,
    exit_zone     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ods_card_batch ON ods_card_trip(batch_id);

-- 4. ODS 原始层：官方公开公交线路（江西省交通运输厅）
CREATE TABLE IF NOT EXISTS ods_bus_line (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id      TEXT NOT NULL,
    company       TEXT NOT NULL,
    line_name     TEXT NOT NULL,
    origin_stop   TEXT,
    dest_stop     TEXT,
    source_name   TEXT NOT NULL,
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ods_bus_batch ON ods_bus_line(batch_id);

-- 5. ODS 原始层：官方公开客运站（仅名称与地址，不导入联系人与电话）
CREATE TABLE IF NOT EXISTS ods_bus_station (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id      TEXT NOT NULL,
    station_name  TEXT NOT NULL,
    address       TEXT,
    source_name   TEXT NOT NULL,
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ods_station_batch ON ods_bus_station(batch_id);

-- 6. ODS 原始层：依据南昌地铁官方示意图整理的站点与换乘关系
CREATE TABLE IF NOT EXISTS ods_metro_station (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    line_no       TEXT NOT NULL,
    station_name  TEXT NOT NULL,
    is_transfer   INTEGER NOT NULL DEFAULT 0,
    source_name   TEXT NOT NULL,
    note          TEXT,
    UNIQUE(line_no, station_name)
);

-- 7. 维度表：路段与交通小区
CREATE TABLE IF NOT EXISTS dim_road_segment (
    segment_id    TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    district      TEXT NOT NULL,
    road_class    TEXT NOT NULL,
    length_km     REAL NOT NULL,
    speed_limit   REAL NOT NULL,
    free_speed    REAL NOT NULL,
    tidal         TEXT NOT NULL,
    geom_json     TEXT NOT NULL,
    source_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_zone (
    zone_id       TEXT PRIMARY KEY,
    zone_name     TEXT NOT NULL,
    river_bank    TEXT NOT NULL
);

-- 8. DWD 明细层：清洗后轨迹
CREATE TABLE IF NOT EXISTS dwd_trajectory_clean (
    row_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id      TEXT NOT NULL,
    vehicle_hash  TEXT NOT NULL,
    ts            TEXT NOT NULL,
    lon           REAL NOT NULL,
    lat           REAL NOT NULL,
    speed         REAL NOT NULL,
    segment_id    TEXT NOT NULL,
    clean_note    TEXT
);
CREATE INDEX IF NOT EXISTS idx_dwd_traj_batch ON dwd_trajectory_clean(batch_id);
CREATE INDEX IF NOT EXISTS idx_dwd_traj_seg_ts ON dwd_trajectory_clean(segment_id, ts);

-- 9. DWD 明细层：路段 × 15 分钟断面流量
CREATE TABLE IF NOT EXISTS dwd_flow_volume (
    batch_id      TEXT NOT NULL,
    segment_id    TEXT NOT NULL,
    window_start  TEXT NOT NULL,
    sample_count  INTEGER NOT NULL,
    avg_speed     REAL NOT NULL,
    volume        INTEGER NOT NULL,
    PRIMARY KEY (batch_id, segment_id, window_start)
);

-- 10. DWD 质量层：逐规则命中统计（CL-01 ~ CL-08）
CREATE TABLE IF NOT EXISTS dwd_quality_report (
    batch_id      TEXT NOT NULL,
    rule_code     TEXT NOT NULL,
    table_name    TEXT NOT NULL,
    input_rows    INTEGER NOT NULL,
    output_rows   INTEGER NOT NULL,
    rejected_rows INTEGER NOT NULL,
    isolated_rows INTEGER NOT NULL,
    hit_rows      INTEGER NOT NULL,
    checked_at    TEXT NOT NULL,
    PRIMARY KEY (batch_id, rule_code, table_name)
);

-- 11. DWD 审计层：批次各阶段运行日志
CREATE TABLE IF NOT EXISTS dwd_batch_audit (
    batch_id      TEXT NOT NULL,
    stage         TEXT NOT NULL,
    status        TEXT NOT NULL,
    rows_in       INTEGER,
    rows_out      INTEGER,
    started_at    TEXT NOT NULL,
    finished_at   TEXT NOT NULL,
    note          TEXT,
    PRIMARY KEY (batch_id, stage)
);

-- 12. DWS 汇总层：路段小时级指标
CREATE TABLE IF NOT EXISTS dws_segment_hourly (
    batch_id         TEXT NOT NULL,
    segment_id       TEXT NOT NULL,
    stat_date        TEXT NOT NULL,
    stat_hour        INTEGER NOT NULL,
    avg_speed        REAL NOT NULL,
    tpi              REAL NOT NULL,
    travel_time_s    INTEGER NOT NULL,
    congestion_level TEXT NOT NULL,
    sample_count     INTEGER NOT NULL,
    volume           INTEGER NOT NULL,
    PRIMARY KEY (batch_id, segment_id, stat_date, stat_hour)
);
CREATE INDEX IF NOT EXISTS idx_dws_hour ON dws_segment_hourly(stat_date, stat_hour);

-- 13. DWS 汇总层：OD 矩阵
CREATE TABLE IF NOT EXISTS dws_od_matrix (
    batch_id      TEXT NOT NULL,
    stat_date     TEXT NOT NULL,
    stat_hour     INTEGER NOT NULL,
    origin_zone   TEXT NOT NULL,
    dest_zone     TEXT NOT NULL,
    trip_count    INTEGER NOT NULL,
    cross_river   INTEGER NOT NULL,
    PRIMARY KEY (batch_id, stat_date, stat_hour, origin_zone, dest_zone)
);

-- 14. ADS 应用层：拥堵排名与批次总览
CREATE TABLE IF NOT EXISTS ads_congestion_rank (
    batch_id      TEXT NOT NULL,
    stat_date     TEXT NOT NULL,
    stat_hour     INTEGER NOT NULL,
    segment_id    TEXT NOT NULL,
    tpi           REAL NOT NULL,
    rank_no       INTEGER NOT NULL,
    PRIMARY KEY (batch_id, stat_date, stat_hour, segment_id)
);

CREATE TABLE IF NOT EXISTS ads_batch_summary (
    batch_id      TEXT PRIMARY KEY,
    stat_date     TEXT NOT NULL,
    synth_version TEXT NOT NULL,
    input_rows    INTEGER NOT NULL,
    output_rows   INTEGER NOT NULL,
    rejected_rows INTEGER NOT NULL,
    isolated_rows INTEGER NOT NULL,
    reconcile_ok  INTEGER NOT NULL,
    segment_cnt   INTEGER NOT NULL,
    public_lines  INTEGER NOT NULL,
    created_at    TEXT NOT NULL
);

-- ============================================================
-- 15. 智能问答新增数据资产（对应需求文档第 6 章表 11）
-- ============================================================

-- 15.1 知识库文档切片表
CREATE TABLE IF NOT EXISTS qa_knowledge_doc (
    chunk_id      TEXT PRIMARY KEY,
    doc_id        TEXT NOT NULL,
    title         TEXT NOT NULL,
    source_type   TEXT NOT NULL,
    source_ref    TEXT NOT NULL,
    section       TEXT,
    chunk_index   INTEGER NOT NULL,
    chunk_text    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_qa_doc_id ON qa_knowledge_doc(doc_id);

-- 15.2 向量索引表（离线批量构建，模型变更时全量重建）
CREATE TABLE IF NOT EXISTS qa_embedding (
    chunk_id      TEXT PRIMARY KEY,
    doc_id        TEXT NOT NULL,
    embedding     TEXT NOT NULL,
    model_name    TEXT NOT NULL,
    dim           INTEGER NOT NULL,
    built_at      TEXT NOT NULL
);

-- 15.3 索引元信息（切片策略、模型版本与构建时间，保证可复核）
CREATE TABLE IF NOT EXISTS qa_index_meta (
    meta_key      TEXT PRIMARY KEY,
    meta_value    TEXT NOT NULL
);

-- 15.4 问答评测集（不少于 20 题，覆盖口径/数据/混合/拒答四类）
CREATE TABLE IF NOT EXISTS qa_eval_case (
    case_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    question              TEXT NOT NULL UNIQUE,
    expected_intent       TEXT NOT NULL,
    expected_answer_points TEXT NOT NULL,
    should_refuse         INTEGER NOT NULL DEFAULT 0,
    category              TEXT NOT NULL,
    note                  TEXT
);

-- 15.5 问答日志（只追加不覆盖；敏感字段脱敏后留存）
CREATE TABLE IF NOT EXISTS qa_log (
    question_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id          TEXT NOT NULL,
    user_query        TEXT NOT NULL,
    intent            TEXT NOT NULL,
    answer            TEXT NOT NULL,
    citations         TEXT,
    data_time         TEXT,
    refused           INTEGER NOT NULL DEFAULT 0,
    latency_ms        INTEGER NOT NULL DEFAULT 0,
    feedback          TEXT,
    created_at        TEXT NOT NULL,
    retrieved_chunks  TEXT,
    generated_sql     TEXT,
    rag_mode          TEXT,
    output_check      TEXT
);
CREATE INDEX IF NOT EXISTS idx_qa_log_created ON qa_log(created_at);
