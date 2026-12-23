# -*- coding: utf-8 -*-
"""
test_api.py —— REST API 联调测试（标准库 urllib，无需额外依赖）
运行前需启动 API：/d/Anacondapath/python.exe 02_后端/api/start.py
输出：04_测试/api_test_result.json
"""
import json
import time
import urllib.error
import urllib.request
from urllib.parse import quote
from datetime import datetime
from pathlib import Path

BASE = "http://127.0.0.1:8000"
OUT = Path(__file__).resolve().parent / "api_test_result.json"

CASES = [
    ("GET", "/api/health", None),
    ("GET", "/api/segments?district=红谷滩", None),
    ("GET", "/api/traffic/map?hour=8", None),
    ("GET", "/api/traffic/hourly?segment_id=NC-001&start_hour=7&end_hour=9", None),
    ("GET", "/api/traffic/trend", None),
    ("GET", "/api/congestion/rank?hour=8&top_n=5", None),
    ("GET", "/api/congestion/level-share?hour=8", None),
    ("GET", "/api/congestion/alarms?hour=8&threshold=1.8", None),
    ("GET", "/api/transit/routes?keyword=22&limit=5", None),
    ("GET", "/api/transit/stations?kind=metro", None),
    ("GET", "/api/transit/stations?kind=bus", None),
    ("GET", "/api/od/matrix?period=am", None),
    ("GET", "/api/od/flows?period=pm&top_n=5", None),
    ("GET", "/api/quality/summary", None),
    ("POST", "/api/qa/ask", {"question": "早高峰哪条路最堵？"}),
    ("POST", "/api/qa/ask", {"question": "某辆车牌今天去过哪？"}),
    ("POST", "/api/qa/feedback", {"question_id": 1, "rating": "up"}),
    ("GET", "/api/qa/logs?limit=5", None),
]


def call(method, path, body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    safe_path = "".join(ch if ord(ch) < 128 else quote(ch) for ch in path)
    req = urllib.request.Request(BASE + safe_path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        status = resp.status
    return status, payload, round((time.perf_counter() - t0) * 1000, 1)


def main():
    results = []
    for method, path, body in CASES:
        try:
            status, payload, ms = call(method, path, body)
            ok = status == 200 and payload.get("code") == 0 and payload.get("data") is not None
            d = payload.get("data")
            if isinstance(d, list):
                size = f"list[{len(d)}]"
            elif isinstance(d, dict):
                size = "dict{" + ",".join(list(d.keys())[:4]) + "}"
            else:
                size = str(type(d).__name__)
            results.append({"case": f"{method} {path}", "status": status, "ok": ok,
                            "latency_ms": ms, "size": size,
                            "refused": (d.get("refused") if isinstance(d, dict) else None)})
        except Exception as e:
            results.append({"case": f"{method} {path}", "ok": False, "error": str(e)})
    passed = sum(1 for r in results if r.get("ok"))
    report = {
        "tested_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(results), "passed": passed, "failed": len(results) - passed,
        "results": results,
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"API 测试：{passed}/{len(results)} 通过")
    for r in results:
        print(" ", "PASS" if r.get("ok") else "FAIL", r["case"], r.get("size", ""), f"{r.get('latency_ms', '')}ms", r.get("error", ""))
    if passed != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
