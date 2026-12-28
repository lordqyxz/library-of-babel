"""Version-pinned arXiv HTML passages. Never follow URLs inside an article."""

import re
from collections import Counter
from html.parser import HTMLParser

from . import open_arxiv

_ANCHOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_VOID = set("area base br col embed hr img input link meta param source track wbr".split())
_SKIP = set("script style noscript template nav svg iframe object canvas math".split())
_HIDDEN = set("hidden invisible sr-only visually-hidden ltx_hidden ltx_abstract ltx_navigation".split())


def _excluded(tag, attrs, classes):
    return (
        tag in _SKIP
        or "hidden" in attrs
        or attrs.get("aria-hidden", "").lower() == "true"
        or classes & _HIDDEN
        or any(c.startswith("ltx_bib") for c in classes)
        or attrs.get("role") in ("navigation", "doc-bibliography", "doc-abstract")
        or attrs.get("id") in ("abstract", "references", "bibliography")
        or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", attrs.get("style", ""), re.I)
    )


class _Article(HTMLParser):
    """Only accept a complete marked article and stable, unique element IDs."""

    def __init__(self, identifier):
        super().__init__(convert_charrefs=True)
        self.identifier = identifier
        self.stack = []
        self.watermark = []
        self.verified = self.inside = self.complete = False
        self.ids = Counter()
        self.fragments = []
        self.capture = None
        self.parts = []

    def _flush(self):
        text = " ".join("".join(self.parts).split())
        if text and len(text) <= 12000:
            self.fragments.append((self.capture, text))
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if len(self.stack) >= 256 or len(self.fragments) > 2400:
            raise ValueError("网页结构超出读取范围。")
        attrs = {name: value or "" for name, value in attrs}
        anchor = attrs.get("id", "")
        classes = set(attrs.get("class", "").split())
        if anchor:
            self.ids[anchor] += 1
        hidden = bool((self.stack and self.stack[-1]["hidden"]) or _excluded(tag, attrs, classes))
        frame = dict(tag=tag, hidden=hidden, anchor=anchor)
        if hidden and self.capture and self.stack and not self.stack[-1]["hidden"]:
            # Omitted content (e.g. a formula) cannot turn two fragments into
            # a contiguous quote. Never insert generated formula translations.
            self._flush()
        if not hidden:
            if tag == "div" and anchor == "watermark-tr":
                if self.verified or self.inside or self.complete:
                    raise ValueError("网页版本标识重复。")
                frame["stamp"] = True
            if tag == "article" and "ltx_document" in classes:
                if not self.verified or self.inside or self.complete:
                    raise ValueError("未能确认网页的论文版本。")
                frame["article"] = self.inside = True
            if self.inside:
                if self.capture:
                    if tag in {"tr", "th", "td", "br", "p"}:
                        self.parts.append(" ")
                else:
                    figure = next((f for f in reversed(self.stack) if f["tag"] == "figure"), None)
                    if tag == "figcaption" and figure:
                        anchor = figure["anchor"]
                    elif not (
                        (tag == "p" and "ltx_p" in classes and not figure)
                        or (tag == "figure" and "ltx_table" in classes)
                    ):
                        anchor = ""
                    if _ANCHOR.fullmatch(anchor):
                        self.capture = anchor
                        frame["root"] = True
        if tag not in _VOID:
            self.stack.append(frame)

    def handle_data(self, data):
        if not self.stack or self.stack[-1]["hidden"]:
            return
        if self.capture:
            self.parts.append(data)
        elif self.stack[-1].get("stamp"):
            self.watermark.append(data)

    def handle_endtag(self, tag):
        if tag in _VOID or not self.stack:
            return
        if self.stack[-1]["tag"] != tag:
            if self.inside:
                raise ValueError("论文网页正文结构不完整。")
            return
        frame = self.stack.pop()
        if frame.get("stamp"):
            marker = re.fullmatch(r"\s*arXiv:([^\s]+)(?:\s+[^<>]*)?", "".join(self.watermark))
            if not marker or marker[1] != self.identifier:
                raise ValueError("网页版本与请求不一致。")
            self.verified = True
        if frame.get("root"):
            self._flush()
            self.capture = None
        if frame.get("article"):
            self.inside, self.complete = False, True


def parse(data: bytes, identifier: str) -> list[tuple[str, str]]:
    if (
        not isinstance(data, bytes)
        or len(data) > 3_500_000
        or not open_arxiv._ID.fullmatch(identifier)
        or not re.search(r"v\d+$", identifier)
    ):
        raise ValueError("需要有效的 arXiv 论文版本。")
    parser = _Article(identifier)
    parser.feed(data.decode("utf-8"))
    parser.close()
    results = [(anchor, text) for anchor, text in parser.fragments if parser.ids[anchor] == 1]
    if not parser.complete or not results or len(results) > 1200:
        raise ValueError("网页未包含可定位的论文正文。")
    return results


def read(url):
    prefix = "https://arxiv.org/abs/"
    identifier = url.removeprefix(prefix)
    if (
        not url.startswith(prefix)
        or not open_arxiv._ID.fullmatch(identifier)
        or not re.search(r"v\d+$", identifier)
    ):
        raise ValueError("该条目缺少明确的 arXiv 版本。")
    data = open_arxiv._download("https://arxiv.org/html/" + identifier, "text/html", 3_500_000)
    return parse(data, identifier)


def search(passages, term):
    """Return bounded literal matches. A text anchor is never a PDF page."""
    hits = []
    for anchor, text in passages:
        pos = text.lower().find(term.lower())
        if pos < 0:
            continue
        start = max(0, min(pos - 600, len(text) - 2200))
        hits.append(dict(anchor=anchor, text=text[start : start + 2200]))
        if len(hits) >= 4:
            break
    return hits
