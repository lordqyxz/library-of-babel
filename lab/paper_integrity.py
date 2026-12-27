"""Check a paper identifier against public metadata. Never fetch a supplied URL."""

from __future__ import annotations

import html
import json
import re
import threading
import time
import unicodedata
from difflib import SequenceMatcher
from http.client import HTTPException
from urllib.parse import quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree


_DOI = re.compile(r"10\.[0-9]{4,9}/[a-z0-9._;()/+:~-]{1,200}", re.ASCII)
_ARXIV = re.compile(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z][a-z.-]{0,30}/[0-9]{7})(?:v[1-9][0-9]{0,3})?")
_CROSSREF = "https://api.crossref.org/works/"
_OPENALEX = "https://api.openalex.org/works/https://doi.org/"
_EXPORT = "https://export.arxiv.org/api/query?id_list="
_MAX_BYTES = 512 * 1024
_ARXIV_LOCK = threading.Lock()
_next_arxiv = 0.0


def _identifier(value: str) -> tuple[str, str]:
    if not isinstance(value, str) or len(value) > 2048:
        return "", ""
    raw = re.sub(r"^(doi|arxiv): *", r"\1:", value.strip().lower())
    if re.search(r"[\x00-\x20\\]", raw):
        return "", ""
    if raw.startswith(("https://", "http://")):
        try:
            parts = urlsplit(raw)
        except ValueError:
            return "", ""
        path = unquote(parts.path[1:]).lower()
        if parts.netloc in ("arxiv.org", "www.arxiv.org", "export.arxiv.org"):
            match = re.fullmatch(r"(?:abs|pdf|html)/(.+?)(?:\.pdf)?", path)
            if match and _ARXIV.fullmatch(match[1]):
                return "arxiv", match[1]
            return "", ""
        if parts.netloc not in ("doi.org", "dx.doi.org", "www.doi.org") or not path.startswith("10."):
            return "", ""
        raw = path
    elif raw.startswith("doi:10."):
        raw = raw.removeprefix("doi:")
    elif raw.startswith("arxiv:"):
        raw = raw.removeprefix("arxiv:")
        return ("arxiv", raw) if _ARXIV.fullmatch(raw) else ("", "")
    if raw.startswith("10.48550/arxiv."):
        raw = raw.removeprefix("10.48550/arxiv.")
        return ("arxiv", raw) if _ARXIV.fullmatch(raw) else ("", "")
    if _ARXIV.fullmatch(raw):
        return "arxiv", raw
    if _DOI.fullmatch(raw) and not any(p in ("", ".", "..") for p in raw.split("/")):
        return "doi", raw
    return "", ""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _read(endpoint: str) -> bytes:
    if not endpoint.startswith((_CROSSREF, _OPENALEX, _EXPORT)):
        raise ValueError("不支持的核查来源")
    request = Request(endpoint, headers={"User-Agent": "Library-of-Babel/1.0"})
    with build_opener(_NoRedirect()).open(request, timeout=4) as response:
        data = response.read(_MAX_BYTES + 1)
        if response.status != 200 or len(data) > _MAX_BYTES:
            raise ValueError("未取得完整记录")
        return data


def _json(endpoint: str) -> dict:
    try:
        data = json.loads(_read(endpoint))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError, HTTPException, RecursionError):
        return {}


def _title(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", value)).split())


def _result(status: str, label: str, reason: str, links: list[str], registered: str = "") -> dict:
    return {"status": status, "label": label, "reason": reason,
            "links": links, "registeredTitle": registered}


def _unknown(links: list[str], registered: str = "") -> dict:
    return _result("unknown", "暂未核实", "未取得可核对的完整记录，请打开来源核实或稍后重试。", links, registered)


def _compare(title: str, registered: str, links: list[str], source: str) -> dict:
    def normalize(text: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())

    a, b = normalize(title), normalize(registered)
    if not a or not b:
        return _unknown(links, registered)
    ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
    if a == b or (ratio >= 0.92 and re.findall(r"\d+", a) == re.findall(r"\d+", b)):
        return _result("matched", "题名相符", f"题名与 {source} 记录相符。仅核对了书目信息，研究结论仍需查证。", links, registered)
    # Short forms, translations and changed subtitles need human review.
    def scripts(text: str) -> set[str]:
        return {unicodedata.name(c, "").split(" ")[0] for c in text if c.isalpha()}

    if ratio < 0.5 and min(len(a), len(b)) >= 8 and a not in b and b not in a and scripts(a) & scripts(b):
        return _result("mismatch", "题名不符", f"题名与 {source} 登记的题名差异较大，请核对标识符、译名和版本。", links, registered)
    return _result("unknown", "题名待核对", "题名存在差异，可能涉及译名、缩写或版本变更，请查看原始记录。", links, registered)


def _arxiv(title: str, identifier: str) -> dict:
    global _next_arxiv
    links = ["https://arxiv.org/abs/" + identifier]
    try:
        # The legacy API permits a single connection and one request per 3 s.
        if not _ARXIV_LOCK.acquire(timeout=4):
            return _unknown(links)
        try:
            time.sleep(max(0.0, _next_arxiv - time.monotonic()))
            _next_arxiv = time.monotonic() + 3.0
            raw = _read(_EXPORT + identifier).decode("utf-8")
        finally:
            _ARXIV_LOCK.release()
        if "<!DOCTYPE" in raw:
            return _unknown(links)
        entries = ElementTree.fromstring(raw).findall("{http://www.w3.org/2005/Atom}entry")
    except (OSError, ValueError, HTTPException, ElementTree.ParseError):
        return _unknown(links)
    if len(entries) != 1:
        return _unknown(links)
    entry = entries[0]
    kind, actual = _identifier(entry.findtext("{http://www.w3.org/2005/Atom}id", ""))
    if kind != "arxiv" or (actual != identifier and re.sub(r"v\d+$", "", actual) != identifier):
        return _unknown(links)
    registered = _title(entry.findtext("{http://www.w3.org/2005/Atom}title", ""))
    links = ["https://arxiv.org/abs/" + actual]
    comment = entry.findtext("{http://arxiv.org/schemas/atom}comment", "")
    if re.match(r"\s*(?:this (?:paper|article|submission|preprint) (?:has been|was|is) )?withdrawn\b", comment, re.I):
        return _result("notice", "预印本撤回提示", "arXiv 作者备注提到撤回，请核对该版本的说明及后续修订。", links, registered)
    return _compare(title, registered, links, "arXiv")


def _updates(rows: object) -> tuple[list[dict], bool]:
    """Keep explicit update signals even when a sibling field is incomplete."""
    if not isinstance(rows, list):
        return [], False
    valid = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("type"), str) and row["type"].strip():
            valid.append({"type": row["type"].strip().lower(), "DOI": row.get("DOI")})
    return valid, len(valid) == len(rows)


