#!/usr/bin/env python3
"""
BM25 theo đoạn (chunk) trên toàn bộ thân bài, lưu sẵn xuống SQLite.

Chỉ mục BM25 trong agent_client và vector chỉ đọc ~300 ký tự đầu mỗi unit, nên chi tiết nằm sâu
trong bài gần như không tìm được. Ở đây thân bài được cắt theo heading, mỗi đoạn là một tài liệu
BM25 (kèm câu hỏi/alias/domain của unit); điểm của unit là điểm đoạn tốt nhất.

Dựng mất khoảng nửa phút cho cả kho nên làm lúc sync (reindex_chromadb), không dựng lúc tra cứu.
"""

import math
import os
import re
import sqlite3
from array import array
from collections import Counter, defaultdict

from alias_overlay import load_extra_aliases, merged_aliases

MAX_CHARS, MIN_CHARS = 1500, 300


def tokens(text: str) -> list:
    """Unigram + bigram. Bigram giữ được từ ghép tiếng Việt ("thiết kế", "bàn giao")."""
    words = re.findall(r"\w+", (text or "").lower())
    return words + [a + "_" + b for a, b in zip(words, words[1:])]


def doc_terms(unit: dict, extra_aliases: dict, text: str) -> Counter:
    """Túi từ của một tài liệu BM25: câu hỏi (x3), alias (x2), domain và văn bản kèm theo."""
    toks = tokens(unit.get("canonical_question", "")) * 3
    for alias in merged_aliases(unit, extra_aliases):
        toks += tokens(str(alias)) * 2
    toks += tokens(re.sub(r"[>_\-/]", " ", unit.get("domain", "") or ""))
    toks += tokens(text)
    return Counter(toks)


def idf_table(df: Counter, n: int, n_accented: int) -> dict:
    """
    IDF theo ngôn ngữ: kho chủ yếu tiếng Anh nên từ tiếng Việt rất phổ biến ("phân tích", "cho")
    vẫn hiếm trên toàn kho và được IDF cao, lấn át từ khoá thật (vd "PESTLE"). Token có dấu
    được tính IDF trên tập tài liệu có chứa token có dấu, không phải trên toàn kho.
    """
    idf = {}
    for tok, cnt in df.items():
        total = n if tok.isascii() else max(n_accented, cnt)
        idf[tok] = math.log(1 + (total - cnt + 0.5) / (cnt + 0.5))
    return idf


def chunk(body: str) -> list:
    """Cắt theo heading (bỏ qua '#' trong code fence); gộp mục ngắn, chia mục dài theo đoạn/dòng."""
    sections, cur, fence = [], [], False
    for line in body.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        if not fence and cur and re.match(r"#{1,4} ", line):
            sections.append("\n".join(cur))
            cur = []
        cur.append(line)
    sections.append("\n".join(cur))

    pieces = []
    for s in sections:
        while len(s) > MAX_CHARS:
            cut = -1
            for sep in ("\n\n", "\n", " "):
                cut = s.rfind(sep, MIN_CHARS, MAX_CHARS)
                if cut >= 0:
                    break
            cut = cut if cut >= 0 else MAX_CHARS
            pieces.append(s[:cut])
            s = s[cut:]
        pieces.append(s)

    out = []
    for p in (x.strip() for x in pieces):
        if not p:
            continue
        if out and (len(out[-1]) < MIN_CHARS or len(p) < MIN_CHARS) and len(out[-1]) + len(p) + 1 <= MAX_CHARS:
            out[-1] += "\n" + p
        else:
            out.append(p)
    return out


def _body(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return ""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            text = parts[2]
    return text.strip()


def index_path(data_path: str) -> str:
    return os.path.join(data_path, ".chroma_db", "chunk_bm25.sqlite")


def build(data_path: str, units: list) -> int:
    """Dựng lại toàn bộ chỉ mục (ghi file tạm rồi thay thế). Trả số đoạn."""
    extra = load_extra_aliases(data_path)
    rows, postings, df, n_accented = [], defaultdict(lambda: array("I")), Counter(), 0
    for unit in units:
        if not unit.get("id"):
            continue
        for text in chunk(_body(os.path.join(data_path, f"{unit['id']}.md"))):
            terms = doc_terms(unit, extra, text)
            idx = len(rows)
            rows.append((idx, unit["id"], sum(terms.values())))
            df.update(terms.keys())
            n_accented += any(not t.isascii() for t in terms)
            for tok, freq in terms.items():
                postings[tok].extend((idx, freq))
    idf = idf_table(df, len(rows), n_accented or len(rows))

    path = index_path(data_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    try:
        db.execute("CREATE TABLE chunks (idx INTEGER PRIMARY KEY, unit_id TEXT, length INTEGER)")
        db.execute("CREATE TABLE terms (tok TEXT PRIMARY KEY, idf REAL, postings BLOB) WITHOUT ROWID")
        db.executemany("INSERT INTO chunks VALUES (?,?,?)", rows)
        db.executemany("INSERT INTO terms VALUES (?,?,?)",
                       ((t, idf[t], postings[t].tobytes()) for t in sorted(postings)))
        db.commit()
    finally:
        db.close()
    os.replace(tmp, path)
    return len(rows)


def search(data_path: str, query: str, k1: float, b: float) -> dict:
    """{unit_id: điểm đoạn tốt nhất}. Rỗng nếu chưa có chỉ mục hoặc chỉ mục hỏng."""
    path = index_path(data_path)
    if not os.path.exists(path):
        return {}
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            chunks = {i: (u, n) for i, u, n in db.execute("SELECT idx, unit_id, length FROM chunks")}
            avg = (sum(n for _, n in chunks.values()) / len(chunks)) if chunks else 1.0
            scores = defaultdict(float)
            for tok in set(tokens(query)):
                if len(tok) < 2:
                    continue
                row = db.execute("SELECT idf, postings FROM terms WHERE tok=?", (tok,)).fetchone()
                if row is None:
                    continue
                data = array("I")
                data.frombytes(row[1])
                for i in range(0, len(data), 2):
                    idx, freq = data[i], data[i + 1]
                    norm = freq + k1 * (1 - b + b * chunks[idx][1] / (avg or 1.0))
                    scores[idx] += row[0] * freq * (k1 + 1) / norm
        finally:
            db.close()
    except (sqlite3.Error, KeyError, ValueError) as e:
        print(f"Warning: chunk index unusable ({e}); run index_health.py --fix to rebuild.")
        return {}

    best = {}
    for idx, score in scores.items():
        unit_id = chunks[idx][0]
        if score > best.get(unit_id, 0.0):
            best[unit_id] = score
    return best
