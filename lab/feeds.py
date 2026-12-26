"""按固定白名单并行拉取公开订阅源，只返回带原文地址的短摘要。"""

import re
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from http.client import HTTPException, HTTPSConnection, RemoteDisconnected
from time import monotonic
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

SOURCES = [
    {"id": "ieee_robotics", "name": "IEEE Spectrum Robotics", "lang": "en", "category": "机器人",
     "url": "https://spectrum.ieee.org/feeds/topic/robotics.rss"},
    {"id": "robotics_news", "name": "Robotics & Automation News", "lang": "en", "category": "机器人",
     "url": "https://roboticsandautomationnews.com/feed/"},
    # 周末每日 RSS 可能没有更新，改取官方 Atom 中按首次提交时间排序的最近论文。
    {"id": "arxiv_ro", "name": "arXiv · cs.RO", "lang": "en", "category": "机器人",
     "url": "https://export.arxiv.org/api/query?search_query=cat%3Acs.RO&start=0"
            "&max_results=30&sortBy=submittedDate&sortOrder=descending"},
    {"id": "deepmind", "name": "Google DeepMind", "lang": "en", "category": "前沿研究",
     "url": "https://deepmind.google/blog/rss.xml"},
    {"id": "mit_ai", "name": "MIT News · AI", "lang": "en", "category": "前沿研究",
     "url": "https://news.mit.edu/rss/topic/artificial-intelligence2"},
    {"id": "openai", "name": "OpenAI", "lang": "en", "category": "前沿研究",
     "url": "https://openai.com/news/rss.xml"},
    {"id": "nvidia_cn", "name": "NVIDIA 中文博客", "lang": "zh", "category": "综合科技",
     "url": "https://blogs.nvidia.cn/feed/"},
    {"id": "qbitai", "name": "量子位", "lang": "zh", "category": "综合科技",
     "url": "https://www.qbitai.com/feed"},
    {"id": "ithome", "name": "IT之家", "lang": "zh", "category": "综合科技",
     "url": "https://www.ithome.com/rss/"},
    {"id": "nvidia", "name": "NVIDIA", "lang": "en", "category": "综合科技",
     "url": "https://blogs.nvidia.com/feed/"},
    {"id": "techcrunch", "name": "TechCrunch AI", "lang": "en", "category": "综合科技",
     "url": "https://techcrunch.com/category/artificial-intelligence/feed/"},
    {"id": "chinanews", "name": "中国新闻网·财经", "lang": "zh", "category": "财经",
     "url": "https://www.chinanews.com.cn/rss/finance.xml"},
    {"id": "bbc", "name": "BBC Business", "lang": "en", "category": "财经",
     "url": "https://feeds.bbci.co.uk/news/business/rss.xml"},
]
_KNOWN = {item["id"]: item.copy() for item in SOURCES}
_BEIJING = timezone(timedelta(hours=8))
_MAX_BYTES = 2 * 1024 * 1024
_MAX_ITEMS = 30
_TIMEOUT = 8
_QBITAI_PAGE_BUDGET = 16
_QBITAI_LIMIT = 40
_PROMO = re.compile(
    r"领券|优惠券|折后|到手价|国补价|京东自营|拼多多百亿补贴|限时免费|"
    r"报名开启|点击报名|直播预告|^(?:广告|活动招募|Sponsored\b|Advertisement\b)",
    re.I,
)


def _download(feed: str) -> bytes:
    """对单源的瞬时连接错误最多重试一次，其他错误直接返回。"""
    for attempt in range(2):
        try:
            return _download_once(feed)
        except (TimeoutError, ConnectionResetError, RemoteDisconnected):
            if attempt:
                raise


