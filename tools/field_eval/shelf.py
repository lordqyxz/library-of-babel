"""The SDKs can choose any search, reading or verification order in one shared source field."""

import math
import re
from collections import Counter

from lab.open_loop import tool

from .protocol import pack

TOOLS = [
    tool(
        "news",
        "检索公开机构新闻/发布稿快照。用英文词，按匹配度返回前12条；* 列出所有标题。可在检索词前加 new| 只看2025年以来或 old| 只看2024年底以前。",
    ),
    tool(
        "papers",
        "检索 arXiv 预印本快照。用英文词，按匹配度返回前12条；* 列出所有标题。可在检索词前加 new| 只看2025年以来或 old| 只看2024年底以前。",
    ),
    tool(
        "read_source",
        "读取编号对应的新闻正文（含段落号）或论文原始摘要。query 为 S1，长文可用 S1|5 从第5段继续读。",
    ),
    tool(
        "read_pdf",
        "读论文原文。query 为 S1|页码 或 S1|英文关键词，返回页号和该页或命中片段。快照最多含前24页。",
    ),
    tool("verify", "回查逐字引文。query 为 S1|英文原话，返回首处匹配的段落/页码及上下文，仅核对字面。"),
]
PUBLIC = {t["name"] for t in TOOLS}


def tokens(text):
    words = re.findall(r"[a-z0-9]+", text.casefold())
    return [
        w[:-1] if len(w) > 4 and w.endswith("s") else w
        for w in words
        if w not in ("and", "the", "in", "a", "for", "of", "on", "to", "or", "with")
    ]


def short(row):
    return {k: row[k] for k in ("id", "title", "published", "provider", "url", "version") if k in row}


def passage(text):
    return " ".join(text.split())


def hit(text, query, margin):
    text = passage(text)
    loc = text.casefold().find(passage(query).casefold())
    if loc < 0:
        return ""
    return text[max(0, loc - margin) : loc + len(query) + margin]


class Shelf:
    def __init__(self, rows, phase):
        self.items = {r["id"]: r for r in rows if r["period"] <= phase}
        self.index = {}
        self.df = Counter()
        for key, row in self.items.items():
            terms = Counter(tokens((row["title"] + " ") * 3 + row["text"] + " " + row["provider"]))
            self.index[key] = terms
            self.df.update(terms.keys())

    def search(self, kind, query):
        when, _, key = query.partition("|")
        scope = {"new": 1, "old": 0}.get(when.strip().lower())
        key = key if scope is not None else query
        terms = set(tokens(key))
        listing = key.strip() in ("", "*")
        hits = []
        for k, row in self.items.items():
            if row["kind"] != kind or (scope is not None and row["period"] != scope):
                continue
            idx = self.index[k]
            score = sum(
                math.log((len(self.items) + 1) / (1 + self.df[w])) * (idx[w] / (idx[w] + 1.5))
                for w in terms
                if idx[w]
            )
            if listing or score > 0:
                hits.append((-score, k, row))
        hits.sort()
        if listing:
            return dict(
                count=len(hits),
                results=[(k, row["published"], row["provider"], row["title"]) for _, k, row in hits],
            )
        return dict(
            count=len(hits),
            results=[dict(**short(row), preview=row["text"][:145]) for _, _, row in hits[:12]],
        )

    def answer(self, name, query):
        if name not in PUBLIC or not isinstance(query, str) or len(query) > 1200:
            return {"error": "工具或检索词无效"}
        if name in ("news", "papers"):
            return self.search(name, query)
        code, _, tail = query.strip().partition("|")
        row = self.items.get(code.strip().upper())
        if not row:
            return {"error": "开放范围内没有此来源编号"}
        meta = short(row)
        body = row["body"]
        pages = row.get("pages", [])
        tail = tail.strip()
        if name == "read_source":
            if not tail:
                tail = "1"
            if not (re.fullmatch(r"[1-9]\d{0,3}", tail) and int(tail) <= len(body)):
                return dict(**meta, error="请给出有效的起始段号", total=len(body))
            parts = []
            size = 0
            for n, part in enumerate(body[int(tail) - 1 :], int(tail)):
                if size and size + len(part) > 5400:
                    break
                parts.append(dict(section=n, text=part))
                size += len(part)
            return dict(
                **meta,
                kind="摘要" if row["kind"] == "papers" else "报道",
                total=len(body),
                parts=parts,
                nextSection=parts[-1]["section"] + 1 if parts[-1]["section"] < len(body) else None,
                pages=len(pages),
            )
        if name == "read_pdf":
            if not pages:
                return dict(**meta, error="此来源无可读 PDF，仍可用 read_source")
            if not tail:
                tail = "1"
            if re.fullmatch(r"\d{1,5}", tail):
                if 1 <= int(tail) <= len(pages):
                    return dict(**meta, page=int(tail), pages=len(pages), text=pages[int(tail) - 1])
                return dict(**meta, error="页码超出快照", pages=len(pages))
            return dict(
                **meta,
                pages=len(pages),
                matches=[dict(page=i, text=s) for i, p in enumerate(pages, 1) if (s := hit(p, tail, 320))][
                    :7
                ],
            )
        if not tail:
            return dict(**meta, error="请给出要回查的原话")
        for attr, parts in (("section", body), ("page", pages)):
            for n, p in enumerate(parts, 1):
                if snippet := hit(p, tail, 310):
                    return dict(**meta, found=True, **{attr: n}, text=snippet)
        return dict(**meta, found=False)

    def __call__(self, name, query):
        return pack(self.answer(name, query))
