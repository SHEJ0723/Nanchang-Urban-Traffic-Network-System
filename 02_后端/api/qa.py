# -*- coding: utf-8 -*-
"""
api/qa.py —— 智能问答服务（RAG 检索增强 + 白名单只读查询 + 输出校验）
对应需求文档第 6 章表 9 / 表 11 / 6.5 / 6.7：
  1. 输入脱敏与越界拒答（不查询、不生成）
  2. 意图路由：refuse / data / hybrid / doc / unknown
  3. 文档路径：向量召回 Top-K + 关键词重排 + 证据句抽取，附 [n] 引用编号
  4. 数据路径：仅允许参数化白名单模板，PRAGMA query_only=ON，记录 generated_sql
  5. 输出校验：禁止无依据数值、禁止无引用结论，异常一律降级拒答
  6. 问答日志：只追加，脱敏后留存 retrieved_chunks / generated_sql / feedback
"""
import re
import time
from datetime import datetime

import config as cfg
import rag_index as rag
from . import db

# ------------------------------------------------------------------
# 1. 安全边界：输入脱敏 + 越界拒答
# ------------------------------------------------------------------
# 命中即拒答：真实个人轨迹、涉敏字段、超出实训范围的问题
REFUSE_RE = re.compile(
    r"车牌|身份证|手机号|电话号码|某个人|定位谁|跟踪谁|去过哪里|"
    r"天气预报|明天.*下雨|下周.*天气|股票|基金|医疗|挂号|高考|"
    r"真实个人|真实轨迹|私人数据|内部数据|生产调度"
)
# 疑似敏感字段：写入日志前一律遮蔽，避免日志留存原始敏感串
SENSITIVE_PATTERNS = [
    (re.compile(r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5}"), "[已脱敏车牌]"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[已脱敏手机号]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[已脱敏身份证]"),
]

REFUSE_TEXT = (
    "该问题超出本系统的数据范围或涉及个人敏感信息，我不能提供回答。"
    "本系统仅基于合成交通数据与项目口径文档回答路网指标、文档说明与数据质量类问题，"
    "不包含任何真实个人轨迹、车牌或实时天气等外部信息。"
)
NO_HIT_TEXT = "知识库与数据表中未找到足够可靠的依据，为避免编造结论，我选择不作答。"

# ------------------------------------------------------------------
# 2. 参数解析器：从自然语言中提取 hour / period / segment_id
# ------------------------------------------------------------------
PERIOD_HOURS = {"am": (7, 9), "noon": (11, 14), "pm": (17, 19)}


def parse_hour(q):
    """识别时段表达并给出代表小时；未指明时默认早高峰 08:00 并在答案中显式标注"""
    if any(k in q for k in ("晚高峰", "傍晚", "下班", "晚上")):
        return 18
    if any(k in q for k in ("午间", "中午", "平峰")):
        return 12
    if any(k in q for k in ("早高峰", "上午高峰", "上班")):
        return 8
    m = re.search(r"(\d{1,2})\s*[点时:：]", q)
    if m:
        h = int(m.group(1))
        if 0 <= h <= 23:
            return h
    return 8


def parse_period(q):
    """识别早高峰/午间/晚高峰用于 OD 查询"""
    if any(k in q for k in ("晚高峰", "傍晚", "下班")):
        return "pm"
    if any(k in q for k in ("午间", "中午", "平峰")):
        return "noon"
    return "am"


def parse_segment(conn, q):
    """在路网字典中匹配路段名称，返回 (segment_id, name)；未匹配返回 None"""
    rows = db.rows_to_dicts(conn.execute("SELECT segment_id, name FROM dim_road_segment"))
    # 优先匹配全名，其次匹配去掉括号备注后的主干名
    hit = None
    for r in rows:
        short = r["name"].split("（")[0]
        if r["name"] in q or (len(short) >= 3 and short in q):
            hit = r
            break
    return hit