def _download_once(feed: str, *, page: int | None = None, deadline: float | None = None) -> bytes:
    # HTTPSConnection 不会自动重定向。仅请求内置地址，不跟随文章链接。
    if page is not None and (feed != "qbitai" or type(page) is not int or page not in range(2, 6)):
        raise ValueError("订阅分页无效")
    target = urlsplit(_KNOWN[feed]["url"])
    remaining_budget = _TIMEOUT if deadline is None else min(_TIMEOUT, deadline - monotonic())
    if remaining_budget <= 0:
        raise TimeoutError
    conn = HTTPSConnection(target.netloc, timeout=remaining_budget)
    deadline = monotonic() + remaining_budget
    try:
        def remaining(response=None):
            seconds = deadline - monotonic()
            if seconds <= 0:
                raise TimeoutError
            sock = conn.sock
            if sock is None and response is not None:
                sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
            if sock is not None:
                sock.settimeout(seconds)

        path = target.path + (f"?paged={page}" if page is not None else ("?" + target.query if target.query else ""))
        conn.request("GET", path, headers={
            "User-Agent": "Mozilla/5.0 (compatible; NewsLab/1.0; +https://localhost)",
            "Accept": "application/atom+xml,application/rss+xml,application/xml;q=0.9,*/*;q=0.5",
        })
        remaining()
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"订阅源返回 HTTP {response.status}")
        data = bytearray()
        while len(data) <= _MAX_BYTES:
            remaining(response)
            block = response.read1(min(65536, _MAX_BYTES + 1 - len(data)))
            if not block:
                # DeepMind 即使未请求压缩也可能返回 gzip。压缩前后各自限长。
                if data.startswith(b"\x1f\x8b"):
                    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
                    data = inflater.decompress(data, max_length=_MAX_BYTES + 1)
                    if len(data) > _MAX_BYTES:
                        break
                    if not inflater.eof:
                        raise ValueError("订阅源压缩数据不完整")
                return bytes(data)
            data.extend(block)
        raise ValueError("订阅源响应超过 2 MiB")
    finally:
        conn.close()


def _plain(raw: str, limit: int) -> str:
    text = unescape(raw[:8192])
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]{1,2048}>", " ", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _field(node: ET.Element, *names: str) -> str:
    for name in names:
        element = node.find("{*}" + name)
        if element is not None:
            text = "".join(element.itertext()).strip()
            if text:
                return text
    return ""


def _summary(node: ET.Element, source: dict) -> str:
    limit = 350 if source["lang"] == "en" else 200
    for field in ("description", "summary", "encoded", "content", "abstract"):
        text = _plain(_field(node, field), limit + 160)
        if source["id"] == "arxiv_ro":
            text = re.sub(
                r"^arXiv:\s*\S+\s*(?:Announce Type:\s*[\w-]+\s*)?", "", text, flags=re.I
            )
            text = re.sub(r"^Abstract:\s*", "", text, flags=re.I)
        if text and text.lower() not in {"read more", "continue reading", "点击查看原文>"}:
            return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
    return ""


def _link(node: ET.Element) -> str:
    for link in node.findall("{*}link"):
        if link.get("rel", "alternate") != "alternate":
            continue
        url = (link.get("href") or link.text or "").strip()
        if len(url) > 2048 or re.search(r'[\s\x00-\x1f\x7f<>"\\]', url):
            continue
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
            if (parts.scheme in {"http", "https"} and parts.username is None
                    and parts.port != 0 and "." in host
                    and all(re.fullmatch(r"(?!-)[\w-]{1,63}(?<!-)", p)
                            for p in host.split("."))):
                return url
        except ValueError:
            continue
    return ""


def _published(raw: str) -> str:
    try:
        try:
            date = datetime.fromisoformat(raw)
        except ValueError:
            date = parsedate_to_datetime(raw)
        if date.tzinfo is not None:
            return date.astimezone(_BEIJING).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, IndexError):
        pass
    return ""


def _parse(feed: str, data: bytes) -> list[dict]:
    if len(data) > _MAX_BYTES or b"\0" in data or re.search(rb"<!DOCTYPE|<!ENTITY", data, re.I):
        raise ValueError("不支持此订阅源的大小或 XML 格式")
    source = _KNOWN[feed]
    root = ET.fromstring(data)
    nodes = root.findall("{*}channel/{*}item") or root.findall("{*}entry")
    rows = {}
    for node in nodes[:200]:
        title = _plain(_field(node, "title"), 180)
        if not title or _PROMO.search(title):
            continue
        url = _link(node)
        published = _published(_field(node, "pubDate", "published", "updated", "date"))
        if not url or not published or url in rows:
            continue
        rows[url] = {
            "title": title,
            "summary": _summary(node, source),
            "url": url,
            "source": source["name"],
            "lang": source["lang"],
            "published": published,
            "feed": feed,
        }
    return sorted(rows.values(), key=lambda row: row["published"], reverse=True)[:_MAX_ITEMS]


