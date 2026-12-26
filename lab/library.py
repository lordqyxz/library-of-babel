"""管理一次运行中的资料、向量缓存和可追溯的检索结果。"""

import re
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from .chat import ChatBackend, RuntimeProviders, backends
from .ollama import ModelError, Ollama
from .ranking import rank, split_page
from .samples import NOTES


@dataclass(frozen=True)
class Passage:
    """一段可定位的原文。"""

    page: int
    number: int
    text: str


@dataclass
class Document:
    """一份文档和仅在内存中保留的嵌入。"""

    name: str
    parts: list[Passage]
    sample: bool = False
    vectors: list[list[float]] | None = None
    model: str | None = None

    def embed(self, client: Ollama, model: str) -> list[list[float]]:
        """第一次被选中时向量化。"""
        if self.vectors is None or self.model != model:
            self.vectors = client.embed(model, [part.text for part in self.parts])
            self.model = model
        return self.vectors


class Library:
    """单机单人资料库。调用方负责串行化修改。"""

    def __init__(self, client: Ollama) -> None:
        self.client = client
        self.providers = RuntimeProviders()
        self.documents: dict[str, Document] = {}
        for index, (name, pages) in enumerate(NOTES.items()):
            parts = [Passage(i, 1, text) for i, text in enumerate(pages, 1)]
            self.documents[f"demo-{index}"] = Document(name, parts, sample=True)

    def catalog(self) -> list[dict]:
        """仅返回资料摘要，选中资料后才返回命中的正文。"""
        return [
            {"id": key, "name": doc.name, "sample": doc.sample,
             "count": len(doc.parts), "pages": len({p.page for p in doc.parts})}
            for key, doc in self.documents.items()
        ]

    def add(self, name: str, pages: list[tuple[int, str]]) -> str:
        """按页分块，不混合不同页的内容。"""
        if any(doc.name == name for doc in self.documents.values()):
            raise ValueError("已有同名资料，请先移除旧文件或改名后再导入。")
        parts = [
            Passage(page, number, part)
            for page, text in pages
            for number, part in enumerate(split_page(text), 1)
        ]
        if not parts:
            raise ValueError("资料没有可检索的文字。")
        if sum(len(d.parts) for d in self.documents.values()) + len(parts) > 1200:
            raise ValueError("资料库最多容纳 1200 个片段，请移除部分资料。")
        key = uuid4().hex
        self.documents[key] = Document(name, parts)
        return key

    def remove(self, key: str) -> None:
        """移除导入文件及其向量缓存。"""
        if key not in self.documents or self.documents[key].sample:
            raise ValueError("只能移除已导入的文件。")
        del self.documents[key]

    def _retrieve(
        self, query: str, docs: list[Document], texts: list[str],
        model: str | None, limit: int, warnings: list[str],
    ) -> dict:
        if model:
            try:
                # 多条新闻通常各有一个片段，合并调用，避免每篇多一次 HTTP 往返。
                pending = [d for d in docs if d.vectors is None or d.model != model]
                if len(pending) > 1:
                    inputs = [part.text for d in pending for part in d.parts]
                    encoded = self.client.embed(model, inputs)
                    if len(encoded) != len(inputs):
                        raise ModelError("返回的向量条数不匹配")
                    pos = 0
                    for doc in pending:
                        end = pos + len(doc.parts)
                        doc.vectors, doc.model = encoded[pos:end], model
                        pos = end
                vectors = [v for d in docs for v in d.embed(self.client, model)]
                question = self.client.embed(model, [query])[0]
                return rank(query, texts, vectors=vectors, query_vector=question, limit=limit)
            except (ModelError, ValueError) as exc:
                warnings.append(f"{exc}。本次仅使用关键词检索。")
        return rank(query, texts, limit=limit)

    def search(
        self, query: str, keys: list[str], method: str = "hybrid",
        limit: int = 3, generator: str = "",
    ) -> dict:
        """给出相同语料的并行排名和选定方法的证据。"""
        start = perf_counter()
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 400:
            raise ValueError("请输入 1 至 400 字的问题。")
        query = query.strip()
        if (not isinstance(keys, list) or not keys
                or any(not isinstance(k, str) or k not in self.documents for k in keys)
                or len(keys) != len(set(keys))):
            raise ValueError("请选择有效的资料，若资料已被移除请刷新页面。")
        if method not in ("bm25", "vector", "hybrid") or type(limit) is not int or not 1 <= limit <= 8:
            raise ValueError("检索设置无效。")
        embedder, models = self.client.models()
        available = backends(self.client.port, models, self.providers) if generator else {}
        if not isinstance(generator, str) or (generator and generator not in available):
            raise ValueError("所选生成模型不可用，请刷新模型列表。")
        warnings = []
        docs = [self.documents[k] for k in keys]
        sources = [
            {"id": key, "name": doc.name, "sample": doc.sample, "page": part.page,
             "number": part.number, "text": part.text}
            for key, doc in zip(keys, docs) for part in doc.parts
        ]
        texts = [s["text"] for s in sources]
        scores = self._retrieve(query, docs, texts, embedder, limit, warnings)
        if not scores["vector"] and method != "bm25":
            method = "bm25"
            if not warnings:
                warnings.append("未检测到本地 BGE-M3，本次仅使用关键词检索。")
        matches = scores[method]
        evidence = [texts[row["index"]] for row in matches]
        appears_relevant = _has_evidence(query, evidence, scores, method)
        elapsed = round((perf_counter() - start) * 1000)
        answer, mode = self._answer(
            query, available.get(generator), evidence if appears_relevant else [], warnings,
        )
        hits = {row["index"] for rows in scores.values() for row in rows}
        return {
            "query": query, "method": method, "scores": scores, "total": len(texts),
            "sources": {str(i): sources[i] for i in sorted(hits)},
            "answer": answer, "mode": mode, "generator": generator,
            "embedder": embedder if scores["vector"] else None,
            "elapsed": elapsed, "warnings": warnings, "limit": limit,
        }

    def _answer(
        self, query: str, generator: ChatBackend | None, evidence: list[str], warnings: list[str],
    ) -> tuple[str, str]:
        if evidence and generator:
            try:
                answer = self.client.answer(generator, query, evidence)
                if answer != "资料不足":
                    return answer, "generated"
                evidence = []
            except ModelError as exc:
                warnings.append(str(exc))
        if not evidence:
            return "所选资料中没有找到足够的依据。请换个问法或添加相关文档。", "insufficient"
        return evidence[0], "extract"


def _has_evidence(query: str, texts: list[str], scores: dict, method: str) -> bool:
    """启发式门槛，降低把最相近的无关段落误当答案的概率。"""
    if not texts:
        return False
    terms = re.sub(r"是什么|为什么|如何|怎么|哪些|什么|请问|可以|是否|有什么", " ", query.lower())
    units = set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", terms))
    units.update(re.findall(r"[a-z0-9]+", terms))
    literal = any(term in texts[0].lower() for term in units)
    if method == "bm25":
        return literal or query.lower() in texts[0].lower()
    index = scores[method][0]["index"]
    similarity = next((r["score"] for r in scores["vector"] if r["index"] == index), 0)
    return similarity >= 0.52 or (literal and (method == "hybrid" or similarity >= 0.4))
