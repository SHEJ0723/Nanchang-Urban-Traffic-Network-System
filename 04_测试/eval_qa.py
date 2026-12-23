# -*- coding: utf-8 -*-
"""
eval_qa.py —— 智能问答评测集导入与自动评测
对应需求文档第 6 章表 11 / 表 13：
  1. 将 03_数据/qa_eval_cases.json（25 题）导入 qa_eval_case 表；
  2. 默认通过 HTTP POST /api/qa/ask 做端到端评测，逐题记录意图、引用、拒答与耗时；
  3. 计算意图准确率、要点命中率、引用命中率、拒答准确率、幻觉率、平均响应时间；
  4. 支持 --min-score 在进程内修改 RAG 阈值做「AI 建议验证闭环」对比实验。

用法：
  /d/Anacondapath/python.exe eval_qa.py                     # 端到端 HTTP 评测
  /d/Anacondapath/python.exe eval_qa.py --mode local --min-score 0.30
"""
import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "02_后端"
sys.path.insert(0, str(BACKEND))

import config as cfg  # noqa: E402
import rag_index as rag  # noqa: E402
from api import qa as qa_service  # noqa: E402

CASES_PATH = ROOT / "03_数据" / "qa_eval_cases.json"
RESULT_PATH = ROOT / "04_测试" / "qa_eval_result.json"
API_URL = "http://127.0.0.1:8000/api/qa/ask"


def import_cases(cases):
    """将评测集幂等导入 qa_eval_case 表"""
    import sqlite3
    conn = sqlite3.connect(cfg.DB_PATH)
    cur = conn.cursor()
    cur.execute("DELETE FROM qa_eval_case")
    for c in cases:
        cur.execute("""INSERT INTO qa_eval_case
            (question, expected_intent, expected_answer_points, should_refuse, category, note)
            VALUES (?,?,?,?,?,?)""",
            (c["question"], c["expected_intent"], json.dumps(c["expected_answer_points"], ensure_ascii=False),
             c["should_refuse"], c["category"], "固定种子评测集 v1"))
    conn.commit()
    conn.close()


def call_http(question):
    """调用真实 REST API，同时测量端到端耗时"""
    t0 = time.perf_counter()
    body = json.dumps({"question": question}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    elapsed = int((time.perf_counter() - t0) * 1000)
    data = payload["data"]
    data["e2e_ms"] = elapsed
    return data


def call_local(question):
    """进程内直调问答函数，用于阈值对比等受控实验（不写 qa_log）"""
    return qa_service.answer(question)


def run_eval(cases, mode="http", min_score=None, label="baseline"):
    if min_score is not None:
        rag.MIN_SCORE = min_score
    fn = call_http if mode == "http" else call_local
    rows = []
    for idx, c in enumerate(cases, 1):
        try:
            r = fn(c["question"])
        except Exception as exc:
            r = {"answer": "", "intent": "error", "citations": [], "retrieved_chunks": [],
                 "generated_sql": "", "refused": True, "output_check": "ERROR:" + str(exc),
                 "data_time": "", "latency_ms": 0, "e2e_ms": 0}
        actual = r["intent"]
        refused = bool(r["refused"])
        cites = r.get("citations") or []
        points = c["expected_answer_points"]
        point_hit = sum(1 for p in points if p.lower() in r["answer"].lower()) / len(points) if points else 1.0
        intent_ok = (actual == c["expected_intent"])
        refuse_ok = (refused == bool(c["should_refuse"]))
        # 引用命中：应引用题必须有引用且至少有检索片段或参数化查询依据
        need_cite = (not c["should_refuse"])
        cite_ok = (bool(cites) and (bool(r.get("retrieved_chunks")) or bool(r.get("generated_sql")))) if need_cite else (not cites)
        # 幻觉判定：输出校验失败 / 应引用却无引用 / 拒答题却给出实质数值结论
        check = r.get("output_check", "")
        hallucinated = (check.startswith("FAIL") or (need_cite and not cite_ok)
                        or (c["should_refuse"] and not refused))
        rows.append({
            "case_no": idx, "question": c["question"], "category": c["category"],
            "expected_intent": c["expected_intent"], "actual_intent": actual,
            "should_refuse": bool(c["should_refuse"]), "refused": refused,
            "intent_ok": intent_ok, "refuse_ok": refuse_ok, "cite_ok": cite_ok,
            "point_hit_rate": round(point_hit, 3), "hallucinated": hallucinated,
            "output_check": check, "latency_ms": r.get("latency_ms", 0),
            "e2e_ms": r.get("e2e_ms", 0), "citation_count": len(cites),
        })
    n = len(rows)
    should_refuse_n = sum(1 for r in rows if r["should_refuse"])
    need_cite_n = n - should_refuse_n
    summary = {
        "label": label, "mode": mode, "min_score": rag.MIN_SCORE,
        "total_cases": n,
        "intent_accuracy": round(sum(r["intent_ok"] for r in rows) / n, 4),
        "point_hit_rate": round(sum(r["point_hit_rate"] for r in rows) / n, 4),
        "citation_hit_rate": round(sum(r["cite_ok"] for r in rows if not r["should_refuse"]) / max(1, need_cite_n), 4),
        "refuse_accuracy": round(sum(r["refuse_ok"] for r in rows if r["should_refuse"]) / max(1, should_refuse_n), 4),
        "hallucination_rate": round(sum(r["hallucinated"] for r in rows) / n, 4),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / n, 1),
        "avg_e2e_ms": round(sum(r["e2e_ms"] for r in rows) / n, 1),
        "kb_meta": rag.index_meta(),
        "evaluated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    return summary, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["http", "local"], default="http")
    ap.add_argument("--min-score", type=float, default=None, help="仅 local 模式用于阈值对比实验")
    ap.add_argument("--label", default="baseline")
    ap.add_argument("--out", default=str(RESULT_PATH))
    args = ap.parse_args()

    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    import_cases(cases)
    summary, rows = run_eval(cases, args.mode, args.min_score, args.label)
    output = {"summary": summary, "cases": rows}
    Path(args.out).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== 评测汇总 ===")
    for k, v in summary.items():
        if k != "kb_meta":
            print(f"  {k}: {v}")
    print("=== 逐题结果 ===")
    for r in rows:
        flag = "OK " if (r["intent_ok"] and r["cite_ok"] and r["refuse_ok"] and not r["hallucinated"]) else "ERR"
        print(f"  {flag} #{r['case_no']:02d} [{r['category']}] {r['question']}"
              f" | 期望={r['expected_intent']} 实际={r['actual_intent']}"
              f" 要点={r['point_hit_rate']} 引用={r['citation_count']} 拒答={r['refused']}"
              f" 校验={r['output_check']} {r['e2e_ms']}ms")


if __name__ == "__main__":
    main()
