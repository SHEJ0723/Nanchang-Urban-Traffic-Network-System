# -*- coding: utf-8 -*-
"""
api/db.py —— REST API 数据库连接与统一响应工具
安全约束：查询接口使用只读连接（PRAGMA query_only=ON），仅问答日志表使用可写连接。
"""
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# 让 api 包可直接导入上层 config.py
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config as cfg


def get_read_conn():
    """只读连接：所有业务查询走此连接，禁止任何写入操作"""
    conn = sqlite3.connect(f"file:{cfg.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def get_write_conn():
    """可写连接：仅用于 qa_log 问答日志与反馈写入"""
    conn = sqlite3.connect(cfg.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def rows_to_dicts(rows):
    """sqlite3.Row 列表转普通字典列表"""
    return [dict(r) for r in rows]


def meta_base(batch_id=None, data_time=None, **extra):
    """统一元数据：标注数据时间、版本与合成性质，避免脱离上下文被误读"""
    meta = {
        "batch_id": batch_id or cfg.DEFAULT_BATCH_ID,
        "stat_date": cfg.DEMO_DATE,
        "data_time": data_time or f"{cfg.DEMO_DATE} 08:00:00",
        "source_version": cfg.SYNTH_VERSION,
        "synthetic": True,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    meta.update(extra)
    return meta


def ok(data, meta=None):
    """统一成功响应结构"""
    return {"code": 0, "message": "ok", "data": data, "meta": meta or meta_base()}


def err(message, code=1):
    """统一错误响应结构"""
    return {"code": code, "message": message, "data": None, "meta": meta_base()}
