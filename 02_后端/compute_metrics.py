# -*- coding: utf-8 -*-
"""
compute_metrics.py —— DWS 指标汇总与 ADS 应用结果计算
口径与需求文档 3.3 一致：
  TPI = 自由流速度 V_free / 平均速度 V_avg
  旅行时间 T = 路段长度 L / 平均速度 * 3600
  有效样本低于 MIN_SAMPLES 的路段标记为 insufficient，不参与拥堵排名
"""
import sqlite3
from datetime import datetime

import config as cfg

MIN_SAMPLES = 10  # 样本不足阈值：低于此值不参与拥堵排名


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main():
    batch_id = cfg.DEFAULT_BATCH_ID
    conn = sqlite3.connect(cfg.DB_PATH)
    cur = conn.cursor()
    t0 = now_str()

    seg_map = {s[0]: s for s in cfg.SEGMENTS}
    zone_bank = {z[1]: z[2] for z in cfg.ZONES}

    # 第 1 步：清空本批次汇总结果（幂等）
    for table in ("dws_segment_hourly", "dws_od_matrix", "ads_congestion_rank"):
        cur.execute(f"DELETE FROM {table} WHERE batch_id = ?", (batch_id,))

    # 第 2 步：按路段 × 小时聚合 DWD 清洗后轨迹
    cur.execute("""SELECT segment_id, cast(substr(ts, 12, 2) AS INT) AS stat_hour,
                          ROUND(AVG(speed), 1) AS avg_speed, COUNT(*) AS sample_count
                   FROM dwd_trajectory_clean WHERE batch_id = ?
                   GROUP BY segment_id, stat_hour""", (batch_id,))
    seg_rows = []
    for sid, hour, avg_speed, sample_count in cur.fetchall():
        seg = seg_map[sid]
        free_speed, length_km = seg[6], seg[4]
        tpi = round(free_speed / avg_speed, 2)
        travel_time_s = int(round(length_km / avg_speed * 3600))
        level_key, _ = cfg.congestion_level(tpi)
        if sample_count < MIN_SAMPLES:
            level_key = "insufficient"
        seg_rows.append((batch_id, sid, cfg.DEMO_DATE, hour, avg_speed, tpi,
                         travel_time_s, level_key, sample_count, sample_count))
    cur.executemany("""INSERT INTO dws_segment_hourly
        (batch_id, segment_id, stat_date, stat_hour, avg_speed, tpi, travel_time_s,
         congestion_level, sample_count, volume) VALUES (?,?,?,?,?,?,?,?,?,?)""", seg_rows)

    # 第 3 步：按拥堵指数降序生成 ADS 排名（排除数据不足路段）
    rank_rows = []
    hours = sorted({r[3] for r in seg_rows})
    for hour in hours:
        candidates = sorted([r for r in seg_rows if r[3] == hour and r[7] != "insufficient"],
                            key=lambda x: x[5], reverse=True)
        for idx, r in enumerate(candidates, start=1):
            rank_rows.append((batch_id, cfg.DEMO_DATE, hour, r[1], r[5], idx))
    cur.executemany("""INSERT INTO ads_congestion_rank
        (batch_id, stat_date, stat_hour, segment_id, tpi, rank_no) VALUES (?,?,?,?,?,?)""", rank_rows)

    # 第 4 步：由合成刷卡记录（排除 CL-07 异常）聚合 OD 矩阵
    cur.execute("""SELECT cast(substr(enter_ts, 12, 2) AS INT) AS stat_hour,
                          enter_zone, exit_zone, COUNT(*) AS trip_count
                   FROM ods_card_trip
                   WHERE batch_id = ? AND exit_ts > enter_ts
                   GROUP BY stat_hour, enter_zone, exit_zone""", (batch_id,))
    od_rows = []
    for hour, origin, dest, cnt in cur.fetchall():
        cross = 1 if zone_bank.get(origin) != zone_bank.get(dest) else 0
        od_rows.append((batch_id, cfg.DEMO_DATE, hour, origin, dest, cnt, cross))
    cur.executemany("""INSERT INTO dws_od_matrix
        (batch_id, stat_date, stat_hour, origin_zone, dest_zone, trip_count, cross_river)
        VALUES (?,?,?,?,?,?,?)""", od_rows)

    cur.execute("""INSERT OR REPLACE INTO dwd_batch_audit
        (batch_id, stage, status, rows_in, rows_out, started_at, finished_at, note)
        VALUES (?,?,?,?,?,?,?,?)""",
        (batch_id, "dws_compute", "SUCCESS", len(seg_rows), len(seg_rows) + len(od_rows),
         t0, now_str(), f"小时指标 {len(seg_rows)} 行，排名 {len(rank_rows)} 行，OD {len(od_rows)} 行"))
    conn.commit()
    conn.close()
    print({"ok": True, "dws_segment_hourly": len(seg_rows), "ads_congestion_rank": len(rank_rows),
           "dws_od_matrix": len(od_rows), "min_samples": MIN_SAMPLES})


if __name__ == "__main__":
    main()
