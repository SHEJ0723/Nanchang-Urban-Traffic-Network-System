# -*- coding: utf-8 -*-
"""
eval_schema_qa.py —— 21 张表结构问答专项评测

做法：
  1. 从 SQLite 实际库读取 21 张表及其字段清单（与表结构字典同源）；
  2. 每张表生成 2 道题：「{table} 表有哪些字段？」与「{table} 是做什么的？」；
  3. 通过 HTTP POST /api/qa/ask 端到端提问，校验：
     - 意图为 doc、未拒答、输出校验 PASS；
     - 引用来源为《数据库表结构字典（21 张表）》，且切片小节包含该表名；
     - 字段题：回答包含该表全部字段名；用途题：回答含「用途：」与表名；
  4. 另加 2 道总览/定位题：数据库表数量、向量索引所在表；
  5. 汇总通过率与平均耗时，写入 04_测试/qa_schema_eval_result.json。
"""
import json
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "02_后端"
sys.path.insert(0, str(BACKEND))

import config as cfg  # noqa: E402

API_URL = "http://127.0.0.1:8000/api/qa/ask"
OUT_PATH = Path(__file__).resolve().parent / "qa_schema_eval_result.json"
DOC_TITLE = "数据库表结构字典（21 张表）"


def load_tables():
    conn = sqlite3.connect(f"file:{cfg.DB_PATH}?mode=ro", uri=True)
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    info = {}
    for t in tables:
        info[t] = [r[1] for r in conn.execute(f"PRAGMA table_info({t})")]
    conn.close()
    return info


def ask(question):
    body = json.dumps({"question": question}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    e2e = int((time.perf_counter() - t0) * 1000)
    data = payload["data"]
    return data, e2e


def judge_common(data):
    cites = data.get("citations") or []
    cite_text = " ".join(cites)
    retrieved = data.get("retrieved_chunks") or []
    return {
        "intent": data.get("intent"),
        "refused": bool(data.get("refused")),
        "output_check": data.get("output_check", ""),
        "cite_ok": DOC_TITLE in cite_text,
        "sections": [r.get("section", "") for r in retrieved],
    }


def main():
    info = load_tables()
    rows = []
    t0 = time.perf_counter()
    for table, cols in info.items():
        # 题 1：字段清单
        q1 = f"{table} 表有哪些字段？"
        d1, ms1 = ask(q1)
        c1 = judge_common(d1)
        ans1 = d1.get("answer", "")
        missing = [c for c in cols if c.lower() not in ans1.lower()]
        sec_ok1 = any(table.lower() in s.lower() for s in c1["sections"])
        pass1 = (not c1["refused"] and c1["intent"] == "doc" and c1["output_check"] == "PASS"
                 and c1["cite_ok"] and sec_ok1 and not missing)
        rows.append({
            "table": table, "kind": "fields", "question": q1, "passed": pass1,
            "refused": c1["refused"], "intent": c1["intent"], "output_check": c1["output_check"],
            "cite_ok": c1["cite_ok"], "section_ok": sec_ok1,
            "field_total": len(cols), "field_missing": missing,
            "latency_ms": d1.get("latency_ms", 0), "e2e_ms": ms1,
            "answer_preview": ans1[:160],
        })
        # 题 2：表用途
        q2 = f"{table} 是做什么的？"
        d2, ms2 = ask(q2)
        c2 = judge_common(d2)
        ans2 = d2.get("answer", "")
        sec_ok2 = any(table.lower() in s.lower() for s in c2["sections"])
        pass2 = (not c2["refused"] and c2["intent"] == "doc" and c2["output_check"] == "PASS"
                 and c2["cite_ok"] and sec_ok2 and "用途：" in ans2 and table.lower() in ans2.lower())
        rows.append({
            "table": table, "kind": "purpose", "question": q2, "passed": pass2,
            "refused": c2["refused"], "intent": c2["intent"], "output_check": c2["output_check"],
            "cite_ok": c2["cite_ok"], "section_ok": sec_ok2,
            "field_total": None, "field_missing": [],
            "latency_ms": d2.get("latency_ms", 0), "e2e_ms": ms2,
            "answer_preview": ans2[:160],
        })

    # 总览 / 定位题
    extra_cases = [
        ("数据库一共有多少张表？", ["21", "张表"], "数据库表结构总览"),
        ("哪个表存了向量索引？", ["qa_embedding"], "qa_embedding"),
    ]
    for question, must, expect_section in extra_cases:
        d, ms = ask(question)
        c = judge_common(d)
        ans = d.get("answer", "")
        sec_ok = any(expect_section.lower() in s.lower() for s in c["sections"])
        passed = (not c["refused"] and c["intent"] == "doc" and c["output_check"] == "PASS"
                  and c["cite_ok"] and all(m.lower() in ans.lower() for m in must))
        rows.append({
            "table": "(总览)" if "张表" in question else "qa_embedding", "kind": "overview",
            "question": question, "passed": passed, "refused": c["refused"], "intent": c["intent"],
            "output_check": c["output_check"], "cite_ok": c["cite_ok"], "section_ok": sec_ok,
            "field_total": None, "field_missing": [],
            "latency_ms": d.get("latency_ms", 0), "e2e_ms": ms,
            "answer_preview": ans[:160],
        })

    total = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    field_rows = [r for r in rows if r["kind"] == "fields"]
    purpose_rows = [r for r in rows if r["kind"] == "purpose"]
    summary = {
        "total_tables": len(info),
        "total_questions": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4),
        "fields_pass": sum(1 for r in field_rows if r["passed"]),
        "fields_total": len(field_rows),
        "purpose_pass": sum(1 for r in purpose_rows if r["passed"]),
        "purpose_total": len(purpose_rows),
        "field_coverage_rate": round(
            sum(r["field_total"] - len(r["field_missing"]) for r in field_rows) /
            max(1, sum(r["field_total"] for r in field_rows)), 4),
        "refuse_count": sum(1 for r in rows if r["refused"]),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / total, 1),
        "avg_e2e_ms": round(sum(r["e2e_ms"] for r in rows) / total, 1),
        "wall_ms": int((time.perf_counter() - t0) * 1000),
        "evaluated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    OUT_PATH.write_text(json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print("=== 21 张表结构问答专项评测 ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print("=== 未通过题目 ===")
    bad = [r for r in rows if not r["passed"]]
    if not bad:
        print("  （无）")
    for r in bad:
        print(f"  FAIL [{r['kind']}] {r['question']} | refused={r['refused']} intent={r['intent']}"
              f" check={r['output_check']} cite_ok={r['cite_ok']} missing={r['field_missing']}"
              f" | {r['answer_preview']}")
    print("SAVED", OUT_PATH)


if __name__ == "__main__":
    main()
