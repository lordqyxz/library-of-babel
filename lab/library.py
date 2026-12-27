"""管理一次运行中的资料、向量缓存和可追溯的检索结果。"""

import re
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from .chat import ChatBackend, RuntimeProviders, backends
from .evidence import answer_signal, identities, identity_conflict, measurements, unique_head_phrases, undisclosed_for_query
from .ollama import ModelError, Ollama
from .ranking import _terms, rank, split_page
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

    def __init__(self, client: Ollama, *, credential_store=None) -> None:
        self.client = client
        self.providers = RuntimeProviders(credential_store)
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
                groups = [index for index, doc in enumerate(docs) for _ in doc.parts]
                heads = [doc.name + "\n" + (doc.parts[0].text if doc.parts else "")
                         for doc in docs for _ in doc.parts]
                return rank(query, texts, vectors=vectors, query_vector=question, limit=len(texts),
                            fusion="adaptive", document_groups=groups, document_heads=heads)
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
        # Keep a second internal vector candidate for confidence margin even when the UI asks for one.
        scores = self._retrieve(query, docs, texts, embedder, max(limit, 2), warnings)
        if not scores["vector"] and method != "bm25":
            method = "bm25"
            if not warnings:
                warnings.append("未检测到本地 BGE-M3，本次仅使用关键词检索。")
        matches = scores[method][:limit]
        evidence = [texts[row["index"]] for row in matches]
        bodies = []
        for hit, text in zip(matches, evidence):
            name = sources[hit["index"]]["name"]
            bodies.append(text[len(name) + 1:] if text.startswith(name + "\n") else text)
        title = sources[matches[0]["index"]]["name"] if matches else ""
        selected_id = sources[matches[0]["index"]]["id"] if matches else None
        selected_doc = self.documents.get(selected_id)
        head = selected_doc.parts[0].text if selected_doc and selected_doc.parts else ""
        def doc_head(doc):
            return (doc.name + "\n" + (doc.parts[0].text if doc.parts else "")).casefold()
        heads = {i: doc_head(doc) for i, doc in enumerate(docs)}
        own_head = doc_head(selected_doc) if selected_doc else ""
        head_specific = any(phrase in own_head for phrase in unique_head_phrases(query, heads))
        appears_relevant, evidence_reason = _evidence_status(query, bodies, scores, method, title=title,
                                                           identity_context=head, head_specific=head_specific)
        elapsed = round((perf_counter() - start) * 1000)
        answer, mode = self._answer(
            query, available.get(generator), evidence if appears_relevant else [], warnings,
        )
        if mode == "insufficient" and appears_relevant:
            appears_relevant, evidence_reason = False, "生成模型未能从所选片段确认答案，请核对原文。"
        scores = {key: value[:limit] for key, value in scores.items()}
        hits = {row["index"] for rows in scores.values() for row in rows}
        return {
            "query": query, "method": method, "scores": scores, "total": len(texts),
            "sources": {str(i): sources[i] for i in sorted(hits)},
            "answer": answer, "mode": mode, "generator": generator,
            "embedder": embedder if scores["vector"] else None,
            "elapsed": elapsed, "warnings": warnings, "limit": limit,
            "evidenceStatus": "sufficient" if appears_relevant else "insufficient",
            "evidenceReason": evidence_reason,
            "evidenceOrder": [str(row["index"]) for row in matches],
            "fusion": "adaptive-semantic-identity" if method == "hybrid" else None,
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
    return _evidence_status(query, texts, scores, method)[0]


def _months(text: str) -> set[int]:
    chinese = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
               "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}
    found = set()
    for match in re.finditer(r"(?<![\d一二三四五六七八九十])(\d{1,2}|十一|十二|[一二三四五六七八九十])月", text):
        value = match.group(1)
        number = int(value) if value.isascii() else chinese.get(value, 0)
        if 1 <= number <= 12:
            found.add(number)
    for number, name in enumerate(("january", "february", "march", "april", "may", "june", "july",
                                   "august", "september", "october", "november", "december"), 1):
        pattern = (r"\b(?:in|during|on|by|since|before|after)\s+may\b|\bmay\s+\d{1,4}\b"
                   if name == "may" else r"\b" + name + r"\b")
        if re.search(pattern, text, re.I):
            found.add(number)
    return found


def _evidence_status(query: str, texts: list[str], scores: dict, method: str, *, title: str = "", identity_context: str = "", head_specific: bool = False) -> tuple[bool, str]:
    """启发式门槛，降低把最相近的无关段落误当答案的概率。"""
    if not texts:
        return False, "没有检索到可核对的原文。"
    text = texts[0]
    context = title + "\n" + text
    resolved_specific = False
    if undisclosed_for_query(query, text):
        return False, "片段明确表示相关信息未披露或未提供。"
    identifiers = list(identities(query))
    identifiers += re.findall(r"(?:编号|型号|版本|批次)\s*[:：]?\s*([甲乙丙丁一二三四五六七八九十]+)", query)
    identity_text = context + "\n" + identity_context
    page_ids = identities(text)
    if identity_conflict(identities(query), page_ids):
        return False, "当前片段的编号或年份与问题不一致。"
    for identifier in identifiers:
        if not re.search(r"(?<![a-z0-9])" + re.escape(identifier) + r"(?![a-z0-9])", identity_text, re.I):
            return False, "片段未确认问题指定的编号、型号或版本。"
    asked_months = _months(query)
    if asked_months and not asked_months <= _months(context):
        return False, "片段未确认问题指定的月份。"
    free_question = re.search(r"是否免费|能否免费|可以免费|免费吗|免不免费|是否收费|\b(?:is it free|free of charge)\b", query, re.I)
    if free_question and not re.search(r"免费|无偿|收费|付费|\b(?:free of charge|free|charges?|paid)\b", text, re.I):
        return False, "片段没有说明是否收费。"
    if free_question:
        resolved_specific = True
    amount_question = re.search(r"多少钱|(?:价格|费用|租金|收费|成本|金额).{0,5}(?:多少|几何|数额)|"
                                r"(?:多少|几).{0,5}(?:价格|费用|租金|金额)|\bhow much\b", query, re.I)
    causal_question = re.search(r"为什么|为何|什么原因|原因是什么|\bwhy\b", query, re.I)
    causal_answer = re.search(r"因为|由于|缘于|原因是|因此|导致|使得|以便|为了|\b(?:because|due to|owing to|results? from|in order to)\b", text, re.I)
    if causal_question and causal_answer:
        resolved_specific = True
    if amount_question and not free_question:
        money = re.compile(r"免费|无偿|(?:\d+(?:\.\d+)?\s*(?:元|美元|欧元|英镑|块钱|人民币|dollars?|usd|eur))|(?:(?:[¥￥$€£]|人民币|usd|eur)\s*\d+)", re.I)
        labels = [label for label in ("租金", "票价", "运费", "学费", "房价", "rent", "fare") if label in query.casefold()]
        sentences = re.split(r"[。！？!?；;\n]|\.(?=\s|$)", text)
        usable = [s for s in sentences if money.search(s)]
        if labels:
            specific = ("租金", "票价", "运费", "学费", "房价", "rent", "fare")
            usable = [s for s in usable if any(label in s.casefold() for label in labels)
                      or (any(label in title.casefold() for label in labels)
                          and not any(label in s.casefold() for label in specific if label not in labels))]
        if not usable:
            return False, "片段涉及相关主题，但没有找到所问的价格或费用。"
        resolved_specific = True
    if re.search(r"数量|多少(?:只|个|人|件|台|名|份|条|种)|\bhow many\b", query, re.I):
        requested = re.search(r"多少\s*(只|个|人|件|台|名|份|条|种|项|组|头|羽)", query)
        count_pattern = (r"(?:\d+|[一二三四五六七八九十百千万两]+)\s*" + re.escape(requested.group(1))
                         if requested else r"(?:\d+|[一二三四五六七八九十百千万两]+)\s*(?:只|个|人|件|台|名|份|条|种|项|组|头|羽)|\b\d+\s+(?:birds?|people|items?|animals?|samples?)\b")
        if (not re.search(count_pattern, text, re.I)
                or ("数量" in query and not requested and not re.search(r"数量|总数|共有|共计|合计|\b(?:total|number of)\b", text, re.I))):
            return False, "片段涉及相关主题，但没有找到所问的数量。"
        resolved_specific = True
    if re.search(r"(?:多少|几).{0,6}(?:比例|百分比|成功率)|(?:比例|百分比|成功率).{0,6}(?:多少|几)", query):
        if not re.search(r"\d+(?:\.\d+)?\s*%|百分之\s*[一二三四五六七八九十百零\d]+|\b\d+(?:\.\d+)?\s*percent\b", text, re.I):
            return False, "片段没有找到所问的比例或成功率。"
    if re.search(r"多久|多长时间|保质期|有效期|多少(?:分钟|小时|天|周|个月|年)|\bhow long\b", query, re.I):
        if not re.search(r"(?:\d+(?:\.\d+)?|[一二三四五六七八九十百两]+)\s*(?:分钟|小时|天|日|周|个月|年)|\b\d+(?:\.\d+)?\s*(?:minutes?|hours?|days?|weeks?|months?|years?)\b", text, re.I):
            return False, "片段没有找到所问的时长或期限。"
    expected_measures = measurements(query)
    if expected_measures and not expected_measures <= measurements(context):
        return False, "片段未确认问题指定的数量或单位条件。"
    for condition in re.findall(r"(?:在|于)([\u4e00-\u9fff]{2,8}?)(?:环境|条件)(?:下|中)", query):
        if condition not in context:
            return False, "片段未确认问题指定的环境或条件。"
    if re.search(r"真机|实机|\breal[ -]world\b|\breal robots?\b", query, re.I):
        if (re.search(r"仿真|模拟|\bsimulation\b|\bsimulated\b", text, re.I)
                and (not re.search(r"真机|实机|\breal[ -]world\b|\breal robots?\b", text, re.I)
                     or re.search(r"非真机|没有真机|未在真机|not (?:a |the )?real robot", text, re.I))):
            return False, "片段描述仿真，未确认问题要求的真机条件。"
    signal, signal_reason = answer_signal(query, text)
    if signal is False:
        return False, signal_reason
    if signal:
        resolved_specific = True
    terms = re.sub(r"是什么|为什么|如何|怎么|哪些|什么|请问|可以|是否|有什么", " ", query.lower())
    units = set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", terms))
    units.update(re.findall(r"[a-z0-9]+", terms))
    useful = {term for term in units if term not in {"什么", "多少", "哪些", "如何", "怎么", "是否", "需要", "结果", "情况", "资料", "记录", "问题"}}
    matched = {term for term in useful if term in context.casefold()}
    # Adjacent overlapping Chinese bigrams of a single topic are one clue, not independent evidence.
    intervals = sorted((m.start(), m.end()) for term in matched if not term.isascii()
                       for m in re.finditer(re.escape(term), context.casefold()))
    groups = 0
    end = -1
    for start, stop in intervals:
        if start > end:
            groups += 1
        end = max(end, stop)
    strong = (groups >= 2 or any(term.isascii() and len(term) >= 3 for term in matched)
              or (resolved_specific and bool(matched)))
    # A long exact question clause with a concrete action is stronger than one topic bigram.
    clauses = re.findall(r"[\u3400-\u9fff]{6,}", re.sub(r"什么|哪些|多少|为何|如何|怎么|是否|请问", " ", query))
    if any(clause in text and re.search(r"决定|复核|确认|讨论|批准|发布|处理|更换|检查|记录", clause)
           for clause in clauses):
        strong = True
    if re.search(r"在哪里|在哪儿|在哪个地方", query):
        fragments = re.findall(r"[\u3400-\u9fff]{6,}", re.sub(r"在哪里|在哪儿|在哪个地方|请问", " ", query))
        if any(re.search(re.escape(fragment) + r"(?:在|位于|是|为)[\u3400-\u9fff]{2,}", text) for fragment in fragments):
            strong = True
    if method == "bm25":
        ok = strong or query.lower() in context.casefold()
        return ok, "片段有词面关联，请核对完整上下文。" if ok else "片段与问题缺少足够关联。"
    index = scores[method][0]["index"]
    similarity = next((r["score"] for r in scores["vector"] if r["index"] == index), 0)
    vector = scores["vector"]
    semantic_margin = (len(vector) > 1 and vector[0]["index"] == index and similarity >= 0.58
                       and similarity - vector[1]["score"] >= 0.06)
    english_words = len(re.findall(r"\b[a-z]{3,}\b", text, re.I))
    cross_language = (bool(re.search(r"[\u3400-\u9fff]", query)) and
                      (english_words >= 3 or (signal is True and english_words >= 1)))
    cross_margin = (cross_language and len(vector) > 1 and vector[0]["index"] == index
                    and similarity >= 0.53 and similarity - vector[1]["score"] >= 0.05)
    cross_second = (cross_language and signal is True and len(vector) > 1 and vector[1]["index"] == index
                    and similarity >= 0.53 and vector[0]["score"] - similarity <= 0.025)
    named_identity = any(not identifier.isdigit() for identifier in identifiers) and signal is True
    strong_document = head_specific and signal is True
    ok = similarity >= 0.62 or semantic_margin or cross_margin or cross_second or (strong and similarity >= 0.48) or named_identity or strong_document
    return ok, "片段与问题有关，仍需核对条件和上下文。" if ok else "片段与问题缺少足够关联。"
