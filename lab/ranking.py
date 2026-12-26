"""单页文本分块、BM25 与向量检索，以及基于名次的融合。"""

import math
import re
from collections import Counter
from collections.abc import Iterator
from typing import TypedDict
from .evidence import answer_signal, identities, identity_conflict, unique_head_phrases

_BOUNDARY = re.compile(r"[。！？；!?;\n]|\.(?=\s|$)")
_WORDS = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+|[a-z0-9]+")
_FUSION_STOP = set("什么 哪些 如何 怎么 是否 可以 需要 请问 有些 这个 那个 一个 以及 相关 记录 资料 情况 进行 时候 多少 为什么 哪个 哪一 有什么 what which when where does should could would from that this with have about the and for are was were has had can how why its their these those".split())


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
    fusion: str = "rrf",
    document_groups: list[int] | None = None,
    document_heads: list[str] | None = None,
) -> dict[str, list[_Hit]]:
    """分别计算原始排名；rrf 为等权名次融合，adaptive 为语义分加有界词面覆盖奖励。

    均先计算完整排名再截取前 limit 项，下标从零开始。省略向量时仅返回 BM25。
    """
    if limit < 0:
        raise ValueError(f"limit 不能为负数，收到 {limit}")
    if fusion not in ("rrf", "adaptive"):
        raise ValueError("融合方式无效")
    if (document_groups is None) != (document_heads is None) or (document_groups is not None and
            (len(document_groups) != len(texts) or len(document_heads) != len(texts))):
        raise ValueError("文档身份上下文无效")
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
        if fusion == "rrf":
            for ranking in (lexical, semantic):
                for position, hit in enumerate(ranking, start=1):
                    scores[hit["index"]] += 1 / (60 + position)
        else:
            # A low-coverage lexical hit should not outweigh a large semantic gap.
            # Use document-frequency-weighted coverage as a bounded precision bonus.
            query_terms = {t for t in _terms(query) if len(t) > 1 and t not in _FUSION_STOP}
            documents = [set(_terms(text)) for text in texts]
            df = Counter(t for doc in documents for t in doc if t in query_terms)
            weights = {t: math.log1p((len(texts) + 1) / (df[t] + 1)) for t in query_terms}
            total = sum(weights.values()) or 1
            requested = identities(query)
            head_ids = [identities(head) for head in document_heads] if document_heads is not None else []
            head_terms = {group: set(_terms(head)) for group, head in zip(document_groups or [], document_heads or [])}
            group_identity = {group: identities(head) for group, head in zip(document_groups or [], document_heads or [])}
            eligible_groups = {group for group, values in group_identity.items() if not requested or requested <= values}
            if not eligible_groups:
                eligible_groups = set(group_identity)
            rare = {term for term in query_terms if term.isascii() and len(term) >= 6
                    and len({group for group, words in head_terms.items() if group in eligible_groups and term in words}) == 1}
            head_texts = {group: head.casefold() for group, head in zip(document_groups or [], document_heads or [])}
            phrases = unique_head_phrases(query, head_texts, eligible_groups)
            for hit in semantic:
                index = hit["index"]
                coverage = sum(weights[t] for t in query_terms & documents[index]) / total
                scores[index] = hit["score"] + 0.10 * coverage * coverage
                if document_heads is not None:
                    head = document_heads[index]
                    page = texts[index]
                    if head and "\n" in head:
                        title = head.split("\n", 1)[0]
                        if page.startswith(title + "\n"):
                            page = page[len(title) + 1:]
                    page_ids = identities(page)
                    signal, _ = answer_signal(query, page)
                    if signal is False:
                        scores[index] -= 0.025
                    matched = requested & head_ids[index]
                    named = {value for value in requested if re.search(r"[a-z]", value)}
                    head_named = {value for value in head_ids[index] if re.search(r"[a-z]", value)}
                    if named and not named <= head_named:
                        matched = set()
                        if head_named:
                            scores[index] -= 0.08
                    if requested and matched:
                        scores[index] += min(0.08, 0.035 + 0.025 * len(matched) / len(requested) + (0.02 if signal else 0))
                    if identity_conflict(requested, page_ids):
                        scores[index] -= 0.08
                    if rare and signal and document_groups[index] in eligible_groups and any(term in head_terms[document_groups[index]] for term in rare):
                        scores[index] += 0.015
                    if signal and phrases and document_groups[index] in eligible_groups and any(term in head_texts[document_groups[index]] for term in phrases):
                        scores[index] += 0.02
        result["vector"] = semantic[:limit]
        result["hybrid"] = _ordered(scores)[:limit]
    return result
