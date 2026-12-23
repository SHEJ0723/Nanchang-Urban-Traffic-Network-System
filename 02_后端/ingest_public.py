# -*- coding: utf-8 -*-
"""
ingest_public.py —— 官方公开静态数据登记与入库
来源：江西省交通运输厅「交通出行数据」公开下载页
  https://jt.jiangxi.gov.cn/jxsjtyst/jtcxsj90/index.html
处理原则：
  1. 原始数据只读，记录 SHA-256 / URL / 下载日期，可复核；
  2. 客运站仅导入名称与地址，丢弃联系人与电话；
  3. 公交仅导入运营公司、线路名与起讫站；
  4. 地铁仅依据官方示意图整理换乘与枢纽站名称，不虚构坐标。
"""
import sqlite3
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime

import config as cfg

# 依据江西省交通运输厅发布的南昌轨道交通运营线路示意图整理（换乘站与枢纽站）
METRO_KEY_STATIONS = [
    ("1号线", "地铁大厦", 1, "1/2号线换乘"),
    ("1号线", "八一馆", 1, "1/3号线换乘"),
    ("1号线", "八一广场", 1, "1/2号线换乘"),
    ("1号线", "丁公路北", 1, "1/4号线换乘"),
    ("1号线", "秋水广场", 0, "跨江站"),
    ("1号线", "南昌西站", 1, "2/4号线换乘、火车站"),
    ("2号线", "青山路口", 1, "2/3号线换乘"),
    ("2号线", "永叔路", 0, "2号线"),
    ("2号线", "丁公路南", 1, "2/4号线换乘"),
    ("2号线", "南昌火车站", 0, "火车站"),
    ("2号线", "怀玉山大道", 1, "2/4号线换乘"),
    ("2号线", "西站南广场", 1, "2/4号线换乘"),
    ("3号线", "上沙沟", 1, "3/4号线换乘"),
    ("3号线", "绳金塔", 1, "3/4号线换乘"),
    ("3号线", "青山湖西", 0, "3号线"),
    ("4号线", "起凤路", 0, "4号线"),
    ("4号线", "坛子口", 0, "4号线"),
    ("4号线", "人民公园", 0, "4号线"),
]


def read_xlsx_first_sheet(path):
    """用标准库解析 xlsx 首个工作表，返回二维字符串列表"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.findall(".//m:t", ns))
                      for si in root.findall("m:si", ns)]
        root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        out = []
        for row in root.findall(".//m:sheetData/m:row", ns):
            vals = []
            for c in row.findall("m:c", ns):
                v = c.find("m:v", ns)
                val = v.text if v is not None else ""
                if c.get("t") == "s" and val:
                    val = shared[int(val)]
                vals.append(val)
            out.append(vals)
        return out


def read_xls_first_sheet(path):
    """用 xlrd 解析老版 xls 首个工作表"""
    import xlrd
    sheet = xlrd.open_workbook(str(path)).sheet_by_index(0)
    return [sheet.row_values(i) for i in range(sheet.nrows)]


def ensure_schema(conn):
    """确保表结构存在，使本脚本可独立运行"""
    sql = (cfg.Path(__file__).resolve().parent / "db_schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)


def main():
    cfg.DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(cfg.DB_PATH)
    ensure_schema(conn)
    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    batch_id = cfg.DEFAULT_BATCH_ID

    # 第 1 步：清空本批次公开数据（保证重跑幂等）
    cur.execute("DELETE FROM ods_bus_line WHERE batch_id = ?", (batch_id,))
    cur.execute("DELETE FROM ods_bus_station WHERE batch_id = ?", (batch_id,))
    cur.execute("DELETE FROM ods_metro_station")
    cur.execute("DELETE FROM ods_source_manifest")

    # 第 2 步：登记官方原始文件与校验值
    for src in cfg.PUBLIC_SOURCES:
        p = cfg.RAW_DIR / src["file"]
        if not p.exists():
            print(f"[WARN] 原始文件缺失，跳过：{p}")
            continue
        cur.execute("""INSERT INTO ods_source_manifest
            (source_name, publisher, file_name, source_url, page_url, sha256, file_bytes, fetched_at, note)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (src["name"], src["publisher"], src["file"], src["url"], src["page"],
             cfg.sha256_of(p), p.stat().st_size, now, src["note"]))

    # 第 3 步：解析全省公交信息（筛选南昌运营公司，161 条）
    bus_count = 0
    bus_file = cfg.RAW_DIR / "江西省交通运输厅_全省公交信息.xls"
    if bus_file.exists():
        rows = read_xls_first_sheet(bus_file)
        for r in rows[1:]:
            if len(r) < 4:
                continue
            company, line_name, origin, dest = [str(x).strip() for x in r[:4]]
            if "南昌" in company:
                cur.execute("""INSERT INTO ods_bus_line
                    (batch_id, company, line_name, origin_stop, dest_stop, source_name, fetched_at)
                    VALUES (?,?,?,?,?,?,?)""",
                    (batch_id, company, line_name, origin, dest, "全省公交信息", now))
                bus_count += 1

    # 第 4 步：解析客运站信息（仅取南昌站点名称与地址，丢弃联系人与电话）
    station_count = 0
    station_file = cfg.RAW_DIR / "江西省交通运输厅_全省客运站信息.xlsx"
    if station_file.exists():
        rows = read_xlsx_first_sheet(station_file)
        for r in rows[1:]:
            if len(r) < 2:
                continue
            name, address = str(r[0]).strip(), str(r[1]).strip()
            if "南昌" in address or "南昌" in name:
                cur.execute("""INSERT INTO ods_bus_station
                    (batch_id, station_name, address, source_name, fetched_at)
                    VALUES (?,?,?,?,?)""",
                    (batch_id, name, address, "全省客运站信息", now))
                station_count += 1

    # 第 5 步：导入地铁换乘与枢纽站（依据官方示意图人工整理）
    for line_no, station, is_transfer, note in METRO_KEY_STATIONS:
        cur.execute("""INSERT OR REPLACE INTO ods_metro_station
            (line_no, station_name, is_transfer, source_name, note)
            VALUES (?,?,?,?,?)""",
            (line_no, station, is_transfer, "南昌地铁运营线路示意图（江西省交通运输厅）", note))

    conn.commit()
    conn.close()
    print(f"公开数据入库完成：公交南昌线路 {bus_count} 条，南昌客运站 {station_count} 个，地铁关键站点 {len(METRO_KEY_STATIONS)} 条")


if __name__ == "__main__":
    main()
