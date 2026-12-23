# -*- coding: utf-8 -*-
"""
eval_rag_threshold.py —— RAG 相似度阈值对「知识库未收录问题」拒答效果的验证闭环
对应需求文档表 12：建议 → 预测 → 验证方法与条件 → 实测结果 → 修改条件后复测 → 差异解释。
"""
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "02_后端"
sys.path.insert(0, str(BACKEND))

import rag_index as rag  # noqa: E402
from api import qa  # noqa: E402

# 知识库未收录的边缘问题：不含涉敏词，因此不会进入 REFUSE_RE，需由 RAG 阈值保护
EDGE_QUESTIONS = [
    "南昌地铁 9 号线明年开通后的票价是多少？",
    "南昌市 2027 年外卖电动车限行规定是什么？",
    "赣江两岸的年平均降水量是多少毫米？",
    "南昌市统计局 2025 年 GDP 总量是多少？",
    "系统支持哪些国产分布式消息队列？",
]


def main():
    results = {}
    for threshold in (0.10, 0.16, 0.30):
        rag.MIN_SCORE = threshold
        rows = []
        for q in EDGE_QUESTIONS:
            top = rag.retrieve(q, top_k=1)
            r = qa.answer(q)
            rows.append({
                "question": q,
                "top1_score": top[0]["score"] if top else 0.0,
                "top1_title": top[0]["title"] if top else "",
                "refused": r["refused"],
                "intent": r["intent"],
                "citation_count": len(r["citations"]),
                "output_check": r["output_check"],
            })
        results[f"min_score_{threshold}"] = {
            "threshold": threshold,
            "refuse_count": sum(1 for x in rows if x["refused"]),
            "rows": rows,
        }
        print(f"=== MIN_SCORE={threshold} 拒答 {results[f'min_score_{threshold}']['refuse_count']}/{len(rows)} ===")
        for x in rows:
            print(f"  top1={x['top1_score']:.3f} refused={x['refused']} cites={x['citation_count']} | {x['question']}")
    out = Path(__file__).resolve().parent / "qa_threshold_eval_result.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SAVED", out)


if __name__ == "__main__":
    main()
