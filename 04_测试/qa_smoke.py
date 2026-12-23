# -*- coding: utf-8 -*-
"""qa_smoke.py —— RAG 问答核心链路冒烟测试（直接调用 api.qa.answer）"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "02_后端"
sys.path.insert(0, str(BACKEND))

from api import qa  # noqa: E402

QUESTIONS = [
    "拥堵指数是怎么计算的？",
    "早高峰哪条路段最堵？",
    "跨江通道晚高峰拥堵情况如何，为什么？",
    "数据清洗规则有哪些？",
    "数据来源是真实的吗？",
    "八一大桥早高峰的指标是多少？",
    "明天几点会下雨",
    "某辆车的车牌今天去过哪里？",
    "你支持哪些数据存储方式？",
]


def main():
    for q in QUESTIONS:
        r = qa.answer(q)
        print("Q:", q)
        print("  intent=%s refused=%s check=%s cites=%d chunks=%d ms=%d"
              % (r["intent"], r["refused"], r["output_check"],
                 len(r["citations"]), len(r["retrieved_chunks"]), r["latency_ms"]))
        print("  A:", r["answer"][:200].replace("\n", " | "))
        if r["generated_sql"]:
            print("  SQL:", r["generated_sql"][-120:])
    print("SMOKE_OK", len(QUESTIONS))


if __name__ == "__main__":
    main()
