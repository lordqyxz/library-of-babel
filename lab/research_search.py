"""Read-only discovery of public research abstracts from fixed HTTPS APIs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html.parser import HTMLParser
import json
import re
import urllib.error
import urllib.parse
import urllib.request

_TIMEOUT = 5
_MAX_BYTES = 4_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _get_json(url):
    """Retry transient failures once; never follow a redirect."""
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "LibraryOfBabel/1.0", "Accept": "application/json"})
            with _OPENER.open(req, timeout=_TIMEOUT) as response:
                data = response.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                raise ValueError("response too large")
            return json.loads(data)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            if attempt or isinstance(exc, urllib.error.HTTPError) and exc.code not in (429, 500, 502, 503, 504):
                raise


def _date(value):
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (ValueError, TypeError):
        return ""


def _abstract(index):
    if not isinstance(index, dict) or not index:
        return ""
    positions = {}
    for word, offsets in index.items():
        if not isinstance(word, str) or not isinstance(offsets, list):
            return ""
        for offset in offsets:
            if not isinstance(offset, int) or offset < 0 or offset > 20000 or offset in positions:
                return ""
            positions[offset] = word
    if not positions or len(positions) != max(positions) + 1:
        return ""
    return " ".join(positions[i] for i in range(len(positions)))


def _openalex(query):
    params = urllib.parse.urlencode({"search": query, "per-page": 12, "select": "id,doi,title,publication_date,abstract_inverted_index,authorships"})
    data = _get_json("https://api.openalex.org/works?" + params)
    items = []
    for row in data.get("results", []):
        if not isinstance(row, dict):
            continue
        abstract = _abstract(row.get("abstract_inverted_index"))
        title = row.get("title") or ""
        url = row.get("doi") or row.get("id") or ""
        if not isinstance(title, str) or not title or not abstract or not isinstance(url, str) or not url.startswith("https://"):
            continue
        authors, institutions = [], []
        entries = row.get("authorships")
        for entry in entries[:100] if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            author = entry.get("author")
            name = author.get("display_name") if isinstance(author, dict) else None
            if isinstance(name, str) and name and name not in authors:
                authors.append(name)
            affiliations = entry.get("institutions")
            for institution in affiliations[:100] if isinstance(affiliations, list) else []:
                name = institution.get("display_name") if isinstance(institution, dict) else None
                if isinstance(name, str) and name and name not in institutions:
                    institutions.append(name)
        item = {"title": title, "url": url, "published": _date(row.get("publication_date")), "text": abstract,
                "authors": authors, "institutions": institutions, "query": query, "provider": "OpenAlex"}
        if isinstance(row.get("doi"), str) and row["doi"]:
            item["doi"] = row["doi"].removeprefix("https://doi.org/")
        items.append(item)
    return items


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "br", "div", "section"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("p", "div", "section"):
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)


def _europe_pmc(query):
    params = urllib.parse.urlencode({"query": query, "format": "json", "pageSize": 12, "resultType": "core"})
    data = _get_json("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + params)
    items = []
    for row in data.get("resultList", {}).get("result", []):
        if not row.get("abstractText") or not row.get("title") or not row.get("id") or not row.get("source"):
            continue
        parser = _Text()
        parser.feed(row["abstractText"])
        abstract = " ".join("".join(parser.parts).split())
        authors = []
        institutions = []
        for author in (row.get("authorList") or {}).get("author", []):
            name = author.get("fullName")
            if name and name not in authors:
                authors.append(name)
            for affiliation in (author.get("authorAffiliationDetailsList") or {}).get("authorAffiliation", []):
                name = affiliation.get("affiliation")
                if name and name not in institutions:
                    institutions.append(name)
        if row.get("affiliation") and row["affiliation"] not in institutions:
            institutions.append(row["affiliation"])
        doi = row.get("doi") or ""
        url = "https://doi.org/" + urllib.parse.quote(doi, safe="/():;.-_") if doi else "https://europepmc.org/article/" + urllib.parse.quote(row["source"], safe="") + "/" + urllib.parse.quote(row["id"], safe="")
        if abstract:
            item = {"title": row["title"], "url": url, "published": _date(row.get("firstPublicationDate")),
                    "text": abstract, "authors": authors, "institutions": institutions, "query": query, "provider": "Europe PMC"}
            if doi:
                item["doi"] = doi
            items.append(item)
    return items


def _search(query):
    errors = []
    try:
        items = _openalex(query)
        if items:
            return items, errors
        errors.append("OpenAlex 没有可用摘要，已尝试备用来源")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError):
        errors.append("OpenAlex 暂不可用，已尝试备用来源")
    try:
        return _europe_pmc(query), errors
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError):
        errors.append("Europe PMC 暂不可用")
        return [], errors


class _CitationAuthors(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.authors = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag.lower() != "meta" or values.get("name", "").lower() != "citation_author":
            return
        name = (values.get("content") or "").strip()
        if "," in name:
            family, given = name.split(",", 1)
            name = (given.strip() + " " + family.strip()).strip()
        if name and len(name) < 300 and name not in self.authors and len(self.authors) < 100:
            self.authors.append(name)


def _arxiv_authors(identifier):
    req = urllib.request.Request("https://arxiv.org/abs/" + identifier, headers={"User-Agent": "LibraryOfBabel/1.0"})
    with _OPENER.open(req, timeout=_TIMEOUT) as response:
        data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        return []
    parser = _CitationAuthors()
    parser.feed(data.decode("utf-8", errors="replace"))
    return parser.authors


def lookup_metadata(identifiers: list[str]) -> dict[str, dict]:
    """Look up author and institution metadata by DOI, without sending document text."""
    identifiers = [value for value in identifiers[:5] if isinstance(value, str)
                   and len(value) <= 256 and re.fullmatch(r"10\.\d{4,9}/[-._;()/:a-z0-9]+", value)]
    if not identifiers:
        return {}
    # DOI values are filters on a fixed endpoint, never request targets.
    params = urllib.parse.urlencode({"filter": "doi:" + "|".join("https://doi.org/" + doi for doi in identifiers),
                                    "per-page": 5, "select": "doi,authorships"})
    result = {}
    try:
        data = _get_json("https://api.openalex.org/works?" + params)
        rows = data.get("results", []) if isinstance(data, dict) else []
        if not isinstance(rows, list):
            rows = []
        for row in rows[:5]:
            if not isinstance(row, dict) or not isinstance(row.get("doi"), str):
                continue
            doi = row["doi"].casefold().removeprefix("https://doi.org/")
            if doi not in identifiers:
                continue
            authors, institutions = [], []
            entries = row.get("authorships")
            for entry in entries[:100] if isinstance(entries, list) else []:
                if not isinstance(entry, dict):
                    continue
                author = entry.get("author")
                name = author.get("display_name") if isinstance(author, dict) else None
                if isinstance(name, str) and name and name not in authors:
                    authors.append(name)
                affiliations = entry.get("institutions")
                for institution in affiliations[:100] if isinstance(affiliations, list) else []:
                    name = institution.get("display_name") if isinstance(institution, dict) else None
                    if isinstance(name, str) and name and name not in institutions:
                        institutions.append(name)
            result[doi] = {"authors": authors, "institutions": institutions}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        pass
    for doi in identifiers:
        match = re.fullmatch(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", doi)
        if match and not result.get(doi, {}).get("authors"):
            try:
                authors = _arxiv_authors(match.group(1))
                if authors:
                    result.setdefault(doi, {"authors": [], "institutions": []})["authors"] = authors
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
                pass
    return result


def discover(queries: list[str]) -> tuple[list[dict], list[str]]:
    """Search up to four phrases concurrently; return balanced abstracts and notices.

    Fixed providers only. No query or returned data is logged. Notices omit query text.
    """
    phrases = []
    for query in queries[:4]:
        if isinstance(query, str) and query.strip() and len(query) <= 500 and query not in phrases:
            phrases.append(query)
    if not phrases:
        return [], ["未收到有效检索词"]
    with ThreadPoolExecutor(max_workers=len(phrases)) as executor:
        batches = list(executor.map(_search, phrases))
    notices = [f"检索词 {i + 1} · {notice}" for i, (_, errors) in enumerate(batches) for notice in errors]
    results, seen_titles, seen_dois = [], set(), set()
    for index in range(max((len(items) for items, _ in batches), default=0)):
        for items, _ in batches:
            if index >= len(items):
                continue
            item = items[index]
            title = re.sub(r"\W+", "", item["title"].casefold())
            doi = item.get("doi", "").casefold().removeprefix("https://doi.org/")
            if title in seen_titles or doi and doi in seen_dois:
                continue
            seen_titles.add(title)
            if doi:
                seen_dois.add(doi)
            results.append(item)
            if len(results) == 16:
                return results, notices
    return results, notices
