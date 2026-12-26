"""单页文本分块、BM25 与向量检索，以及基于名次的融合。"""

import math
import re
from collections import Counter
from collections.abc import Iterator
from typing import TypedDict

_BOUNDARY = re.compile(r"[。！？；!?;\n]|\.(?=\s|$)")
_WORDS = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+|[a-z0-9]+")


class _Hit(TypedDict):
    index: int
    score: float


def split_page(text: str, size: int = 420, overlap: int = 60) -> list[str]:
    """按字符切分单页，优先在句末或换行处分块，保留相邻块的重叠。"""
    if not 0 <= overlap < size:
        raise ValueError(f"分块要求 0 ≤ overlap < size，收到 {overlap} 和 {size}")
    if not text.strip():
        return []

    chunks = []
    start = 0
    step = size - overlap
    while start + size < len(text):
        # 每步至少向前半个步长，末块尽可能留出三分之一步长的新内容。
        lower = start + overlap + max(1, step // 2)
        upper = min(start + size, len(text) - max(1, step // 3))
        end = upper
        for match in _BOUNDARY.finditer(text, lower - 1, upper):
            end = match.end()
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        start = end - overlap
    if text[start:].strip():
        chunks.append(text[start:])
    return chunks


def _terms(text: str) -> Iterator[str]:
    """连续汉字取相邻双字，独立汉字、英文词和数字整体保留。"""
    for word in _WORDS.findall(text.casefold()):
        if word.isascii() or len(word) == 1:
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i : i + 2]


def _ordered(scores: list[float], *, positive_only: bool = False) -> list[_Hit]:
    hits: list[_Hit] = [
        {"index": index, "score": score}
        for index, score in enumerate(scores)
        if not positive_only or score > 0
    ]
    return sorted(hits, key=lambda hit: hit["score"], reverse=True)


def _bm25(query: str, texts: list[str]) -> list[_Hit]:
    """用 BM25 计算分数，重复的查询词只计一次。"""
    k1, b = 1.5, 0.75
    terms = dict.fromkeys(_terms(query))
    docs = [Counter(_terms(text)) for text in texts]
    lengths = [doc.total() for doc in docs]
    avg_len = sum(lengths) / len(docs)
    if not avg_len or not terms:
        return []
    df = Counter(term for doc in docs for term in doc if term in terms)
    idf = {
        term: math.log1p((len(docs) - count + 0.5) / (count + 0.5))
        for term, count in df.items()
    }
    scores = []
    for doc, length in zip(docs, lengths):
        norm = k1 * (1 - b + b * length / avg_len)
        scores.append(
            math.fsum(
                weight * tf * (k1 + 1) / (tf + norm)
                for term, weight in idf.items()
                if (tf := doc[term])
            )
        )
    return _ordered(scores, positive_only=True)


def _unit(vector: list[float]) -> list[float]:
    length = math.hypot(*vector)
    if not length or not math.isfinite(length):
        raise ValueError("向量必须非空、有限且长度大于零")
    return [component / length for component in vector]


def _semantic(vectors: list[list[float]], query_vector: list[float]) -> list[_Hit]:
    query = _unit(query_vector)
    scores = []
    for index, vector in enumerate(vectors):
        if len(vector) != len(query):
            raise ValueError(
                f"第 {index + 1} 个向量维数为 {len(vector)}，查询维数为 {len(query)}"
            )
        score = math.fsum(a * b for a, b in zip(query, _unit(vector)))
        scores.append(max(-1.0, min(score, 1.0)))
    return _ordered(scores)


def rank(
    query: str,
    texts: list[str],
    *,
    vectors: list[list[float]] | None = None,
    query_vector: list[float] | None = None,
    limit: int = 5,
) -> dict[str, list[_Hit]]:
    """先用完整排名做 RRF 融合，再分别截取前 limit 项。下标从零开始。

    文档和查询向量须成对提供。省略向量时仅返回 BM25 的命中结果。
    """
    if limit < 0:
        raise ValueError(f"limit 不能为负数，收到 {limit}")
    if (vectors is None) != (query_vector is None):
        raise ValueError("请同时提供文档向量和查询向量")
    if vectors is not None and len(vectors) != len(texts):
        raise ValueError(f"向量数量 {len(vectors)} 与文本数量 {len(texts)} 不符")
    result: dict[str, list[_Hit]] = {"bm25": [], "vector": [], "hybrid": []}
    if not query.strip() or not texts or not limit:
        return result
    lexical = _bm25(query, texts)
    result["bm25"] = lexical[:limit]
    if vectors is not None and query_vector is not None:
        semantic = _semantic(vectors, query_vector)
        scores = [0.0] * len(texts)
        for ranking in (lexical, semantic):
            for position, hit in enumerate(ranking, start=1):
                scores[hit["index"]] += 1 / (60 + position)
        result["vector"] = semantic[:limit]
        result["hybrid"] = _ordered(scores)[:limit]
    return result