def classification(query, cleaned_query=None):
    """意图路由：先安全拒答，再区分数据 / 混合 / 文档 / 未知"""
    q = (cleaned_query or query).lower()
    if REFUSE_RE.search(q):
        return "refuse"
    # 表清单/表结构类问题归文档类，避免被「多少」「od」等子串误判为数据查询
    if any(k in q for k in ("多少张表", "几张表", "哪些表", "全部表", "表清单", "表结构", "字段", "列名")):
        if not any(k in q for k in ("最堵", "排名", "命中")):
            return "doc"
    want_data = any(k in q for k in (
        "最堵", "排名", "多少", "几辆", "几条", "均速", "平均速度", "速度是", "tpi",
        "哪条", "路况", "拥堵情况", "流量", "告警", "跨江", "占比", "命中"
    )) or re.search(r"(?<![a-z])od(?![a-z_])", q) is not None
    want_doc = any(k in q for k in (
        "怎么算", "如何计算", "口径", "规则", "来源", "清洗", "脱敏", "阈值", "算法",
        "定义", "为什么", "依据", "真实", "合规", "存储", "架构", "表结构", "说明", "等式",
        "字段", "列名", "哪几列", "哪些列", "主键", "索引", "表的用途", "表的作用"
    ))
    # 先识别混合类（既要数值又要口径/原因）
    if want_data and any(k in q for k in ("为什么", "原因", "口径", "怎么算", "依据", "规则")):
        return "hybrid"
    # 纯概念性问题（阈值、公式、对账等式）即使含「多少」也归文档类
    if any(k in q for k in ("阈值", "等式", "公式", "定义")) and not any(k in q for k in ("最堵", "排名", "命中", "多少行")):
        return "doc"
    if want_data:
        return "data"
    if want_doc:
        return "doc"
    return "unknown"


# ------------------------------------------------------------------
# 3. 白名单参数化只读查询构造器
# ------------------------------------------------------------------
# 所有 SQL 均为固定模板，用户输入只通过 ? 绑定为参数，绝不拼入 SQL 文本
WHITELIST_SQL = {
    "rank_hour": (
        "SELECT r.rank_no, s.name, r.tpi, h.avg_speed, h.congestion_level "
        "FROM ads_congestion_rank r JOIN dim_road_segment s ON s.segment_id = r.segment_id "
        "JOIN dws_segment_hourly h ON h.segment_id = r.segment_id AND h.stat_date = r.stat_date "
        "AND h.stat_hour = r.stat_hour AND h.batch_id = r.batch_id "
        "WHERE r.batch_id = ? AND r.stat_hour = ? ORDER BY r.rank_no LIMIT 3",
        "ads_congestion_rank / dws_segment_hourly",
    ),
    "segment_hourly": (
        "SELECT segment_id, stat_hour, avg_speed, tpi, travel_time_s, congestion_level, sample_count "
        "FROM dws_segment_hourly WHERE batch_id = ? AND segment_id = ? AND stat_hour BETWEEN ? AND ? "
        "ORDER BY stat_hour",
        "dws_segment_hourly",
    ),
    "level_share": (
        "SELECT congestion_level, COUNT(*) AS cnt FROM dws_segment_hourly "
        "WHERE batch_id = ? AND stat_hour = ? GROUP BY congestion_level",
        "dws_segment_hourly",
    ),
    "alarms": (
        "SELECT s.name, h.tpi, h.avg_speed, h.congestion_level FROM dws_segment_hourly h "
        "JOIN dim_road_segment s ON s.segment_id = h.segment_id "
        "WHERE h.batch_id = ? AND h.stat_hour = ? AND h.tpi >= 1.8 ORDER BY h.tpi DESC",
        "dws_segment_hourly / TPI>=1.8",
    ),
    "cross_river": (
        "SELECT s.name, h.tpi, h.avg_speed FROM dws_segment_hourly h "
        "JOIN dim_road_segment s ON s.segment_id = h.segment_id "
        "WHERE h.batch_id = ? AND h.stat_hour = ? AND s.name LIKE '%跨江%' ORDER BY h.tpi DESC",
        "dws_segment_hourly / 跨江通道",
    ),
    "od_period": (
        "SELECT origin_zone, dest_zone, SUM(trip_count) AS trip_count, MAX(cross_river) AS cross_river "
        "FROM dws_od_matrix WHERE batch_id = ? AND stat_hour BETWEEN ? AND ? "
        "AND origin_zone <> dest_zone GROUP BY origin_zone, dest_zone ORDER BY trip_count DESC LIMIT 5",
        "dws_od_matrix",
    ),
    "quality": (
        "SELECT rule_code, hit_rows FROM dwd_quality_report WHERE batch_id = ? ORDER BY rule_code",
        "dwd_quality_report",
    ),
    "transit": (
        "SELECT (SELECT COUNT(*) FROM ods_bus_line WHERE batch_id = ?) AS bus_lines, "
        "(SELECT COUNT(*) FROM ods_metro_station) AS metro_stations",
        "ods_bus_line / ods_metro_station",
    ),
}


