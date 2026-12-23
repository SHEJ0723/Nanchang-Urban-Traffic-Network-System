# -*- coding: utf-8 -*-
"""
generate_synthetic.py —— 合成轨迹与刷卡数据生成器
用途：
  1. 按南昌 18 条示意路网与通勤潮汐规律生成静态轨迹、刷卡 CSV；
  2. 按固定随机种子注入可控比例异常，用于验证 CL-01~CL-07 清洗规则；
  3. 输出生成清单（种子、参数、SHA-256），保证结果可复现、可复核。
合规：全部合成，vehicle_hash / card_hash 为带盐哈希，不产生真实个人信息。
"""
import csv
import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

import config as cfg


def interp_coord(coords, t):
    """在路段折线上按比例 t 插值经纬度，并加轻微抖动"""
    n = len(coords) - 1
    pos = min(n - 1, int(t * n))
    local = t * n - pos
    lat0, lon0 = coords[pos]
    lat1, lon1 = coords[pos + 1]
    return lat0 + (lat1 - lat0) * local, lon0 + (lon1 - lon0) * local


def weighted_hour(rng):
    """按通勤强度加权抽样小时，使早晚高峰样本更密集"""
    weights = [cfg.hour_factor(h) for h in range(24)]
    return rng.choices(range(24), weights=weights, k=1)[0]


def generate_trajectories(rng, batch_id, target):
    """生成轨迹行，并注入 5 类异常样本"""
    rows = []
    seg_map = {s[0]: s for s in cfg.SEGMENTS}
    seg_ids = list(seg_map.keys())
    base_dt = datetime.strptime(cfg.DEMO_DATE, "%Y-%m-%d")
    # 生成主样本
    for i in range(target):
        seg = seg_map[rng.choice(seg_ids)]
        hour = weighted_hour(rng)
        minute, second = rng.randint(0, 59), rng.randint(0, 59)
        ts = (base_dt + timedelta(hours=hour, minutes=minute, seconds=second)).strftime("%Y-%m-%d %H:%M:%S")
        lat, lon = interp_coord(seg[8], rng.random())
        # 位置抖动（约 20 米内）
        lat += rng.uniform(-0.0002, 0.0002)
        lon += rng.uniform(-0.0002, 0.0002)
        # 按路段承压系数折算高峰强度：跨江通道更堵，外围快速路更畅通
        pressure = cfg.SEGMENT_PRESSURE.get(seg[0], 1.0)
        eff_factor = 1.0 + (cfg.hour_factor(hour) - 1.0) * pressure
        speed = round(max(5.0, seg[6] / eff_factor * rng.uniform(0.90, 1.10)), 1)
        vid = "V" + format(rng.randint(1, 6000), "05d")
        rows.append([batch_id, vid, ts, round(lon, 6), round(lat, 6), speed, seg[0]])

    # 注入异常（按目标比例），记录注入数量便于与清洗命中数对账
    n = len(rows)
    injected = {"CL-01_dup": 0, "CL-02_ts": 0, "CL-03_geo": 0, "CL-04_drift": 0, "CL-05_extreme": 0}
    # CL-01 主键重复：复制若干行
    for _ in range(int(n * 0.004)):
        src = rng.choice(rows)
        rows.append(list(src))
        injected["CL-01_dup"] += 1
    # CL-02 时间戳非法或越出演示日期
    for _ in range(int(n * 0.003)):
        src = rng.choice(rows)
        r = list(src)
        r[2] = "2026-99-99 25:61:61" if rng.random() < 0.5 else "2026-10-15 08:00:00"
        rows.append(r)
        injected["CL-02_ts"] += 1
    # CL-03 经纬度越界
    for _ in range(int(n * 0.003)):
        src = rng.choice(rows)
        r = list(src)
        r[3] = 116.500000 if rng.random() < 0.5 else 115.100000
        rows.append(r)
        injected["CL-03_geo"] += 1
    # CL-04 漂移速度（超出限速 1.5 倍但仍在合理物理范围）
    for _ in range(int(n * 0.005)):
        src = rng.choice(rows)
        r = list(src)
        r[5] = round(seg_map[r[6]][5] * rng.uniform(1.6, 2.2), 1)
        rows.append(r)
        injected["CL-04_drift"] += 1
    # CL-05 极值异常（负速度或超过 200 km/h）
    for _ in range(int(n * 0.005)):
        src = rng.choice(rows)
        r = list(src)
        r[5] = -5.0 if rng.random() < 0.5 else round(rng.uniform(201, 260), 1)
        rows.append(r)
        injected["CL-05_extreme"] += 1
    rng.shuffle(rows)
    return rows, injected


