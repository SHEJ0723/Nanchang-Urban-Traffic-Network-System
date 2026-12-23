# -*- coding: utf-8 -*-
"""
run_pipeline.py —— 数据层一键流水线
顺序：生成合成数据 -> 官方公开数据入库 -> ODS 入库与清洗 -> 指标计算
用法：
  python run_pipeline.py                # 全流程（幂等重跑）
  python run_pipeline.py --skip-generate # 复用已有合成 CSV
  python run_pipeline.py --reset         # 删除数据库后重建
"""
import argparse
import subprocess
import sys
from pathlib import Path

import config as cfg

HERE = Path(__file__).resolve().parent


def run_script(name):
    """顺序执行子脚本，失败即中断并输出错误"""
    print(f"\n=== 执行 {name} ===")
    res = subprocess.run([sys.executable, str(HERE / name)], cwd=str(HERE))
    if res.returncode != 0:
        raise RuntimeError(f"{name} 执行失败，退出码 {res.returncode}")


def main():
    parser = argparse.ArgumentParser(description="南昌城市交通网数据层流水线")
    parser.add_argument("--reset", action="store_true", help="保留数据库文件，按批次数重新覆盖导入")
    parser.add_argument("--skip-generate", action="store_true", help="跳过合成数据生成，复用已有 CSV")
    args = parser.parse_args()

    if args.reset:
        print(f"按批次幂等覆盖导入（不删除数据库文件）：{cfg.DB_PATH}")

    if not args.skip_generate:
        run_script("generate_synthetic.py")
    run_script("ingest_public.py")
    run_script("clean_and_load.py")
    run_script("compute_metrics.py")
    print(f"\n流水线全部完成，数据库：{cfg.DB_PATH}")


if __name__ == "__main__":
    main()