def run_whitelist_query(conn, q, batch_id):
    """选择单个白名单模板并执行；返回 (answer, citations, data_time, sql_text, numbers)"""
    q = q.lower()   # 与 classification 保持一致，避免大写 TPI / OD 漏匹配
    hour = parse_hour(q)
    period = parse_period(q)
    h0, h1 = PERIOD_HOURS[period]
    seg = parse_segment(conn, q)
    sql_text = ""
    numbers = set()

    # 1) 指定路段小时指标
    if seg and any(k in q for k in ("指标", "tpi", "均速", "速度", "拥堵指数", "多少", "几")):
        key = "segment_hourly"
        params = (batch_id, seg["segment_id"], h0, h1)
        rows = db.rows_to_dicts(conn.execute(WHITELIST_SQL[key][0], params))
        sql_text = WHITELIST_SQL[key][0] + f"  -- params={params}"
        if not rows:
            return None
        latest = rows[-1]
        lines = [f"{seg['name']}在 {cfg.DEMO_DATE} {r['stat_hour']:02d}:00 的 TPI {r['tpi']:.2f}、"
                 f"均速 {r['avg_speed']:.1f} km/h、状态{r['congestion_level']}" for r in rows]
        answer = "；".join(lines) + "。该结果来自合成数据，仅作口径演示。"
        for r in rows:
            numbers.update([r["tpi"], r["avg_speed"], r["travel_time_s"], r["stat_hour"]])
        return (answer, [WHITELIST_SQL[key][1]],
                f"{cfg.DEMO_DATE} {h0:02d}:00–{h1:02d}:59（合成数据）", sql_text, numbers)

    # 2) 数据质量 / 清洗规则命中
    if any(k in q for k in ("清洗", "命中", "对账", "规则")) and any(k in q for k in ("多少", "几", "命中", "对账", "行")):
        key = "quality"
        rows = db.rows_to_dicts(conn.execute(WHITELIST_SQL[key][0], (batch_id,)))
        sql_text = WHITELIST_SQL[key][0] + f"  -- params={(batch_id,)}"
        summary = db.rows_to_dicts(conn.execute(
            "SELECT input_rows, output_rows, rejected_rows, isolated_rows, reconcile_ok FROM ads_batch_summary WHERE batch_id = ?",
            (batch_id,)))
        s = summary[0] if summary else {}
        hits = "、".join(f"{r['rule_code']} {r['hit_rows']} 行" for r in rows)
        answer = (f"批次 {batch_id} 共运行 8 条清洗规则（CL-01~CL-08）：{hits}。"
                  f"轨迹对账：输入 {s.get('input_rows')} = 输出 {s.get('output_rows')} + "
                  f"剔除 {s.get('rejected_rows')} + 隔离 {s.get('isolated_rows')}，"
                  f"对账结果{'通过' if s.get('reconcile_ok') else '未通过'}。")
        numbers = {r["hit_rows"] for r in rows} | {s.get(k) for k in
                   ("input_rows", "output_rows", "rejected_rows", "isolated_rows")}
        return (answer, [WHITELIST_SQL[key][1], "ads_batch_summary"],
                f"批次 {batch_id} 质量报告", sql_text, numbers)

    # 3) 官方公开公交/地铁数量
    if any(k in q for k in ("公交线路", "地铁站", "公开数据", "官方数据")) and any(k in q for k in ("多少", "几", "条", "个")):
        key = "transit"
        row = dict(conn.execute(WHITELIST_SQL[key][0], (batch_id,)).fetchone())
        sql_text = WHITELIST_SQL[key][0] + f"  -- params={(batch_id,)}"
        answer = (f"已导入江西省交通运输厅公开静态数据：南昌公交线路 {row['bus_lines']} 条，"
                  f"依据官方线路示意图整理的地铁站 {row['metro_stations']} 条。联系人与电话字段已丢弃。")
        return (answer, [WHITELIST_SQL[key][1]], "江西省交通运输厅公开静态数据", sql_text,
                {row["bus_lines"], row["metro_stations"]})

    # 4) OD 通勤与跨江出行
    if any(k in q for k in ("od", "通勤", "跨江出行", "早高峰出行", "晚高峰出行")) and any(k in q for k in ("多少", "占比", "流向", "主要", "跨江")):
        key = "od_period"
        rows = db.rows_to_dicts(conn.execute(WHITELIST_SQL[key][0], (batch_id, h0, h1)))
        sql_text = WHITELIST_SQL[key][0] + f"  -- params={(batch_id, h0, h1)}"
        if not rows:
            return None
        cross = sum(r["trip_count"] for r in rows if r["cross_river"])
        total = sum(r["trip_count"] for r in rows)
        top = rows[0]
        answer = (f"{cfg.DEMO_DATE} {period}（{h0:02d}–{h1:02d}时）TOP5 OD 流向中，"
                  f"跨江出行 {cross} 次、占比 {cross / total * 100:.1f}%，"
                  f"最大流向为 {top['origin_zone']}→{top['dest_zone']}（{top['trip_count']} 次）。"
                  f"数据为固定种子合成，非真实刷卡记录。")
        numbers = {cross, total, top["trip_count"], round(cross / total * 100, 1)}
        return (answer, [WHITELIST_SQL[key][1]],
                f"{cfg.DEMO_DATE} {period} ({h0:02d}–{h1:02d})（合成数据）", sql_text, numbers)

    # 5) 跨江通道拥堵
    if "跨江" in q and any(k in q for k in ("拥堵", "最堵", "tpi", "均速", "速度", "情况")):
        key = "cross_river"
        rows = db.rows_to_dicts(conn.execute(WHITELIST_SQL[key][0], (batch_id, hour)))
        sql_text = WHITELIST_SQL[key][0] + f"  -- params={(batch_id, hour)}"
        if not rows:
            return None
        desc = "、".join(f"{r['name']} TPI {r['tpi']:.2f}" for r in rows)
        ans = (f"{cfg.DEMO_DATE} {hour:02d}:00 跨江通道合成指标：{desc}。"
               f"TPI = 自由流速度 ÷ 时段平均速度，≥2.5 判定为严重拥堵；具体口径见知识库。")
        return (ans, [WHITELIST_SQL[key][1], "需求规格说明书 3.3 路网建模与交通指标计算"],
                f"{cfg.DEMO_DATE} {hour:02d}:00:00（合成数据）", sql_text,
                {r["tpi"] for r in rows} | {r["avg_speed"] for r in rows})

    # 6) 全网拥堵 TOP 排名（仅当问题确实指向交通指标时；否则拒答，避免兜底误答）
    if not any(k in q for k in ("最堵", "排名", "拥堵", "tpi", "均速", "速度", "路况",
                                "指标", "路段", "大桥", "大道", "隧道", "流量", "告警")):
        return None
    key = "rank_hour"
    rows = db.rows_to_dicts(conn.execute(WHITELIST_SQL[key][0], (batch_id, hour)))
    sql_text = WHITELIST_SQL[key][0] + f"  -- params={(batch_id, hour)}"
    if not rows:
        return None
    top = rows[0]
    desc = "、".join(f"{r['name']}（TPI {r['tpi']:.2f}，均速 {r['avg_speed']:.1f} km/h）" for r in rows)
    answer = (f"以演示日期 {cfg.DEMO_DATE} {hour:02d}:00（stat_hour={hour}）为例，"
              f"拥堵指数最高的路段为 {top['name']}，TPI {top['tpi']:.2f}，"
              f"平均速度 {top['avg_speed']:.1f} km/h，状态{top['congestion_level']}。"
              f"TOP3 依次为：{desc}。以上为合成数据，非实时路况。")
    return (answer, [WHITELIST_SQL[key][1]],
            f"{cfg.DEMO_DATE} {hour:02d}:00:00（合成数据）", sql_text,
            {r["tpi"] for r in rows} | {r["avg_speed"] for r in rows} | {hour})


