"""Read-only MIT News search and article text for open research."""

from datetime import date
from html.parser import HTMLParser
from http.client import HTTPException
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

_SITE = "https://news.mit.edu"
_ARTICLE = re.compile(r"https://news\.mit\.edu/20[0-9]{2}/[a-zA-Z0-9][a-zA-Z0-9_-]{0,254}")
_MAX_BYTES = 2 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect)


def _html(url):
    request = Request(url, headers={"Accept": "text/html", "User-Agent": "LibraryOfBabel/1.0"})
    try:
        with _OPENER.open(request, timeout=7) as response:
            if (response.status != 200 or response.headers.get_content_type() != "text/html"
                    or response.headers.get_content_disposition() == "attachment"):
                raise ValueError("MIT News 未返回公开 HTML 页面。")
            data = response.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise ValueError("MIT News 页面过大，已停止读取。")
        return data.decode("utf-8")
    except HTTPError as exc:
        exc.close()
        raise ValueError(f"MIT News 返回 HTTP {exc.code}，已停止访问。") from None
    except (OSError, HTTPException, UnicodeError):
        raise ValueError("MIT News 页面暂时无法读取。") from None


def _text(parts):
    return " ".join("".join(parts).split())


class _Results(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = {}
        self.row = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if tag == "article" and "search-result-item" in classes:
            self.row = {"provider": "MIT News", "title": "", "url": "", "published": "", "text": ""}
            self.field = None
        if self.row is None:
            return
        if tag == "a" and "search-result-item--title--link" in classes:
            href = attr.get("href") or ""
            self.row["url"] = _SITE + href if href.startswith("/") else href
            self.field, self.parts = "title", []
        elif tag == "div" and "search-result-item--dek" in classes:
            self.field, self.parts = "text", []
        elif tag == "time":
            try:
                self.row["published"] = date.fromisoformat((attr.get("datetime") or "")[:10]).isoformat()
            except ValueError:
                pass

    def handle_data(self, data):
        if self.field:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.row is None:
            return
        if (tag, self.field) in (("a", "title"), ("div", "text")):
            self.row[self.field] = _text(self.parts)
            self.field = None
        if tag == "article":
            url = self.row["url"]
            if len(self.rows) < 8 and self.row["title"] and _ARTICLE.fullmatch(url):
                self.rows.setdefault(url, self.row)
            self.row = self.field = None


class _Story(HTMLParser):
    # Some reports present their findings as lists, with inline links and units.
    _blocks = {"p", "li", "h2", "h3", "h4", "blockquote"}
    _exclude = {"script", "style", "noscript", "template", "nav", "aside", "figure", "iframe", "svg"}
    _void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.hidden = 0
        self.blocks = 0
        self.parts = []
        self.paragraphs = []

    def _flush(self):
        if text := _text(self.parts):
            self.paragraphs.append(text)
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if not self.stack and attr.get("itemprop") != "articleBody" and "news-article--content--body" not in classes:
            return
        if tag in self._void:
            if tag == "br":
                self.handle_data(" ")
            return
        self.stack.append(tag)
        if self.hidden:
            return
        if (tag in self._exclude or "hidden" in attr or attr.get("aria-hidden") == "true"
                or "visually-hidden" in classes):
            self.hidden = len(self.stack)
        elif tag in self._blocks:
            self._flush()
            self.blocks += 1

    def handle_endtag(self, tag):
        if not self.stack or tag != self.stack[-1]:
            return
        if self.hidden:
            if len(self.stack) == self.hidden:
                self.hidden = 0
        elif tag in self._blocks:
            self._flush()
            self.blocks -= 1
        self.stack.pop()

    def handle_data(self, data):
        if self.blocks and not self.hidden:
            self.parts.append(data)


def search(query: str) -> list[dict]:
    """Return up to eight distinct stories, in MIT News search order."""
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 128:
        raise ValueError("MIT News 检索词长度须为 1 至 128 个字符。")
    parser = _Results()
    parser.feed(_html(_SITE + "/search?" + urlencode({"keyword": query.strip()})))
    parser.close()
    return list(parser.rows.values())


def read(url: str) -> str:
    """Read the visible article paragraphs without following links or redirects."""
    if not isinstance(url, str) or not _ARTICLE.fullmatch(url):
        raise ValueError("仅支持 MIT News 官方报道链接。")
    parser = _Story()
    parser.feed(_html(url))
    parser.close()
    if not parser.paragraphs or parser.stack:
        raise ValueError("未找到完整的 MIT News 报道正文。")
    return "\n\n".join(parser.paragraphs)