def _qbitai_page(page: int, deadline: float) -> bytes:
    for attempt in range(2):
        try:
            return _download_once("qbitai", page=page, deadline=deadline)
        except (TimeoutError, ConnectionResetError, RemoteDisconnected):
            if attempt:
                raise


def _count_entries(data: bytes) -> int:
    root = ET.fromstring(data)
    return len(root.findall("{*}channel/{*}item") or root.findall("{*}entry"))


def _qbitai_more(first: bytes, rows: list[dict]) -> tuple[list[dict], str]:
    if _count_entries(first) != 10:
        return rows, ""
    deadline = monotonic() + _QBITAI_PAGE_BUDGET
    cutoff = datetime.now(_BEIJING).date() - timedelta(days=29)
    found = {row["url"]: row for row in rows}
    if rows and all(datetime.fromisoformat(row["published"]).date() < cutoff for row in rows):
        return rows, ""
    for page in range(2, 6):
        if len(found) >= _QBITAI_LIMIT:
            break
        try:
            data = _qbitai_page(page, deadline)
            batch = _parse("qbitai", data)
            count = _count_entries(data)
        except (TimeoutError, HTTPException, OSError, ET.ParseError, LookupError, UnicodeError, zlib.error, ValueError) as exc:
            if isinstance(exc, TimeoutError):
                detail = "连接或读取超时"
            elif isinstance(exc, (HTTPException, OSError)):
                detail = "无法连接订阅源"
            elif isinstance(exc, ValueError):
                detail = str(exc)
            else:
                detail = "订阅源格式无法解析"
            return (sorted(found.values(), key=lambda row: row["published"], reverse=True),
                    f"订阅仅部分更新，第 {page} 页：{detail}。")
        old = len(found)
        all_older = bool(batch) and all(datetime.fromisoformat(row["published"]).date() < cutoff for row in batch)
        for row in batch:
            if datetime.fromisoformat(row["published"]).date() < cutoff:
                continue
            found.setdefault(row["url"], row)
            if len(found) >= _QBITAI_LIMIT:
                break
        if count < 10 or len(found) == old or all_older:
            break
    return sorted(found.values(), key=lambda row: row["published"], reverse=True), ""


def _fetch_one(feed: str) -> tuple[list[dict], str]:
    try:
        data = _download(feed)
        rows = _parse(feed, data)
        if feed == "qbitai":
            rows, warning = _qbitai_more(data, rows)
            if warning:
                return rows, warning
        return rows, "" if rows else "没有可用的带日期新闻"
    except TimeoutError:
        return [], "连接或读取超时"
    except (HTTPException, OSError):
        return [], "无法连接订阅源，请检查网络后重试"
    except (ET.ParseError, LookupError, UnicodeError, zlib.error):
        return [], "订阅源格式无法解析"
    except ValueError as exc:
        return [], str(exc)


def fetch_feeds(ids: list[str] | None = None) -> dict:
    """获取选定来源的新闻。None 表示全部，空列表不联网，错误按来源独立返回。"""
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
        raise ValueError("请传入订阅源 ID 列表。")
    requested = list(_KNOWN) if ids is None else list(dict.fromkeys(ids))
    selected = [feed for feed in requested if feed in _KNOWN]
    errors = [{"id": i, "error": "未知订阅源"} for i in requested if i not in _KNOWN]
    counts = {feed: 0 for feed in requested}
    articles = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for feed, (rows, error) in zip(selected, pool.map(_fetch_one, selected)):
            if error:
                errors.append({"id": feed, "error": error})
            counts[feed] = len(rows)
            articles.extend(rows)
    articles.sort(key=lambda row: row["published"], reverse=True)
    return {"articles": articles, "errors": errors, "counts": counts}