def _related_links(identifier: str, rows: list[dict]) -> list[str]:
    for update in sorted(rows, key=lambda u: u["type"] != "retraction"):
        kind, related = _identifier(update.get("DOI"))
        if kind == "doi" and related != identifier:
            return ["https://doi.org/" + quote(related, safe="/()")]
    return []


def _doi(title: str, identifier: str) -> dict:
    path = quote(identifier, safe="/()")
    crossref = _CROSSREF + path
    openalex = _OPENALEX + path + "?select=doi,title,type,is_retracted"
    links = [crossref, openalex]
    record = _json(crossref).get("message")
    if not isinstance(record, dict) or _identifier(record.get("DOI")) != ("doi", identifier):
        record = {}
    titles = record.get("title")
    registered = _title(titles[0]) if isinstance(titles, list) and titles else ""
    alex = _json(openalex)
    if _identifier(alex.get("doi")) != ("doi", identifier):
        alex = {}
    other = _title(alex.get("title"))
    display = registered or other

    # Crossref: update-to belongs to the notice. Only updated-by points from
    # the original to a notice.
    outgoing, outgoing_ok = _updates(record.get("update-to", []))
    updates, updates_ok = _updates(record.get("updated-by", []))
    if (outgoing or alex.get("type") in ("retraction", "erratum")
            or re.match(r"^(?:retraction(?: notice| note)?|correction|corrigendum|erratum)(?:\s+(?:of|to|for)\b|\s*[:–—-])", display, re.I)):
        links = _related_links(identifier, outgoing) + links
        return _result("notice", "更新通知", "此 DOI 指向通知本身，请跳转到通知所列的原文核查其状态。", links, display)
    restorations = [u for u in updates if u["type"] in ("reinstatement", "reinstated")]
    if restorations:
        links = _related_links(identifier, restorations) + links
        return _result("notice", "有恢复记录", "Crossref 记录了恢复通知，请核对出版方的最新说明。", links, display)
    retractions = [u for u in updates if u["type"] == "retraction"]
    if retractions or alex.get("is_retracted") is True:
        links = _related_links(identifier, retractions) + links
        source = "Crossref" if retractions else "OpenAlex"
        return _result("retracted", "有撤稿记录", f"{source} 将该 DOI 标记为已撤稿，请核对原文及撤稿原因。", links, display)
    if updates:
        links = _related_links(identifier, updates) + links
        kinds = {u["type"] for u in updates}
        label = "有更正记录" if kinds & {"correction", "corrigendum", "erratum"} else "有更新记录"
        return _result("notice", label, "Crossref 列出了该 DOI 的更新通知，请核对受影响的内容。", links, display)
    if any(re.match(r"^(?:retracted|withdrawn)\s*[:–—-]", t, re.I) for t in (registered, other)):
        return _result("notice", "题名含撤回标注", "登记题名含有撤回标注，请核对出版方的正式通知。", links, display)
    if registered and other and _compare(registered, other, links, "OpenAlex")["status"] != "matched":
        return _result("notice", "登记题名待核对",
                       "Crossref 与 OpenAlex 的登记题名不一致，请核对 DOI、译名和原文版本。", links, display)
    if not registered or not other or not outgoing_ok or not updates_ok or alex.get("is_retracted") is not False:
        return _unknown(links, display)
    result = _compare(title, registered, links, "Crossref")
    if result["status"] == "mismatch" and _compare(title, other, links, "OpenAlex")["status"] != "mismatch":
        return _unknown(links, display)
    return result


def check(title: str, url: str) -> dict:
    """Only an identifier leaves the machine. No persistent writes or cached failures."""
    kind, identifier = _identifier(url)
    if kind == "arxiv":
        return _arxiv(_title(title), identifier)
    if kind == "doi":
        return _doi(_title(title), identifier)
    return _result("unknown", "暂未核实", "缺少可识别的 DOI 或 arXiv 编号，请查看原始出处。", [])


def inspect_paper(data):
    """Explicit user request to query metadata. Never send the local title to a registry."""
    title = data.get("title")
    value = data.get("identifier")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 2048:
        raise ValueError("请核对论文题名。")
    if not _identifier(value)[0]:
        raise ValueError("请输入有效的 DOI 或 arXiv 编号。")
    return {"integrity": check(title.strip(), value), "_summary": "已查询论文登记信息。"}
