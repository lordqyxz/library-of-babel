"""Read-only arXiv search and version-preserving PDF extraction for open research."""

from datetime import date
from http.client import HTTPException
from io import BytesIO
from itertools import islice
import re
from threading import Lock
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from pypdf import PdfReader


_ATOM = "{http://www.w3.org/2005/Atom}"
_ABS = "https://arxiv.org/abs/"
_MONTH = r"[0-9]{2}(?:0[1-9]|1[0-2])"
_ID = re.compile(
    rf"(?:{_MONTH}\.[0-9]{{4,5}}|[a-z][a-z0-9-]{{0,31}}(?:\.[A-Za-z]{{2,8}})?/{_MONTH}[0-9]{{3}})"
    r"(?:v[1-9][0-9]{0,3})?"
)
_MAX_PDF = 20 * 1024 * 1024
_MAX_PAGE_CHARS = 20_000
_QUEUE_TIMEOUT = 30
_RATE_TIMEOUT = 30
_lock = Lock()
_next_request = 0.0


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = build_opener(_NoRedirect)


def _download(url: str, accept: str, limit: int) -> bytes:
    """One connection at a time, at least three seconds between request starts."""
    global _next_request
    if not _lock.acquire(timeout=_QUEUE_TIMEOUT):
        raise RuntimeError("arXiv 请求繁忙，请稍后重试。")
    try:
        delay = _next_request - time.monotonic()
        if delay > _RATE_TIMEOUT:
            raise RuntimeError("arXiv 正在限流，请稍后重试。")
        if delay > 0:
            time.sleep(delay)
        timeout = 25 if accept == "application/pdf" else 10
        deadline = time.monotonic() + timeout
        headers = {"User-Agent": "LibraryOfBabel/1.0", "Accept": accept}
        _next_request = time.monotonic() + 3
        with _opener.open(Request(url, headers=headers), timeout=timeout) as response:
            buf = bytearray()
            while len(buf) <= limit:
                if time.monotonic() > deadline:
                    raise RuntimeError("arXiv 请求超时。")
                block = response.read1(min(65536, limit + 1 - len(buf)))
                if not block:
                    break
                buf.extend(block)
            data = bytes(buf)
        if len(data) > limit:
            raise RuntimeError("arXiv 返回的文件超过大小限制。")
        return data
    except HTTPError as exc:
        with exc:
            if exc.code == 429:
                delay = exc.headers.get("Retry-After", "")
                seconds = int(delay) if re.fullmatch(r"[0-9]{1,9}", delay) else 60
                _next_request = time.monotonic() + max(3, seconds)
            raise RuntimeError(f"arXiv 请求失败（HTTP {exc.code}）。") from None
    except (OSError, HTTPException):
        raise RuntimeError("arXiv 暂时无法连接或请求超时。") from None
    finally:
        _lock.release()


def search(query: str) -> list[dict]:
    """Return up to eight complete Atom abstracts in relevance order."""
    if not isinstance(query, str) or len(query) > 500:
        raise ValueError("请提供不超过 500 个字符的检索词。")
    terms = re.findall(r"[^\W_]+(?:[.-][^\W_]+)*", query)
    if not terms:
        raise ValueError("请提供检索词。")
    return _search(" AND ".join("all:" + term for term in terms))


def _title_words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def titles(query: str) -> list[dict]:
    """Search a plain title phrase; never accept an arXiv query expression."""
    if (not isinstance(query, str) or len(query) > 120
            or not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?:\s+[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)*", query.strip())
            or any(w.upper() in {"AND", "OR", "NOT"} for w in query.split())):
        raise ValueError("请输入简短的标题词组，不要使用查询语法或网址。")
    phrase = " ".join(query.strip().split())
    return _search('ti:"' + phrase + '"', title_phrase=phrase)


def _search(expression, title_phrase=None):
    params = {"search_query": expression, "start": 0, "max_results": 8}
    data = _download("https://export.arxiv.org/api/query?" + urlencode(params), "application/atom+xml", 1_000_000)
    try:
        feed = ElementTree.fromstring(data)
    except (ElementTree.ParseError, LookupError, ValueError):
        raise RuntimeError("arXiv 返回的检索结果无法解析。") from None
    if feed.tag != _ATOM + "feed":
        raise RuntimeError("arXiv 未返回有效的检索结果。")

    results, seen = [], set()
    entries = feed.findall(_ATOM + "entry")
    for entry in entries:
        # Atom uses HTTP links. Retain only a checked identifier, never follow a feed URL.
        source = entry.findtext(_ATOM + "id", "").strip()
        identifier = re.sub(r"^https?://arxiv\.org/abs/", "", source)
        title = " ".join(entry.findtext(_ATOM + "title", "").split())
        abstract = entry.findtext(_ATOM + "summary", "").strip()
        if not _ID.fullmatch(identifier) or identifier in seen or not title or not abstract:
            continue
        try:
            published = date.fromisoformat(entry.findtext(_ATOM + "published", "")[:10]).isoformat()
        except ValueError:
            published = ""
        if title_phrase is not None:
            words, wanted = _title_words(title), _title_words(title_phrase)
            if not any(words[i:i + len(wanted)] == wanted for i in range(len(words) - len(wanted) + 1)):
                continue
        results.append({
            "title": title, "url": _ABS + identifier, "published": published,
            "text": abstract, "provider": "arXiv",
        })
        seen.add(identifier)
        if len(results) == 8:
            break
    if entries and not results and title_phrase is None:
        raise RuntimeError("arXiv 未返回可核对的论文摘要。")
    return results


def pages(url: str) -> list[str]:
    """Extract the first 24 pages, preserving blank page positions and PDF text."""
    if not isinstance(url, str) or not url.startswith(_ABS) or not _ID.fullmatch(url[len(_ABS):]):
        raise ValueError("请使用 arXiv 官方论文摘要地址。")
    data = _download("https://arxiv.org/pdf/" + url[len(_ABS):], "application/pdf", _MAX_PDF)
    if not data.startswith(b"%PDF-"):
        raise RuntimeError("arXiv 未返回 PDF 文件。")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        result = [(page.extract_text() or "")[:_MAX_PAGE_CHARS] for page in islice(reader.pages, 24)]
    except Exception:
        raise RuntimeError("arXiv 论文 PDF 无法读取。") from None
    identifier = url[len(_ABS):]
    requested = re.fullmatch(r"(.+?)(v[1-9][0-9]{0,3})", identifier)
    if requested and result:
        # A reference embedded in the first page is not the PDF's version stamp.
        stamps = re.findall(r"(?im)^\s*arxiv\s*:\s*(" + _ID.pattern + r")\s*\[[^\]\n]{1,32}\]", result[0])
        versions = [stamp.casefold() for stamp in stamps if re.search(r"v\d+$", stamp, re.I)]
        if versions and identifier.casefold() not in versions:
            raise RuntimeError("arXiv PDF 版本与请求不一致。")
    return result