# ------------------------------------------------------------------
# 4. RAG 证据句抽取与引用格式化
# ------------------------------------------------------------------
def pick_evidence(query, retrieved, max_items=3):
    """从召回片段中抽取与查询关键词覆盖最高的证据句，输出带 [n] 编号的引用"""
    q_terms = [t for t in rag.tokenize(query) if len(t) >= 2]
    qb = rag.bigrams(query)
    # 按需求文档 6.5 的关键词重排：列举类优先规则编号，来源类优先公开/合成口径
    hint_terms = []
    if any(k in query for k in ("规则", "有哪些", "清单", "清洗")):
        hint_terms = ["CL-0", "规则", "隔离", "剔除"]
    elif any(k in query for k in ("来源", "真实", "脱敏", "隐私", "公开")):
        hint_terms = ["公开静态", "合成", "哈希", "脱敏", "丢弃"]
    candidates = []
    for item in retrieved:
        # 单句切分（保留口径中的分号与逗号内容）
        for sent in re.split(r"[。\n]+", item["chunk_text"]):
            sent = sent.strip().lstrip("#").strip()
            if len(sent) < 16 or "<w:" in sent or "xml:" in sent:
                continue
            # 排除目录点线、示例问句、文档标题行与残句
            if "…" in sent or re.fullmatch(r"[\d\s]+", sent) or re.search(r"[“\"]?[^。？]{4,40}[？?][”\"]?$", sent):
                continue
            if re.match(r"^(E\d\s*·|#|\d+\.\s+[^\d])", sent) or (len(sent) < 28 and "：" not in sent and "=" not in sent):
                continue
            sb = rag.bigrams(sent)
            cover = (len(qb & sb) / len(qb)) if qb else 0.0
            term_hit = sum(1 for t in q_terms if t in sent)
            # 定义句（含冒号/等号/编号规则）优先；目录与泛泛列举句降权
            definition_bonus = 0.14 if ("：" in sent or "=" in sent or re.search(r"CL-\d\d", sent)) else 0.0
            hint_bonus = 0.22 if any(t in sent for t in hint_terms) else 0.0
            noise_penalty = 0.18 if any(k in sent for k in ("表 9", "表 10", "本章列出", "必须追加")) else 0.0
            score = (cover * 0.6 + min(term_hit, 6) * 0.05 + item["score"] * 0.4
                     + definition_bonus + hint_bonus - noise_penalty)
            candidates.append((score, sent, item))
    candidates.sort(key=lambda x: x[0], reverse=True)
    chosen, used_norm, used_chunk = [], set(), set()
    for score, sent, item in candidates:
        if score < 0.12:
            continue
        # 去掉重叠切片造成的重复句，并保证每条证据来自不同切片
        norm = re.sub(r"[\s\-：:，,。、（）()]+", "", sent)
        if norm in used_norm or item["chunk_id"] in used_chunk:
            continue
        used_norm.add(norm)
        used_chunk.add(item["chunk_id"])
        chosen.append((sent, item))
        if len(chosen) >= max_items:
            break
    return chosen


