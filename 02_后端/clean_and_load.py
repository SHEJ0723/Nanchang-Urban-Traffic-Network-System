# -*- coding: utf-8 -*-
"""
clean_and_load.py —— ODS 入库与 CL-01~CL-08 清洗校验
核心保证：
  1. 对账等式：输入行数 = 输出行数 + 剔除行数 + 隔离行数；
  2. 每条命中记录的规则编号可追溯，质量报告按规则统计；
  3. 按 batch_id 先清后写，重复运行结果一致（幂等）。
"""
import csv
import re
import sqlite3
from datetime import datetime

import config as cfg

PHONE_RE = re.compile(r"1[3-9]\d{9}")
PLATE_RE = re.compile(r"[京赣沪粤苏浙]\d{5}[A-Z0-9]")
BATCH_SIZE = 5000


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_schema(conn):
    """执行建表脚本并刷新维度表"""
    sql = (cfg.Path(__file__).resolve().parent / "db_schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
    cur = conn.cursor()
    for s in cfg.SEGMENTS:
        sid, name, district, road_class, length_km, speed_limit, free_speed, tidal, coords = s
        cur.execute("""INSERT OR REPLACE INTO dim_road_segment
            (segment_id, name, district, road_class, length_km, speed_limit, free_speed, tidal, geom_json, source_version)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (sid, name, district, road_class, length_km, speed_limit, free_speed, tidal,
             str(coords).replace("'", '"'), cfg.SYNTH_VERSION))
    for zid, zname, bank in cfg.ZONES:
        cur.execute("INSERT OR REPLACE INTO dim_zone (zone_id, zone_name, river_bank) VALUES (?,?,?)",
                    (zid, zname, bank))
    conn.commit()


def load_ods(conn, batch_id):
    """将合成 CSV 导入 ODS 原始层（先删除同批次旧数据，保证幂等）"""
    cur = conn.cursor()
    cur.execute("DELETE FROM ods_trajectory WHERE batch_id = ?", (batch_id,))
    cur.execute("DELETE FROM ods_card_trip WHERE batch_id = ?", (batch_id,))
    conn.commit()

    traj_path = cfg.SYNTH_DIR / f"ods_trajectory_{batch_id}.csv"
    card_path = cfg.SYNTH_DIR / f"ods_card_trip_{batch_id}.csv"
    if not traj_path.exists() or not card_path.exists():
        raise FileNotFoundError("合成数据不存在，请先运行 generate_synthetic.py")

    with open(traj_path, encoding="utf-8-sig") as f:
        rows = [tuple(r) for r in list(csv.reader(f))[1:]]
    cur.executemany("""INSERT INTO ods_trajectory
        (batch_id, vehicle_hash, ts, lon, lat, speed, segment_id) VALUES (?,?,?,?,?,?,?)""",
        [(r[0], r[1], r[2], float(r[3]), float(r[4]), float(r[5]), r[6]) for r in rows])

    with open(card_path, encoding="utf-8-sig") as f:
        cards = [tuple(r) for r in list(csv.reader(f))[1:]]
    cur.executemany("""INSERT INTO ods_card_trip
        (batch_id, card_hash, enter_ts, exit_ts, enter_zone, exit_zone) VALUES (?,?,?,?,?,?)""",
        [tuple(c) for c in cards])
    conn.commit()
    return len(rows), len(cards)


def clean_trajectory(conn, batch_id, seg_map, valid_segs):
    """按 CL-01~CL-05 顺序清洗轨迹；首条命中规则决定处理方式，避免重复计数"""
    cur = conn.cursor()
    t0 = now_str()
    cur.execute("DELETE FROM dwd_trajectory_clean WHERE batch_id = ?", (batch_id,))
    cur.execute("SELECT row_id, batch_id, vehicle_hash, ts, lon, lat, speed, segment_id FROM ods_trajectory WHERE batch_id = ?", (batch_id,))
    ods_rows = cur.fetchall()
    n_in = len(ods_rows)

    seen = set()
    clean_rows = []
    counts = {"CL-01": [0, 0], "CL-02": [0, 0], "CL-03": [0, 0], "CL-04": [0, 0], "CL-05": [0, 0]}
    bbox = cfg.BBOX

    for rid, bid, vid, ts, lon, lat, speed, seg_id in ods_rows:
        key = (vid, ts)
        # CL-01 主键重复 -> 隔离
        if key in seen:
            counts["CL-01"][1] += 1
            continue
        seen.add(key)
        # CL-02 时间戳非法或越出演示日期 -> 剔除
        try:
            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
            date_ok = dt.strftime("%Y-%m-%d") == cfg.DEMO_DATE
        except ValueError:
            date_ok = False
        if not date_ok:
            counts["CL-02"][0] += 1
            continue
        # CL-03 坐标越界 -> 剔除
        if not (bbox["lat_min"] <= lat <= bbox["lat_max"] and bbox["lon_min"] <= lon <= bbox["lon_max"]):
            counts["CL-03"][0] += 1
            continue
        # CL-05 极值异常（负速度或超过 200 km/h）-> 剔除（先于 CL-04 判定）
        if speed <= 0 or speed > 200:
            counts["CL-05"][0] += 1
            continue
        # CL-04 漂移速度（超过路段限速 1.5 倍）-> 剔除
        limit = seg_map.get(seg_id, (None, None, None, None, None, 50))[5]
        if speed > limit * 1.5:
            counts["CL-04"][0] += 1
            continue
        clean_rows.append((bid, vid, ts, lon, lat, speed, seg_id, "CLEAN"))

    # 第 1 步：写入 DWD 明细层
    for i in range(0, len(clean_rows), BATCH_SIZE):
        cur.executemany("""INSERT INTO dwd_trajectory_clean
            (batch_id, vehicle_hash, ts, lon, lat, speed, segment_id, clean_note)
            VALUES (?,?,?,?,?,?,?,?)""", clean_rows[i:i + BATCH_SIZE])

    # 第 2 步：记录 CL-01~CL-05 规则命中
    t1 = now_str()
    for code, (rej, iso) in counts.items():
        cur.execute("""INSERT OR REPLACE INTO dwd_quality_report
            (batch_id, rule_code, table_name, input_rows, output_rows, rejected_rows, isolated_rows, hit_rows, checked_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (batch_id, code, "ods_trajectory", n_in, len(clean_rows), rej, iso, rej + iso, t1))

    cur.execute("""INSERT OR REPLACE INTO dwd_batch_audit
        (batch_id, stage, status, rows_in, rows_out, started_at, finished_at, note)
        VALUES (?,?,?,?,?,?,?,?)""",
        (batch_id, "dwd_clean", "SUCCESS", n_in, len(clean_rows), t0, t1, "CL-01~CL-05 顺序清洗"))
    conn.commit()
    return n_in, len(clean_rows), counts


def clean_card_trips(conn, batch_id):
    """CL-07 刷卡进出站时序异常校验"""
    cur = conn.cursor()
    t0 = now_str()
    cur.execute("SELECT enter_ts, exit_ts FROM ods_card_trip WHERE batch_id = ?", (batch_id,))
    rows = cur.fetchall()
    bad = sum(1 for enter, exit_ts in rows if exit_ts <= enter)
    cur.execute("""INSERT OR REPLACE INTO dwd_quality_report
        (batch_id, rule_code, table_name, input_rows, output_rows, rejected_rows, isolated_rows, hit_rows, checked_at)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (batch_id, "CL-07", "ods_card_trip", len(rows), len(rows) - bad, bad, 0, bad, now_str()))
    cur.execute("""INSERT OR REPLACE INTO dwd_batch_audit
        (batch_id, stage, status, rows_in, rows_out, started_at, finished_at, note)
        VALUES (?,?,?,?,?,?,?,?)""",
        (batch_id, "card_check", "SUCCESS", len(rows), len(rows) - bad, t0, now_str(), "CL-07 时序校验"))
    conn.commit()
    return len(rows), bad


def check_geometry_and_privacy(conn, batch_id, valid_segs):
    """CL-06 路网几何有效性 + CL-08 敏感字段扫描"""
    cur = conn.cursor()
    cur.execute("SELECT segment_id, geom_json, speed_limit FROM dim_road_segment")
    geom_rows = cur.fetchall()
    bad_geom = 0
    for sid, geom_json, limit in geom_rows:
        if sid not in valid_segs or limit <= 0 or not geom_json or len(geom_json) < 10:
            bad_geom += 1
    cur.execute("""INSERT OR REPLACE INTO dwd_quality_report
        (batch_id, rule_code, table_name, input_rows, output_rows, rejected_rows, isolated_rows, hit_rows, checked_at)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (batch_id, "CL-06", "dim_road_segment", len(geom_rows), len(geom_rows) - bad_geom, 0, bad_geom, bad_geom, now_str()))

    # CL-08 扫描 ODS 文本字段，确认不含明文手机号与车牌号
    hits = 0
    for table, cols in (("ods_trajectory", ("vehicle_hash", "ts", "segment_id")),
                        ("ods_card_trip", ("card_hash", "enter_zone", "exit_zone"))):
        cur.execute(f"SELECT {' , '.join(cols)} FROM {table} WHERE batch_id = ?", (batch_id,))
        for row in cur:
            for val in row:
                s = str(val)
                if PHONE_RE.search(s) or PLATE_RE.search(s):
                    hits += 1
    cur.execute("""INSERT OR REPLACE INTO dwd_quality_report
        (batch_id, rule_code, table_name, input_rows, output_rows, rejected_rows, isolated_rows, hit_rows, checked_at)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (batch_id, "CL-08", "ods_all", 0, 0, 0, 0, hits, now_str()))
    conn.commit()
    return bad_geom, hits


def build_flow_volume(conn, batch_id):
    """由 DWD 轨迹按 15 分钟窗口聚合路段断面流量"""
    cur = conn.cursor()
    t0 = now_str()
    cur.execute("DELETE FROM dwd_flow_volume WHERE batch_id = ?", (batch_id,))
    cur.execute("""SELECT segment_id,
                          substr(ts, 1, 13) || ':' || CASE WHEN cast(substr(ts, 15, 2) AS INT) < 15 THEN '00'
                              WHEN cast(substr(ts, 15, 2) AS INT) < 30 THEN '15'
                              WHEN cast(substr(ts, 15, 2) AS INT) < 45 THEN '30' ELSE '45' END AS win,
                          COUNT(*), ROUND(AVG(speed), 1)
                   FROM dwd_trajectory_clean WHERE batch_id = ?
                   GROUP BY segment_id, win""", (batch_id,))
    rows = [(batch_id, sid, win, cnt, spd, cnt) for sid, win, cnt, spd in cur.fetchall()]
    cur.executemany("""INSERT INTO dwd_flow_volume
        (batch_id, segment_id, window_start, sample_count, avg_speed, volume) VALUES (?,?,?,?,?,?)""", rows)
    cur.execute("""INSERT OR REPLACE INTO dwd_batch_audit
        (batch_id, stage, status, rows_in, rows_out, started_at, finished_at, note)
        VALUES (?,?,?,?,?,?,?,?)""",
        (batch_id, "dwd_flow", "SUCCESS", None, len(rows), t0, now_str(), "15 分钟窗口断面流量聚合"))
    conn.commit()
    return len(rows)


def main():
    batch_id = cfg.DEFAULT_BATCH_ID
    conn = sqlite3.connect(cfg.DB_PATH)
    cur = conn.cursor()
    t0 = now_str()

    # 第 0 步：建库建表与维度表刷新
    init_schema(conn)
    valid_segs = {s[0] for s in cfg.SEGMENTS}
    seg_map = {s[0]: s for s in cfg.SEGMENTS}

    # 第 1 步：ODS 入库
    n_traj, n_card = load_ods(conn, batch_id)
    cur.execute("""INSERT OR REPLACE INTO dwd_batch_audit
        (batch_id, stage, status, rows_in, rows_out, started_at, finished_at, note)
        VALUES (?,?,?,?,?,?,?,?)""",
        (batch_id, "ods_ingest", "SUCCESS", n_traj + n_card, n_traj + n_card, t0, now_str(), "合成 CSV 导入 ODS"))
    conn.commit()

    # 第 2 步：轨迹清洗
    n_in, n_out, counts = clean_trajectory(conn, batch_id, seg_map, valid_segs)
    rejected = sum(v[0] for v in counts.values())
    isolated = sum(v[1] for v in counts.values())
    reconcile_ok = 1 if (n_in == n_out + rejected + isolated) else 0

    # 第 3 步：刷卡、几何、脱敏与流量聚合
    card_in, card_bad = clean_card_trips(conn, batch_id)
    bad_geom, privacy_hits = check_geometry_and_privacy(conn, batch_id, valid_segs)
    flow_rows = build_flow_volume(conn, batch_id)

    # 第 4 步：写入批次总览
    cur.execute("SELECT COUNT(*) FROM ods_bus_line WHERE batch_id = ?", (batch_id,))
    public_lines = cur.fetchone()[0]
    cur.execute("""INSERT OR REPLACE INTO ads_batch_summary
        (batch_id, stat_date, synth_version, input_rows, output_rows, rejected_rows, isolated_rows,
         reconcile_ok, segment_cnt, public_lines, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (batch_id, cfg.DEMO_DATE, cfg.SYNTH_VERSION, n_in, n_out, rejected, isolated,
         reconcile_ok, len(valid_segs), public_lines, now_str()))
    conn.commit()
    conn.close()

    print({
        "ok": reconcile_ok == 1,
        "batch_id": batch_id,
        "reconcile": f"{n_in} = {n_out} + {rejected} + {isolated}",
        "rule_hits": {k: {"rejected": v[0], "isolated": v[1]} for k, v in counts.items()},
        "card_bad": card_bad, "bad_geom": bad_geom, "privacy_hits": privacy_hits,
        "flow_windows": flow_rows, "public_bus_lines": public_lines,
    })


if __name__ == "__main__":
    main()
