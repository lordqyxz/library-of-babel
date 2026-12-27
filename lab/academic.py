"""Read-only scholarly tools. Only returned IDs can be opened by the model."""

from hashlib import sha256
import re
from urllib.parse import urlsplit

from .open_loop import tool
from .research_search import _openalex, _europe_pmc

TOOLS = sorted(
    [
        tool(
            "papers",
            "从 OpenAlex 跨期刊检索论文。query 是自选的学术检索词。返回来源编号、题名、日期和摘要开头。",
        ),
        tool(
            "preprints",
            "在 arXiv 检索预印本。query 是自选检索词。返回来源编号、题名、日期和摘要开头，支持按页读 PDF。",
        ),
        tool("literature", "从 Europe PMC 检索文献和摘要。query 是自选检索词。"),
        tool("news", "在 MIT News 站内检索机构新闻。query 是自选英文关键词。"),
        tool(
            "read_source", "读原始摘要或新闻正文。query 为来源编号，如 S1。长文可用 S1|4000 指定字符起点。"
        ),
        tool(
            "read_pdf",
            "读 arXiv 论文原文，query 为 S1|页码 或 S1|英文检索串。检索范围限前24页，返回页码和原文片段。",
        ),
        tool(
            "verify",
            "在已获取的原文里核对字面引文并返回上下文。query 形如 S1|英文原句。只能核对原句，不能判断观点正确与否。",
        ),
    ],
    key=lambda t: t["name"],
)
SEARCH = {"papers", "preprints", "literature", "news"}


def normalize(s):
    return " ".join(s.split())


def identity(title):
    return re.sub(r"[^\w]", "", title.casefold())


def sources(kind, query):
    if kind == "papers":
        return _openalex(query)
    if kind == "literature":
        return _europe_pmc(query)
    if kind == "news":
        from .open_news import search
    else:
        from .open_arxiv import search
    return search(query)


def arxiv_url(url):
    match = re.fullmatch(
        r"https://(?:arxiv\.org/(?:abs|pdf)/|doi\.org/10\.48550/arxiv\.)(\d{4}\.\d{4,5}(?:v\d+)?)",
        url,
        re.I,
    )
    return "https://arxiv.org/abs/" + match[1] if match else None


class Academic:
    def __init__(self, excluded=(), fetch=None):
        self.excluded = set(excluded)
        self.catalog = {}
        self.pages = {}
        self.news = {}
        self.fetch = fetch or (lambda fn, *args: fn(*args))

    def search(self, kind, query):
        if len(query) > (128 if kind == "news" else 400):
            return dict(error="检索词太长")
        items = self.fetch(sources, kind, query)
        hits = []
        for d in items:
            url = d["url"]
            if (
                not isinstance(url, str)
                or len(url) > 1000
                or urlsplit(url).scheme != "https"
                or urlsplit(url).hostname
                not in {"doi.org", "openalex.org", "arxiv.org", "europepmc.org", "news.mit.edu"}
                or sha256(identity(d["title"]).encode()).hexdigest() in self.excluded
            ):
                continue
            key = next((k for k, r in self.catalog.items() if r["url"].casefold() == url.casefold()), None)
            if not key:
                key = f"S{len(self.catalog) + 1}"
                self.catalog[key] = {
                    k: d.get(k, "") for k in ("title", "provider", "url", "text", "published")
                }
            hits.append(
                dict(
                    id=key,
                    title=d["title"][:270],
                    date=d["published"],
                    source=d["provider"],
                    url=url,
                    preview=normalize(d["text"])[:205],
                )
            )
            if len(hits) >= 6:
                break
        return dict(results=hits)

    def body(self, key):
        row = self.catalog[key]
        if row["provider"] != "MIT News":
            return row["text"]
        if key not in self.news:
            from .open_news import read

            self.news[key] = self.fetch(read, row["url"])
        return self.news[key]

    def pdf(self, key, term):
        url = arxiv_url(self.catalog[key]["url"])
        if not url:
            return dict(error="此记录没有可安全读取的 arXiv PDF")
        if key not in self.pages:
            from .open_arxiv import pages

            self.pages[key] = self.fetch(pages, url)
        data = self.pages[key]
        if not data:
            return dict(error="没有可读文本页")
        if not term or term.isdigit():
            i = int(term or "1")
            if not 1 <= i <= len(data):
                return dict(error="页码超出已读取范围", pages=len(data))
            return dict(id=key, page=i, pages=len(data), text=data[i - 1][:5600])
        hits = []
        for i, txt in enumerate(data, 1):
            txt = normalize(txt)
            pos = txt.lower().find(term.lower())
            if pos >= 0:
                hits.append(dict(page=i, text=txt[max(0, pos - 180) : pos + 470]))
            if len(hits) == 5:
                break
        return dict(id=key, pages=len(data), matches=hits)

    def action(self, kind, query):
        if not query.strip() or len(query) > 1400:
            return dict(error="query 为空或过长")
        if kind in SEARCH:
            return self.search(kind, query.strip())
        key, _, term = query.partition("|")
        key = key.strip().strip("[]").upper()
        term = term.strip()
        if key not in self.catalog:
            return dict(error="无此来源编号")
        row = self.catalog[key]
        if kind == "read_pdf":
            return self.pdf(key, term)
        if kind == "read_source":
            body = self.body(key)
            start = int(term or "0")
            return dict(
                id=key,
                title=row["title"],
                url=row["url"],
                type="新闻" if key in self.news else "摘要",
                date=row["published"],
                start=start,
                total=len(body),
                text=body[start : start + 4000],
            )
        if kind == "verify":
            needle = normalize(term.strip('“”"'))
            if len(needle) < 6:
                return dict(error="引文太短")
            for page, body in enumerate([self.body(key), *self.pages.get(key, [])]):
                txt = normalize(body)
                i = txt.find(needle)
                if i >= 0:
                    return dict(
                        id=key,
                        found=True,
                        page=page or "摘要或新闻",
                        text=txt[max(0, i - 125) : i + len(needle) + 125],
                    )
            return dict(id=key, found=False)
        raise ValueError("未知研究工具。")