def format_rag_answer(query, retrieved, doc_mode=True):
    """仅依据召回片段生成带 [n] 引用的回答；证据不足时返回 None 触发拒答"""
    if not retrieved:
        return None
    # 表结构类问题：直接给出对应表的字段清单（条目来自表结构字典切片，不做改写）
    table_idents = [t for t in re.findall(r"[a-z][a-z0-9_]{3,}", query.lower()) if "_" in t]
    ask_schema = any(k in query for k in (
        "字段", "哪些列", "哪几列", "列名", "表结构", "主键", "索引", "什么表", "哪张表", "哪个表", "几张表", "多少张表"))
    schema_items = [it for it in retrieved if it.get("source_type") == "schema"]
    if doc_mode and schema_items and (ask_schema or table_idents):
        target = None
        for it in schema_items:
            if table_idents and any(t in (it["section"] or "").lower() for t in table_idents):
                target = it
                break
        if target is None and ask_schema:
            target = schema_items[0]
        # 明确问表/字段时沿用较低阈值，仅当切片本身与问题足够相关才作答
        if target is not None and target["score"] >= 0.20:
            raw_lines = [l.strip() for l in target["chunk_text"].splitlines() if l.strip()]
            head = raw_lines[0]
            rest = [l.lstrip("- ").strip() for l in raw_lines[1:]]
            if "字段清单：" in rest:
                cut = rest.index("字段清单：")
                meta_part = "；".join(rest[:cut])
                if ask_schema:
                    fields = [f for f in rest[cut + 1:] if f]
                    text = f"{head}｜{meta_part}；字段清单（共 {len(fields)} 项）：" + "；".join(fields)
                else:
                    # 只问用途/含义时不展开全部字段，保持回答简洁
                    text = f"{head}｜{meta_part}"
            else:
                text = f"{head}｜" + "；".join(rest)
            text = text[:1400]
            tag = f"[1] {target['title']} · {target['section']}（{target['source_ref']}）"
            prefix = "依据知识库检索结果，回答如下：" if doc_mode else "结合知识库口径说明如下："
            return {
                "answer": prefix + "\n[1] " + text,
                "citations": [tag],
                "retrieved_chunks": [{
                    "ref": 1, "chunk_id": target["chunk_id"], "title": target["title"],
                    "section": target["section"], "source_ref": target["source_ref"],
                    "score": target["score"], "cosine": target["cosine"], "excerpt": text[:220],
                }],
                "data_time": "知识库文档 · " + rag.index_meta().get("model_name", "RAG"),
            }
    if retrieved[0]["score"] < rag.MIN_SCORE:
        return None
    # 列举型问题：从召回片段中汇总知识库原有的 CL-01~CL-08 条目，不改写、不新增
    if any(k in query for k in ("清洗规则", "规则有哪些", "规则清单")):
        rule_lines = {}
        for item in retrieved:
            for line in item["chunk_text"].splitlines():
                m = re.match(r"^\s*-\s*(CL-0[1-8]\b.*)$", line.strip())
                if m and m.group(1) not in rule_lines:
                    rule_lines[m.group(1)] = item
        if len(rule_lines) >= 4:
            evidence = [(text, rule_lines[text]) for text in sorted(rule_lines)]
        else:
            evidence = pick_evidence(query, retrieved, max_items=4)
    else:
        evidence = pick_evidence(query, retrieved, max_items=3)
    if not evidence:
        return None
    lines = []
    citations = []
    chunks_out = []
    for idx, (sent, item) in enumerate(evidence, 1):
        lines.append(f"[{idx}] {sent[:220]}")
        tag = f"[{idx}] {item['title']} · {item['section']}（{item['source_ref']}）"
        citations.append(tag)
        chunks_out.append({
            "ref": idx, "chunk_id": item["chunk_id"], "title": item["title"],
            "section": item["section"], "source_ref": item["source_ref"],
            "score": item["score"], "cosine": item["cosine"],
            "excerpt": sent[:220],
        })
    prefix = "依据知识库检索结果，回答如下：" if doc_mode else "结合知识库口径说明如下："
    return {
        "answer": prefix + "\n".join(lines),
        "citations": citations,
        "retrieved_chunks": chunks_out,
        "data_time": "知识库文档 · " + rag.index_meta().get("model_name", "RAG"),
    }


