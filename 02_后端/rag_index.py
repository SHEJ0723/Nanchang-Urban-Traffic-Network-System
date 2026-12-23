# -*- coding: utf-8 -*-
"""
rag_index.py —— 离线知识库切片与轻量向量索引构建（零第三方依赖）
对应需求文档第 6 章表 11：qa_knowledge_doc / qa_embedding / qa_index_meta。

设计取舍（方案 A · 本地轻量模型 + 规则/RAG）：
- 不引入 numpy / torch / 外部向量库，采用 256 维字符 n-gram 哈希 + TF-IDF 向量，
  全部可离线复现，模型名与切片参数写入 qa_index_meta，便于答辩复核。
- 切片按标题与语义段落累积，保留 doc_id、章节标题与来源位置，确保引用可溯源。
- 模型变更时全量重建索引；doc_id 由文件相对路径哈希生成，重复导入幂等。
"""
import hashlib
import html
import json
import math
import re
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config as cfg

MODEL_NAME = "hash-tfidf-zh256-v1"
DIM = 256
CHUNK_SIZE = 260          # 单片目标字数
OVERLAP = 40              # 相邻切片重叠字数
MIN_SCORE = 0.30          # 低于该分数视为知识库无命中，触发拒答保护（经 25+5 题实测标定）
TOP_K = 6

# 知识库来源：全部取自项目内已核实的真实文档，不编造口径
DOC_SOURCES = [
    ("QAQUICK", "智能问答口径速查", "md", cfg.PROJECT_ROOT / "00_项目文档/智能问答口径速查.md", "glossary"),
    ("REQ", "需求规格说明书", "docx", cfg.PROJECT_ROOT / "00_项目文档/南昌城市交通网系统需求文档.docx", "requirement"),
    ("DBDESIGN", "数据库设计与数据来源说明", "md", cfg.EVIDENCE_DIR / "E2_设计文档/数据库设计与数据来源说明.md", "design"),
    ("TABLEDICT", "数据库表结构字典（21 张表）", "md", cfg.PROJECT_ROOT / "00_项目文档/数据库表结构字典.md", "schema"),
    ("FEDESIGN", "前端设计说明", "md", cfg.PROJECT_ROOT / "00_项目文档/前端设计说明.md", "design"),
    ("BACKEND", "后端数据层说明", "md", cfg.PROJECT_ROOT / "02_后端/README.md", "manual"),
    ("API", "REST API 接口说明", "md", cfg.PROJECT_ROOT / "02_后端/api/README.md", "manual"),
    ("DATAREADME", "数据目录说明", "md", cfg.PROJECT_ROOT / "03_数据/README.md", "manual"),
    ("PROJREADME", "项目总览 README", "md", cfg.PROJECT_ROOT / "README.md", "manual"),
]

STOP_CHARS = set("，。；：、（）()【】[]《》\"'“”‘’·!！?？/\\|-—_ \t\r\n>~`#*+=|")


def doc_id_of(source_key, rel_path):
    return source_key + "-" + hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:8]


def extract_docx_text(path):
    """仅用标准库解析 .docx 正文段落，保留章节结构"""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    paragraphs = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
    out = []
    for p in paragraphs:
        # 仅匹配 <w:t> 或 <w:t xml:space="preserve">，避免误吞 <w:tabs> 等标签
        texts = re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", p, re.S)
        line = html.unescape("".join(texts)).strip()
        if not line or line in ("目录", "目 录"):
            continue
        # 过滤目录点线、纯页码与残留 XML 片段
        if "…" in line or re.fullmatch(r"[\d\s]+", line) or "<w:" in line or "xml:" in line:
            continue
        out.append(line)
    return "\n".join(out)


def extract_md_text(path):
    """读取 Markdown 并清理表格对齐线与链接语法，保留可读口径"""
    text = path.read_text(encoding="utf-8")
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if re.fullmatch(r"\|[\s:\-|]+\|", line):
            continue
        line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        lines.append(line)
    return "\n".join(lines)


def detect_section(line, fallback):
    """识别章节标题，作为切片溯源信息"""
    s = line.strip().lstrip("#").strip()
    if re.match(r"^[一二三四五六七八九十]+、", s) or re.match(r"^（[一二三四五六七八九十]+）", s) \
            or re.match(r"^\d+(\.\d+){0,2}\s", s) or (len(s) <= 30 and s.startswith("##")):
        return s.rstrip("：:")[:60]
    return fallback


