"""Local, read-only aggregation of the existing topic views."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_ARXIV_URL = re.compile(r'^/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?$', re.I)
_ARXIV_FILE = re.compile(r'^(\d{4}\.\d{4,5})(?:v\d+)?\.pdf$', re.I)
_ARXIV_STAMP = re.compile(r'(?im)^\s*arxiv\s*:\s*(\d{4}\.\d{4,5})v\d+\s*\[[a-z.-]+\]\s*\d{1,2}\s+[a-z]{3,9}\s+\d{4}\s*$', re.I)
_DOI = re.compile(r'^10\.\d{4,9}/[-._;()/:a-z0-9]+$', re.I)


def _url(value):
    try:
        u = urlsplit(value)
        if u.scheme not in ('http', 'https') or not u.hostname:
            return ''
        query = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                 if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
        return urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip('/'), urlencode(sorted(query)), ''))
    except ValueError:
        return ''


def _identifiers(row, material=False):
    """Only explicit arXiv references and canonical identifier URLs/files count."""
    url = row.get('url', '')
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or '').casefold()
    except ValueError:
        host, parsed = '', urlsplit('')
    arxiv = set()
    if host in ('arxiv.org', 'www.arxiv.org', 'export.arxiv.org'):
        match = _ARXIV_URL.fullmatch(parsed.path)
        if match:
            arxiv.add(match.group(1))
    title = row.get('title', '').strip()
    filename = _ARXIV_FILE.fullmatch(title) if material else None
    if filename:
        arxiv.add(filename.group(1))
    # Only paper metadata identifies the material. News text and headlines can
    # cite a paper without being about that paper.
    pages = row.get('pages', []) if material else []
    if pages and row.get('kind') == 'file':
        page = pages[0].get('text', '')
        for edge in (page[:600], page[-600:]):
            arxiv.update(m.group(1) for m in _ARXIV_STAMP.finditer(edge))
    doi = set()
    if host in ('doi.org', 'dx.doi.org'):
        value = parsed.path.lstrip('/').rstrip('.,;:)').casefold()
        if _DOI.fullmatch(value):
            doi.add(value)
    return {'arxiv': arxiv, 'doi': doi}


def _nvidia_key(row):
    try:
        url = urlsplit(row.get('url', ''))
        if (url.hostname or '').casefold() not in ('blogs.nvidia.com', 'blogs.nvidia.cn'):
            return None
        if any(not key.casefold().startswith('utm_') for key, _ in parse_qsl(url.query, keep_blank_values=True)):
            return None
        match = re.fullmatch(r'/blog/([a-z0-9]+(?:-[a-z0-9]+){2,})/?', url.path, re.I)
        published = row.get('published', '')[:10]
        if not match or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', published):
            return None
        return match.group(1).casefold() + ':' + published
    except ValueError:
        return None


def _identities(row, material=False):
    result = []
    url = _url(row.get('url', ''))
    if url:
        result.append(('url', url, '规范来源链接相同'))
    normalized = ''.join(c for c in row.get('title', '').casefold() if c.isalnum())
    if len(normalized) >= 32:
        result.append(('title', normalized, '规范化后的长标题相同'))
    bilingual = _nvidia_key(row)
    if bilingual:
        result.append(('nvidia', bilingual, '同一发布方的不同语言版本线索'))
    ids = _identifiers(row, material)
    for typ, reason in (('arxiv', 'arXiv 文号相同（版本可能不同）'), ('doi', 'DOI 相同')):
        if len(ids[typ]) == 1:
            result.append((typ, next(iter(ids[typ])), reason))
    return result


def _timestamp(row):
    value = row.get('published') or row.get('updated') or ''
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            # Date-only and legacy naive values are local Beijing time.
            from datetime import timedelta
            parsed = parsed.replace(tzinfo=timezone(timedelta(hours=8)))
        return parsed.timestamp()
    except (ValueError, TypeError, OverflowError):
        return 0


def build(workspace):
    topics = workspace.topics
    snapshot = workspace.store.stream_snapshot()
    active, archived = snapshot['active'], snapshot['archived']
    snapshot['articles'] = topics.news.ledger.articles()
    catalog = {'items': active, 'archived': archived, 'edges': snapshot['edges']}
    states = {item['id']: item for item in active + archived}
    unfollowed = topics.unfollowed()
    stopped = {row['id'] for row in unfollowed}
    views, failed, candidates = [], [], {}
    active_ids = {i['id'] for i in active}
    for topic in topics.all(index=True)['topics']:
        if topic['id'] in stopped:
            continue
        try:
            view = topics.view(topic['id'], with_baselines=False, snapshot=snapshot)
            memories = workspace.memories.list(topic['id'], view['materials'], view['topic']['asOf'], compute_pending=False, states=states)
            with closing(topics._connect()) as db:
                linked = [row[0] for row in db.execute('SELECT item FROM topic_materials WHERE topic=?', (topic['id'],))
                          if row[0] in active_ids]
            views.append({'topic': view['topic'], 'candidates': view['candidates'], 'dismissed': view['dismissed'],
                          'materialIds': [row['item']['id'] for row in view['materials']],
                          'linkedIds': linked, 'memories': memories})
            candidates.update({row['id']: row for row in view['candidates']})
        except (ValueError, OSError, RuntimeError, sqlite3.Error):
            failed.append({'id': topic['id'], 'name': topic['name']})
    rows = [('item', snapshot['details'][item['id']]) for item in active if item['kind'] in ('news', 'file')]
    rows += [('candidate', item) for item in candidates.values()]
    parent = list(range(len(rows)))
    reasons = [set() for _ in rows]
    keys = {}
    signatures = [_identifiers(row, kind == 'item') for kind, row in rows]

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (kind, row) in enumerate(rows):
        for typ, value, reason in _identities(row, kind == 'item'):
            key = (typ, value)
            if key in keys:
                if typ == 'nvidia':
                    first_host = urlsplit(rows[keys[key]][1].get('url', '')).hostname
                    current_host = urlsplit(row.get('url', '')).hostname
                    if first_host == current_host:
                        continue
                a, b = root(i), root(keys[key])
                if a != b:
                    # Never join conflicting explicit identifiers, including
                    # indirectly through a shared title or a third source.
                    if any(len(signatures[a][typ]) > 1 or len(signatures[b][typ]) > 1
                           or (signatures[a][typ] and signatures[b][typ]
                               and signatures[a][typ] != signatures[b][typ])
                           for typ in ('arxiv', 'doi')):
                        continue
                    parent[a] = b
                    for typ in ('arxiv', 'doi'):
                        signatures[b][typ].update(signatures[a][typ])
                    reasons[b].update(reasons[a])
                reasons[root(b)].add(reason)
            else:
                keys[key] = i
    grouped = {}
    for i, (kind, row) in enumerate(rows):
        grouped.setdefault(root(i), []).append((kind, row))
    groups = []
    for index, members in grouped.items():
        members.sort(key=lambda x: (_timestamp(x[1]), x[1]['id']), reverse=True)
        groups.append({'id': min(kind + ':' + row['id'] for kind, row in members),
                       'members': [{'kind': kind, 'id': row['id']} for kind, row in members],
                       'reasons': sorted(reasons[root(index)]),
                       '_sort': _timestamp(members[0][1])})
    groups.sort(key=lambda g: (g['_sort'], g['id']), reverse=True)
    for group in groups:
        del group['_sort']
    return {'catalog': catalog, 'views': views, 'groups': groups, 'failed': failed, 'unfollowed': unfollowed}
