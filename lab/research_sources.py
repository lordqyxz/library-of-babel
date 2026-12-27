"""Conservative source identity and attribution; never fetch source URLs."""
from copy import deepcopy
import re
from urllib.parse import urlsplit

from .research_search import lookup_metadata

_DOI = re.compile(r'10\.\d{4,9}/[-._;()/:a-z0-9]+', re.I)
_ARXIV = re.compile(r'(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s*)(\d{4}\.\d{4,5})(?:v\d+)?', re.I)
_URL = re.compile(r'https?://[^\s<>]+', re.I)
_PLATFORMS = {'arxiv.org', 'doi.org', 'openalex.org', 'europepmc.org', 'ncbi.nlm.nih.gov', 'semanticscholar.org', 'crossref.org', 'researchgate.net', 'nature.com', 'sciencedirect.com', 'springer.com', 'wiley.com', 'ieee.org', 'acm.org', 'frontiersin.org', 'plos.org'}


def _doi(value):
    value = value.strip().rstrip('.,;)]>')
    arxiv = _ARXIV.search(value)
    if arxiv:
        return '10.48550/arxiv.' + arxiv.group(1).lower()
    match = _DOI.search(value)
    if not match:
        return ''
    found = match.group().lower().rstrip('.,;)]>')
    return re.sub(r'(10\.48550/arxiv\.\d{4}\.\d{4,5})v\d+$', r'\1', found)


def _links(item):
    # Only standalone links in the opening lines may supplement an absent URL.
    url = item.get('url') if isinstance(item.get('url'), str) else ''
    opening = []
    text = item.get('text') if isinstance(item.get('text'), str) else ''
    for line in text.splitlines()[:8]:
        line = line.strip()
        if _URL.fullmatch(line):
            opening.append(line)
    return ([url] if url else opening), opening


def _names(value):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(x.strip() for x in value[:50] if isinstance(x, str) and 0 < len(x.strip()) < 300))


def _norm(value):
    return re.sub(r'[^\w]+', '', value.casefold())


def _domain(url):
    try:
        host = (urlsplit(url).hostname or '').lower().removeprefix('www.')
    except ValueError:
        return ''
    if not host or any(host == p or host.endswith('.' + p) for p in _PLATFORMS):
        return ''
    # A site is useful as a common identity, not as independent evidence by itself.
    parts = host.split('.')
    return parts[-2] if len(parts) >= 2 and parts[-2] not in {'co', 'com', 'org', 'ac', 'edu', 'gov'} else ''


def _identity(item):
    links, _ = _links(item)
    ids = {_doi(link) for link in links}
    if isinstance(item.get('doi'), str):
        ids.add(_doi(item['doi']))
    ids.discard('')
    title = _norm(item.get('title', '') if isinstance(item.get('title'), str) else '')
    text = _norm(item.get('text', '') if isinstance(item.get('text'), str) else '')
    authors = {_norm(x) for x in item['authors'] if len(_norm(x)) >= 4}
    institutions = {_norm(x) for x in item['institutions'] if len(_norm(x)) >= 4}
    domains = {_domain(link) for link in links}
    domains.discard('')
    return ids, title, text, authors, institutions, domains


def _duplicate(a, b):
    return bool(a[0] & b[0] or a[1] and a[1] == b[1] or len(a[2]) >= 100 and a[2] == b[2])


def _related(a, b):
    if _duplicate(a, b) or a[3] & b[3] or a[4] & b[4] or a[5] & b[5]:
        return True
    # Recognize a firm's site as the same organization when its domain label
    # appears in a declared institution name. Ignore very short labels.
    return any(len(domain) >= 4 and any(domain in name for name in names)
               for domain, names in [(d, b[4]) for d in a[5]] + [(d, a[4]) for d in b[5]])


def prepare(originals: list[dict], candidates: list[dict]) -> tuple[list[dict], list[dict], list[str]]:
    old = [deepcopy(x) for x in originals if isinstance(x, dict)]
    new = [deepcopy(x) for x in candidates if isinstance(x, dict)]
    for item in old + new:
        item['authors'] = _names(item.get('authors'))
        item['institutions'] = _names(item.get('institutions'))
    # Only opening standalone public DOI/arXiv links may be sent for enrichment.
    pending = []
    for item in old:
        links, _ = _links(item)
        if not item['authors'] or not item['institutions']:
            for link in links:
                try:
                    host = (urlsplit(link).hostname or '').lower()
                except ValueError:
                    continue
                if host in {'doi.org', 'dx.doi.org', 'arxiv.org', 'www.arxiv.org'}:
                    doi = _doi(link)
                    if doi and doi not in pending:
                        pending.append(doi)
    try:
        metadata = lookup_metadata(pending[:5]) if pending else {}
    except (OSError, ValueError, TypeError):
        metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    for item in old:
        links, _ = _links(item)
        for link in links:
            entry = metadata.get(_doi(link), {})
            if not isinstance(entry, dict):
                continue
            if not item['authors']:
                item['authors'] = _names(entry.get('authors'))
            if not item['institutions']:
                item['institutions'] = _names(entry.get('institutions'))
    identities = [_identity(item) for item in old]
    unique = []
    for item in new:
        identity = _identity(item)
        if any(_duplicate(identity, other) for other in identities):
            continue
        unique.append(item)
        identities.append(identity)
    items = old + unique
    parent = list(range(len(items)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(items)):
        for j in range(i):
            if _related(identities[i], identities[j]):
                parent[root(i)] = root(j)
    old_roots = {root(i) for i in range(len(old))}
    # Compare named research teams against identifiable authors or publisher
    # domains. Unknown originals cannot act as the other side of a correction.
    comparable = [i for i in range(len(old)) if any(identities[i][3:])]
    known_origins = bool(old) and len(comparable) == len(old)
    groups = {}
    for i, item in enumerate(items):
        r = root(i)
        if r not in groups:
            groups[r] = '来源组 ' + str(len(groups) + 1)
        item['group'] = groups[r]
        item['independent'] = bool(i >= len(old) and known_origins and item['authors'] and item['institutions'] and r not in old_roots)
        item['comparable'] = i in comparable
    warnings = []
    if any(not x['authors'] or not x['institutions'] for x in items):
        warnings.append('部分署名信息不完整。分组只比较已知作者、机构和发布方，不能证明团队完全独立。')
    if not old:
        warnings.append('没有旧资料可供比较，无法判断新资料是否独立。')
    return old, unique, warnings
