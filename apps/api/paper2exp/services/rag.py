from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from ..models import CodeSymbol, PaperChunk, Repo, new_id


TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")
EMBED_DIM = 256


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in TOKEN_RE.findall(text or ""):
        lower = raw.lower()
        tokens.append(lower)
        if "_" in lower:
            tokens.extend(part for part in lower.split("_") if part)
        elif raw != lower and not raw.islower() and len(raw) > 4 and raw.isascii():
            # CamelCase: DegHead -> deg, head
            parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", raw)
            if len(parts) > 1:
                tokens.extend(part.lower() for part in parts)
        # Tiny, deterministic morphological normalization for English words; good enough for
        # matching "anchors" with "anchor" and "training" with "train" in retrieval.
        if lower.isascii() and lower.isalpha() and len(lower) > 4:
            if lower.endswith("ing") and len(lower) > 5:
                tokens.append(lower[:-3])
            if lower.endswith("es") and len(lower) > 4:
                tokens.append(lower[:-2])
            elif lower.endswith("s") and not lower.endswith(("ss", "us", "is")) and len(lower) > 3:
                tokens.append(lower[:-1])
    # Character trigrams help with symbol names such as DegHead / degradation_head.
    for token in list(tokens):
        if len(token) > 7 and token.isascii():
            tokens.extend(token[i : i + 3] for i in range(0, len(token) - 2, 2))
    return tokens


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(len(text) / 3.2))


def embed_text(text: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic local hashing embedder.

    It keeps the platform self-contained. When an embedding model is configured, replace this
    function with a provider call while keeping the persisted JSON-vector contract.
    """

    vector = [0.0] * dim
    tokens = tokenize(text)
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[idx] += sign * (1.0 + digest[5] / 255.0)
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [round(v / norm, 6) for v in vector]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return float(sum(x * y for x, y in zip(a, b)))


def bm25_scores(documents: list[str], query: str, *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    docs = [tokenize(d) for d in documents]
    q_tokens = tokenize(query)
    if not docs or not q_tokens:
        return [0.0 for _ in docs]
    n = len(docs)
    avgdl = sum(len(d) for d in docs) / max(n, 1) or 1.0
    df: Counter[str] = Counter()
    for doc in docs:
        for term in set(doc):
            df[term] += 1
    scores: list[float] = []
    for doc in docs:
        tf = Counter(doc)
        length = len(doc)
        score = 0.0
        for term in q_tokens:
            freq = tf.get(term, 0)
            if not freq:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * length / avgdl))
        scores.append(score)
    return scores


def hybrid_search(
    db: Session,
    paper_id: str,
    query: str,
    *,
    limit: int = 5,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    """BM25 + dense retrieval, RRF fusion and a small interpretable reranker."""

    rows = db.query(PaperChunk).filter(PaperChunk.paper_id == paper_id).all()
    if kind:
        rows = [r for r in rows if r.kind == kind]
    if not rows:
        return []
    docs = [r.text or r.latex for r in rows]
    lexical = bm25_scores(docs, query)
    qvec = embed_text(query)
    dense = [cosine(qvec, r.embedding or []) for r in rows]
    lex_order = sorted(range(len(rows)), key=lambda i: lexical[i], reverse=True)[:50]
    dense_order = sorted(range(len(rows)), key=lambda i: dense[i], reverse=True)[:50]
    rrf: dict[int, float] = {}
    for rank, i in enumerate(lex_order, start=1):
        rrf[i] = rrf.get(i, 0.0) + 1.0 / (60 + rank)
    for rank, i in enumerate(dense_order, start=1):
        rrf[i] = rrf.get(i, 0.0) + 1.0 / (60 + rank)
    q_terms = set(tokenize(query))
    reranked: list[tuple[float, int]] = []
    for i, base in rrf.items():
        terms = set(tokenize(docs[i]))
        overlap = len(q_terms & terms) / max(len(q_terms), 1)
        bonus = 0.0
        if rows[i].kind in {"formula", "table"} and any(
            w in q_terms for w in ("equation", "formula", "table", "公式", "表格", "hyperparameter")
        ):
            bonus += 0.02
        if dense[i] > 0:
            bonus += dense[i] * 0.01
        reranked.append((base + overlap * 0.015 + bonus, i))
    reranked.sort(key=lambda item: item[0], reverse=True)
    results: list[dict[str, Any]] = []
    for score, i in reranked[:limit]:
        row = rows[i]
        results.append(
            {
                "chunk_id": row.id,
                "kind": row.kind,
                "section": row.section,
                "page": row.page,
                "bbox": row.bbox,
                "text": row.latex or row.text,
                "score": round(score, 6),
                "bm25": round(lexical[i], 4),
                "dense": round(dense[i], 4),
            }
        )
    return results


def symbol_scores(symbols: list[CodeSymbol], query: str) -> list[tuple[float, CodeSymbol]]:
    docs = [f"{s.name} {s.qualified_name} {s.signature} {s.docstring}" for s in symbols]
    scores = bm25_scores(docs, query)
    q = set(tokenize(query))
    out: list[tuple[float, CodeSymbol]] = []
    for score, sym in zip(scores, symbols):
        name_terms = set(tokenize(f"{sym.name} {sym.qualified_name}"))
        name_bonus = 0.8 if q & name_terms else 0.0
        out.append((score + name_bonus, sym))
    return out


def symbol_search(db: Session, repo_id: str, query: str, *, limit: int = 10) -> list[dict[str, Any]]:
    symbols = db.query(CodeSymbol).filter(CodeSymbol.repo_id == repo_id).all()
    scored = symbol_scores(symbols, query)
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {
            "symbol_id": s.id,
            "name": s.name,
            "qualified_name": s.qualified_name,
            "kind": s.kind,
            "path": s.path,
            "signature": s.signature,
            "start_line": s.start_line,
            "end_line": s.end_line,
            "score": round(score, 4),
        }
        for score, s in scored[:limit]
        if score > 0
    ]