def split_schema_chunks(text):
    """表结构字典专用：按 ### 小节切分，保证一张表的字段清单落在同一个切片里"""
    chunks = []
    parts = re.split(r"(?m)^###\s+", text)
    # 首个切片保留文档头部（表数量、分层与导出时间），便于回答总览类问题
    preamble = parts[0].strip()
    if preamble:
        chunks.append(("数据库表结构总览", preamble))
    for part in parts[1:]:
        lines = part.strip().splitlines()
        if not lines:
            continue
        section = lines[0].strip()[:60]
        body = part.strip()
        chunks.append((section, body))
    return chunks


def split_chunks(text, chunk_size=CHUNK_SIZE, overlap=OVERLAP):
    """按语义段落累积切片，相邻片保留 overlap 字符重叠"""
    chunks = []
    section = "正文"
    buf = ""
    buf_section = section
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        new_section = detect_section(line, section)
        if new_section != section:
            section = new_section
        # 标题行单独作为下一切片的起点，避免与前文混杂
        if len(line) <= 40 and (line.startswith("#") or re.match(r"^[一二三四五六七八九十]+、", line)
                               or re.match(r"^（[一二三四五六七八九十]+）", line)):
            if buf.strip():
                chunks.append((buf_section, buf.strip()))
                buf = buf[-overlap:] if overlap else ""
            buf += line + "\n"
            buf_section = section
            continue
        if len(buf) + len(line) + 1 > chunk_size and buf.strip():
            chunks.append((buf_section, buf.strip()))
            buf = buf[-overlap:] + line + "\n"
            buf_section = section
        else:
            buf += line + "\n"
    if buf.strip():
        chunks.append((buf_section, buf.strip()))
    return chunks


def tokenize(text):
    """中文单字 + 二元词 + 英文数字词，适配无分词依赖的离线环境"""
    s = text.lower()
    tokens = []
    for ch in s:
        if ch not in STOP_CHARS and not ch.isascii():
            tokens.append(ch)
    # 中文连续串的 bigram
    for m in re.finditer(r"[\u4e00-\u9fff]{2,}", s):
        seg = m.group(0)
        for i in range(len(seg) - 1):
            tokens.append(seg[i:i + 2])
    for m in re.finditer(r"[a-z0-9_]{2,}", s):
        tokens.append(m.group(0))
    return tokens


def compute_idf(chunk_texts):
    """基于当前语料计算 IDF，查询与索引共用同一词表权重"""
    n = max(1, len(chunk_texts))
    df = {}
    for t in chunk_texts:
        for tok in set(tokenize(t)):
            df[tok] = df.get(tok, 0) + 1
    return {tok: math.log((1 + n) / (1 + c)) + 1.0 for tok, c in df.items()}


def vectorize(text, idf):
    """256 维带符号哈希 TF-IDF 向量并 L2 归一化"""
    counts = {}
    for tok in tokenize(text):
        counts[tok] = counts.get(tok, 0) + 1
    vec = [0.0] * DIM
    for tok, tf in counts.items():
        weight = (1 + math.log(tf)) * idf.get(tok, 1.0)
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "big")
        idx = h % DIM
        sign = 1.0 if (h >> 32) & 1 else -1.0
        vec[idx] += sign * weight
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [x / norm for x in vec]
    return vec


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def bigrams(text):
    return set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text.lower()))