def generate_card_trips(rng, batch_id, target):
    """生成合成刷卡进出站记录，注入 CL-07 时序异常"""
    zone_names = [z[1] for z in cfg.ZONES]
    base_dt = datetime.strptime(cfg.DEMO_DATE, "%Y-%m-%d")
    rows = []
    for i in range(target):
        hour = weighted_hour(rng)
        enter = base_dt + timedelta(hours=hour, minutes=rng.randint(0, 59))
        dur = rng.randint(8, 65)
        exit_t = enter + timedelta(minutes=dur)
        rows.append([
            batch_id,
            "C" + format(rng.randint(1, 30000), "06d"),
            enter.strftime("%Y-%m-%d %H:%M:%S"),
            exit_t.strftime("%Y-%m-%d %H:%M:%S"),
            rng.choice(zone_names),
            rng.choice(zone_names),
        ])
    injected_cl07 = 0
    for _ in range(int(target * 0.01)):
        r = list(rng.choice(rows))
        r[2], r[3] = r[3], r[2]  # 交换进出站时间，制造进站晚于出站
        rows.append(r)
        injected_cl07 += 1
    rng.shuffle(rows)
    return rows, injected_cl07


def main():
    cfg.SYNTH_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(cfg.RANDOM_SEED)
    batch_id = cfg.DEFAULT_BATCH_ID

    # 第 1 步：生成轨迹与刷卡数据
    traj_rows, injected = generate_trajectories(rng, batch_id, cfg.TRAJECTORY_TARGET)
    card_rows, cl07 = generate_card_trips(rng, batch_id, cfg.CARD_TRIP_TARGET)

    # 第 2 步：写入 CSV（原始留痕，不覆盖历史批次文件）
    traj_path = cfg.SYNTH_DIR / f"ods_trajectory_{batch_id}.csv"
    with open(traj_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["batch_id", "vehicle_hash", "ts", "lon", "lat", "speed", "segment_id"])
        w.writerows(traj_rows)

    card_path = cfg.SYNTH_DIR / f"ods_card_trip_{batch_id}.csv"
    with open(card_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["batch_id", "card_hash", "enter_ts", "exit_ts", "enter_zone", "exit_zone"])
        w.writerows(card_rows)

    # 第 3 步：写出可复现清单
    manifest = {
        "batch_id": batch_id,
        "demo_date": cfg.DEMO_DATE,
        "seed": cfg.RANDOM_SEED,
        "version": cfg.SYNTH_VERSION,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "files": {
            traj_path.name: {"rows": len(traj_rows), "sha256": cfg.sha256_of(traj_path)},
            card_path.name: {"rows": len(card_rows), "sha256": cfg.sha256_of(card_path)},
        },
        "injected_anomalies": dict(injected, **{"CL-07_ts_order": cl07}),
        "privacy": "全部为合成数据；vehicle_hash / card_hash 为模拟代号，不含真实个人与车辆信息",
    }
    manifest_path = cfg.SYNTH_DIR / f"generator_manifest_{batch_id}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "trajectory_rows": len(traj_rows), "card_rows": len(card_rows),
                      "injected": manifest["injected_anomalies"], "manifest": str(manifest_path)},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