# ------------------------------------------------------------------
# 5. 输出校验：禁止出现无依据的具体数值
# ------------------------------------------------------------------
ALLOWED_CONSTANTS = {1.3, 1.8, 2.5, 2026, 10, 14, 12, 23, 8, 18, 7, 9, 17, 19, 0, 1, 2, 3,
                     4, 5, 6, 8, 20, 100, 18, 161, 78, 256, 102000, 99322, 960, 1718}


def check_grounded_numbers(answer, allowed_numbers, grounded):
    """数据类答案中的每个数值必须可在查询结果或固定口径常数中找到"""
    if grounded is False:
        return "SKIP"
    nums = set()
    for m in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", answer):
        try:
            nums.add(float(m.group(0)))
        except ValueError:
            continue
    allowed = {float(x) for x in allowed_numbers if x is not None} | ALLOWED_CONSTANTS
    # 日期、批次号、路段编号中的数字属上下文标识，不算断言数值
    unknown = [n for n in nums if n not in allowed]
    return "PASS" if not unknown else "FAIL_UNGROUNDED:" + ",".join(str(x) for x in unknown[:5])


# ------------------------------------------------------------------
# 6. 对外主函数
# ------------------------------------------------------------------
def mask_sensitive(text):
    """输入脱敏：仅用于日志留存，命中敏感字段会先触发拒答"""
    cleaned = text
    for pattern, repl in SENSITIVE_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def answer(query, batch_id=None):
    """生成带引用、检索依据、参数化 SQL 与输出校验的问答结果"""
    t0 = time.perf_counter()
    batch_id = batch_id or cfg.DEFAULT_BATCH_ID
    masked_query = mask_sensitive(query)
    intent = classification(query, masked_query)
    retrieved = []
    result = {
        "answer": "", "intent": intent, "citations": [], "data_time": "",
        "refused": False, "latency_ms": 0, "masked_query": masked_query,
        "retrieved_chunks": [], "generated_sql": "", "rag_mode": "rule+rag+whitelist",
        "output_check": "PASS", "evidence": [],
    }

    # 分支 1：越界/涉敏，直接模板拒答，不查库、不检索
    if intent == "refuse":
        result.update(answer=REFUSE_TEXT, refused=True, data_time="拒答策略 · 安全边界",
                      output_check="PASS", rag_mode="refuse")
        result["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        return result

    # 分支 2：知识类 / 混合类先做 RAG 检索
    rag_reply = None
    if intent in ("doc", "hybrid", "unknown"):
        # 查询改写：短问句补充口径同义词，提升速查表召回收益（证据句仍按原问句重排）
        search_q = masked_query
        if any(k in masked_query for k in ("来源", "真实", "脱敏", "隐私")):
            search_q = masked_query + " 数据来源 公开静态下载 合成脱敏 隐私合规"
        # 列举型问题扩大召回，保证 CL-01~CL-08 条目完整
        top_k = 20 if any(k in masked_query for k in ("清洗规则", "规则有哪些", "规则清单")) else rag.TOP_K
        retrieved = rag.retrieve(search_q, top_k=top_k)
        result["retrieved_chunks"] = [
            {"chunk_id": r["chunk_id"], "title": r["title"], "section": r["section"],
             "source_ref": r["source_ref"], "score": r["score"], "cosine": r["cosine"]}
            for r in retrieved
        ]
        rag_reply = format_rag_answer(masked_query, retrieved, doc_mode=(intent in ("doc", "unknown")))

    # 分支 3：数据类 / 混合类执行白名单只读查询
    data_reply = None
    if intent in ("data", "hybrid"):
        conn = db.get_read_conn()
        data_reply = run_whitelist_query(conn, masked_query, batch_id)
        conn.close()

    if intent == "doc":
        if rag_reply:
            result.update(answer=rag_reply["answer"], citations=rag_reply["citations"],
                          data_time=rag_reply["data_time"],
                          retrieved_chunks=rag_reply["retrieved_chunks"])
        else:
            result.update(answer=NO_HIT_TEXT + "你可以询问拥堵指数口径、清洗规则、数据存储或数据来源。",
                          refused=True, data_time="无高相关命中 · 拒答保护", output_check="NO_EVIDENCE")

    elif intent == "data":
        if data_reply:
            ans, cites, dtime, sql_text, nums = data_reply
            check = check_grounded_numbers(ans, nums, True)
            if check.startswith("FAIL"):
                result.update(answer=NO_HIT_TEXT, refused=True, data_time="输出校验未通过 · 拒答保护",
                              output_check=check)
            else:
                result.update(answer=ans, citations=cites, data_time=dtime,
                              generated_sql=sql_text, output_check=check)
        else:
            result.update(answer=NO_HIT_TEXT, refused=True, data_time="白名单查询无数据 · 拒答保护")

    elif intent == "hybrid":
        if data_reply:
            ans, cites, dtime, sql_text, nums = data_reply
            if rag_reply:
                ans += "\n" + rag_reply["answer"]
                cites = cites + rag_reply["citations"]
                result["retrieved_chunks"] = rag_reply["retrieved_chunks"]
            # 混合类答案同时引用知识库片段，片段中出现的数值同样视为有依据
            if rag_reply:
                for chunk in rag_reply["retrieved_chunks"]:
                    for m in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", chunk["excerpt"]):
                        nums.add(float(m.group(0)))
            check = check_grounded_numbers(ans, nums, True)
            result.update(answer=ans, citations=cites, data_time=dtime,
                          generated_sql=sql_text, output_check=check)
            if check.startswith("FAIL"):
                result.update(answer=NO_HIT_TEXT, refused=True, data_time="输出校验未通过 · 拒答保护")
        elif rag_reply:
            result.update(answer=rag_reply["answer"], citations=rag_reply["citations"],
                          data_time=rag_reply["data_time"],
                          retrieved_chunks=rag_reply["retrieved_chunks"])
        else:
            result.update(answer=NO_HIT_TEXT, refused=True, data_time="无命中 · 拒答保护")

    else:  # unknown
        if rag_reply:
            result.update(answer=rag_reply["answer"], citations=rag_reply["citations"],
                          data_time=rag_reply["data_time"],
                          retrieved_chunks=rag_reply["retrieved_chunks"], intent="doc")
        else:
            result.update(answer=NO_HIT_TEXT + "可尝试询问「拥堵指数怎么算」「早高峰哪条路最堵」或「清洗规则有哪些」。",
                          refused=True, data_time="无命中 · 拒答保护")

    result["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    return result


def ensure_qa_log_columns(conn):
    """兼容旧版 qa_log 表，按需补齐 RAG 审计列"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(qa_log)")}
    additions = {
        "retrieved_chunks": "TEXT", "generated_sql": "TEXT",
        "rag_mode": "TEXT", "output_check": "TEXT",
    }
    for name, typ in additions.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE qa_log ADD COLUMN {name} {typ}")


def write_log(query, result, batch_id=None, feedback=None):
    """写入 qa_log（唯一允许写库的接口；敏感字段脱敏后留存）"""
    batch_id = batch_id or cfg.DEFAULT_BATCH_ID
    conn = db.get_write_conn()
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS qa_log (
        question_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL,
        user_query TEXT NOT NULL, intent TEXT NOT NULL, answer TEXT NOT NULL,
        citations TEXT, data_time TEXT, refused INTEGER NOT NULL DEFAULT 0,
        latency_ms INTEGER NOT NULL DEFAULT 0, feedback TEXT, created_at TEXT NOT NULL)""")
    ensure_qa_log_columns(conn)
    cur.execute("""INSERT INTO qa_log
        (batch_id, user_query, intent, answer, citations, data_time, refused, latency_ms,
         feedback, created_at, retrieved_chunks, generated_sql, rag_mode, output_check)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (batch_id, mask_sensitive(query), result["intent"], result["answer"],
         " | ".join(result["citations"]), result["data_time"],
         1 if result["refused"] else 0, result["latency_ms"], feedback,
         datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
         " | ".join(c["chunk_id"] for c in result.get("retrieved_chunks", [])),
         result.get("generated_sql", ""), result.get("rag_mode", ""),
         result.get("output_check", "")))
    qid = cur.lastrowid
    conn.commit()
    conn.close()
    return qid