def rebuild_index():
    """全量重建知识库切片与向量索引（幂等）"""
    conn = sqlite3.connect(cfg.DB_PATH)
    cur = conn.cursor()
    cur.execute("DELETE FROM qa_embedding")
    cur.execute("DELETE FROM qa_knowledge_doc")
    cur.execute("DELETE FROM qa_index_meta")

    all_chunks = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    doc_stats = []
    for source_key, title, kind, path, source_type in DOC_SOURCES:
        if not path.exists():
            print(f"[WARN] 知识库来源缺失，跳过：{path}")
            continue
        rel = path.relative_to(cfg.PROJECT_ROOT).as_posix()
        did = doc_id_of(source_key, rel)
        raw = extract_docx_text(path) if kind == "docx" else extract_md_text(path)
        # 口径速查表按条目切分，避免不同主题的口径混入同一片
        if source_type == "glossary":
            pieces = split_chunks(raw, chunk_size=170, overlap=0)
        elif source_type == "schema":
            # 表结构字典：一张表一个切片，避免字段清单被截断或混入相邻表
            pieces = split_schema_chunks(raw)
        else:
            pieces = split_chunks(raw)
        for idx, (section, text) in enumerate(pieces):
            cid = hashlib.sha1(f"{did}|{idx}|{text}".encode("utf-8")).hexdigest()[:16]
            all_chunks.append({
                "chunk_id": cid, "doc_id": did, "title": title, "source_type": source_type,
                "source_ref": rel, "section": section, "chunk_index": idx,
                "chunk_text": text, "updated_at": now,
            })
        doc_stats.append((title, len(pieces), rel))

    idf = compute_idf([c["chunk_text"] for c in all_chunks])
    for c in all_chunks:
        vec = vectorize(c["chunk_text"], idf)
        cur.execute("""INSERT INTO qa_knowledge_doc
            (chunk_id, doc_id, title, source_type, source_ref, section, chunk_index, chunk_text, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (c["chunk_id"], c["doc_id"], c["title"], c["source_type"], c["source_ref"],
             c["section"], c["chunk_index"], c["chunk_text"], c["updated_at"]))
        cur.execute("""INSERT INTO qa_embedding (chunk_id, doc_id, embedding, model_name, dim, built_at)
            VALUES (?,?,?,?,?,?)""",
            (c["chunk_id"], c["doc_id"], json.dumps([round(x, 6) for x in vec]), MODEL_NAME, DIM, now))

    meta = {
        "model_name": MODEL_NAME,
        "dim": str(DIM),
        "chunk_size": str(CHUNK_SIZE),
        "overlap": str(OVERLAP),
        "min_score": str(MIN_SCORE),
        "doc_count": str(len(doc_stats)),
        "chunk_count": str(len(all_chunks)),
        "built_at": now,
        "idf_corpus": "qa_knowledge_doc 全量切片动态计算",
    }
    for k, v in meta.items():
        cur.execute("INSERT INTO qa_index_meta (meta_key, meta_value) VALUES (?,?)", (k, v))
    conn.commit()
    conn.close()
    print(f"[OK] 知识库重建完成：{len(doc_stats)} 份文档 / {len(all_chunks)} 个切片 / {DIM} 维 / {now}")
    for title, cnt, rel in doc_stats:
        print(f"  - {title}: {cnt} 片 ({rel})")
    return meta


def retrieve(query, top_k=TOP_K):
    """向量召回 + 关键词与元数据重排，返回带得分的切片列表"""
    conn = sqlite3.connect(f"file:{cfg.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    docs = [dict(r) for r in conn.execute("SELECT * FROM qa_knowledge_doc")]
    embs = {r["chunk_id"]: json.loads(r["embedding"])
            for r in conn.execute("SELECT chunk_id, embedding FROM qa_embedding")}
    conn.close()
    if not docs:
        return []
    idf = compute_idf([d["chunk_text"] for d in docs])
    qv = vectorize(query, idf)
    qb = bigrams(query)
    q_terms = [t for t in tokenize(query) if len(t) >= 2]
    # 查询中出现的表名/字段名等英文标识符（含下划线），用于表结构切片的精确重排
    ident_terms = [t for t in re.findall(r"[a-z][a-z0-9_]{3,}", query.lower()) if "_" in t]

    scored = []
    for d in docs:
        vec = embs.get(d["chunk_id"])
        if not vec:
            continue
        cos = cosine(qv, vec)
        cb = bigrams(d["chunk_text"])
        cover = (len(qb & cb) / len(qb)) if qb else 0.0
        title_hit = 0.06 if any(t in (d["title"] + d["section"]) for t in q_terms) else 0.0
        # 口径速查表为人工核验的高频条目，重排时适度加权
        type_bonus = 0.08 if d["source_type"] == "glossary" else 0.0
        # 表结构字典：问题直接点名某张表时，精确命中该表小节的切片优先
        schema_bonus = 0.0
        if d["source_type"] == "schema" and ident_terms:
            sec_low = (d["section"] or "").lower()
            if any(t in sec_low for t in ident_terms):
                schema_bonus = 0.20
        score = 0.64 * cos + 0.30 * cover + title_hit + type_bonus + schema_bonus
        scored.append((score, cos, cover, d))
    scored.sort(key=lambda x: x[0], reverse=True)
    result = []
    for score, cos, cover, d in scored[:top_k]:
        item = dict(d)
        item["score"] = round(score, 4)
        item["cosine"] = round(cos, 4)
        item["keyword_coverage"] = round(cover, 4)
        result.append(item)
    return result


def index_meta():
    conn = sqlite3.connect(f"file:{cfg.DB_PATH}?mode=ro", uri=True)
    rows = dict(conn.execute("SELECT meta_key, meta_value FROM qa_index_meta").fetchall())
    conn.close()
    return rows


if __name__ == "__main__":
    cfg.DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(cfg.DB_PATH)
    conn.executescript((BACKEND_DIR / "db_schema.sql").read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    rebuild_index()
