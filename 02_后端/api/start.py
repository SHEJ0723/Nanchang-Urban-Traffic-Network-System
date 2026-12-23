# -*- coding: utf-8 -*-
"""
start.py —— 一键启动 REST API 服务
用法：/d/Anacondapath/python.exe 02_后端/api/start.py
"""
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
os.chdir(BACKEND_DIR)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn

if __name__ == "__main__":
    print("API 文档：http://127.0.0.1:8000/docs")
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=False)
