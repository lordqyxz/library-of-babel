"""Persistent, version-bound question and review sessions."""
import copy
import json
import re
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit


def _now():
    return datetime.now(timezone.utc).isoformat()


def _same_changes(left, right):
    """Compare frozen review scopes while allowing the added display date."""
    def normalized(changes):
        if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
            return None
        return [{k: v for k, v in c.items() if k != 'published'} for c in changes]
    first, second = normalized(left), normalized(right)
    return first is not None and second is not None and first == second


def _terms(text):
    """Keep exact identifiers, numbered entities and overlapping proper names."""
    # Bound work on imported text, including a single enormous unbroken token.
    text = text[:200_000]
    terms = set()
    # Retain only high-specificity mixed-case identifiers as whole tokens.
    # Bounds prevent prefixes, suffixes and fragments of longer identifiers.
    for match in re.finditer(r'(?<![a-zA-Z0-9_-])(?:[A-Za-z]{2,32}-){1,4}[A-Za-z]{2,32}(?![a-zA-Z0-9_-])', text):
        token = match.group()
        parts = token.split('-')
        if (len(token.replace('-', '')) >= 8 and all(p[0].isupper() for p in parts)
                and any(not p.isupper() and not p.istitle() for p in parts)):
            terms.add('id:' + token.casefold())
            if len(terms) >= 8192:
                return terms
    for match in re.finditer(r'(?i)\b(?=[a-z0-9-]*[a-z])(?=[a-z0-9-]*[0-9])[a-z0-9][a-z0-9-]{3,}\b', text):
        terms.add('id:' + match.group().casefold())
        if len(terms) >= 8192:
            return terms
    for match in re.finditer(r'\b([A-Z][a-z]{2,}|[A-Z]{2,})\s+([0-9]{1,4}|[IVXLCDM]{1,6})\b(?![.,]\d)', text):
        name, number = match.groups()
        if number.isdigit() and 1900 <= int(number) <= 2099:
            continue
        terms.add('id:' + name.casefold() + ' ' + number.casefold())
        if len(terms) >= 8192:
            return terms
    for match in re.finditer(r'\b[A-Z][a-z]{2,}(?:[ -]+[A-Z][a-z]{2,}){2,}\b', text):
        if re.match(r'\s+(?:[0-9]{1,4}|[IVXLCDM]{1,6})\b', text[match.end():]):
            continue
        words = re.split(r'[ -]+', match.group())
        for start in range(len(words) - 2):
            for end in range(start + 3, min(start + 5, len(words)) + 1):
                terms.add('name:' + ' '.join(words[start:end]).casefold())
                if len(terms) >= 8192:
                    return terms
    for word in re.findall(r'[\u4e00-\u9fff]{5,}', text):
        for i in range(max(1, len(word) - 5)):
            terms.add('zh:' + word[i:i + 6])
            if len(terms) >= 8192:
                return terms
    return terms


def _match_text(item):
    """Cap matching input without duplicating a potentially huge full document."""
    limit = 200_000
    parts = []
    for text in [item['title'], *(p['text'] for p in item['pages'])]:
        if limit <= 0:
            break
        piece = text[:limit]
        parts.append(piece)
        limit -= len(piece) + 1
    return ' '.join(parts)


def _source_ids(*fields):
    """Recognize stable paper identifiers and exact normalized source URLs."""
    result = set()
    for value in fields:
        if not isinstance(value, str):
            continue
        for doi in re.findall(r'(?i)\b10\.\d{4,9}/[-._;()/:a-z0-9]+', value):
            result.add('doi:' + doi.rstrip('.,;:)').casefold())
        if value.startswith(('https://', 'http://')):
            try:
                url = urlsplit(value)
                if url.hostname and not url.username and not url.password:
                    result.add('url:' + url.netloc.casefold() + (url.path.rstrip('/') or '/') + ('?' + url.query if url.query else ''))
            except ValueError:
                pass
    return result


def _title_entities(title):
    """Use explicitly delimited names and specific two-word proper names in titles."""
    result = set()
    for name in re.findall(r'[《「『“]([^》」』”]{4,30})[》」』”]', title[:2000]):
        if re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9 ·-]+', name):
            result.add(name.casefold())
    generic = {'new', 'the', 'study', 'report', 'research', 'results', 'analysis', 'performance', 'robot', 'robotics', 'model', 'learning', 'system', 'review', 'update', 'survey', 'data', 'test'}
    for match in re.finditer(r'\b([A-Z][a-z]{2,})[ -]+([A-Z][a-z]{2,})\b', title[:2000]):
        words = [w.casefold() for w in match.groups()]
        if not any(w in generic for w in words):
            result.add(' '.join(words))
    return result


class QAService:
    def __init__(self, workspace, folder):
        self.workspace = workspace
        self.path = Path(folder) / 'qa.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS threads (id TEXT PRIMARY KEY, body TEXT NOT NULL)')

    @contextmanager
    def _db(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=180)) as db, db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db

    def _load(self, db, key):
        if not isinstance(key, str) or not key or len(key) > 64:
            raise ValueError('会话编号无效。')
        row = db.execute('SELECT body FROM threads WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('问答会话不存在。')
        return json.loads(row[0])

    def _save(self, db, thread):
        db.execute('INSERT OR REPLACE INTO threads VALUES (?, ?)', (thread['id'], json.dumps(thread, ensure_ascii=False)))

    def _scope(self, data):
        versions = data.get('versions')
        keys = data.get('keys')
        if (not isinstance(versions, dict) or not isinstance(keys, list)
                or not keys or len(keys) > 100 or any(not isinstance(k, str) for k in keys)
                or len(set(keys)) != len(keys) or set(versions) != set(keys)
                or any(type(v) is not int or v < 1 for v in versions.values())):
            raise ValueError('必须提供所选资料的完整版本。')
        return self.workspace._scope(data)['items']

    def _check_backend(self, data):
        if not isinstance(data.get('generator', ''), str):
            raise ValueError('模型名称无效。')
        if data.get('generator'):
            self.workspace.semantic_topics._backend(data)

    def _validated(self, result, items):
        if not isinstance(result, dict) or result.get('status') not in ('answered', 'insufficient', 'clarify', 'conflict') or not isinstance(result.get('message'), str) or not isinstance(result.get('method'), str) or not isinstance(result.get('warnings'), list) or not all(isinstance(w, str) for w in result['warnings']) or not isinstance(result.get('claims'), list):
            raise ValueError('回答格式无效。')
        by_id = {i['id']: i for i in items}
        claims = []
        for claim in result['claims']:
            if not isinstance(claim, dict) or not isinstance(claim.get('text'), str) or not claim['text'].strip() or claim.get('kind') not in ('fact', 'inference', 'excerpt') or not isinstance(claim.get('evidence'), list):
                raise ValueError('回答引用格式无效。')
            evidence = []
            for ev in claim['evidence']:
                if not isinstance(ev, dict):
                    raise ValueError('回答引用格式无效。')
                item = by_id.get(ev.get('id'))
                if not item or type(ev.get('revision')) is not int or ev['revision'] != item['revision'] or ev.get('title') != item['title'] or type(ev.get('page')) is not int or not isinstance(ev.get('excerpt'), str) or not ev['excerpt'].strip() or not any(p['page'] == ev['page'] and ev['excerpt'] in p['text'] for p in item['pages']):
                    raise ValueError('回答包含范围外或无法定位的引用。')
                evidence.append({**{k: ev[k] for k in ('id', 'revision', 'title', 'page', 'excerpt')}, 'published': item.get('published', '')})
            if claim['kind'] in ('fact', 'excerpt') and not evidence:
                raise ValueError('事实和摘录必须有原文证据。')
            claims.append({'text': claim['text'], 'kind': claim['kind'], 'evidence': evidence, 'confirmed': False, 'needsReview': False})
        return claims

    def _answer(self, data, items, history):
        self._check_backend(data)
        from .qa_evidence import answer
        result = answer(self.workspace, data, items, history)
        claims = self._validated(result, items)
        by_id = {item['id']: item for item in items}
        for claim in claims:
            identities = set()
            for ev in claim['evidence']:
                item = by_id[ev['id']]
                identities.update(_source_ids(item.get('url'), item.get('origin'), ev['title']))
            claim['_sourceIds'] = sorted(identities)
        self._scope(data)
        assessment = result.get('assessment', '')
        if assessment not in ('conflict', 'conditional', 'updated') or not any(c['evidence'] for c in claims):
            assessment = ''
        return {'id': uuid4().hex, 'query': data['query'], 'status': result['status'], 'message': result['message'], 'claims': claims, 'method': result['method'], 'generator': data.get('generator', ''), 'warnings': result['warnings'], 'assessment': assessment, 'created': _now()}

    @staticmethod
    def _can_resolve(turn, claim):
        review = turn.get('_review')
        if not review or turn['status'] != 'answered' or claim['kind'] not in ('fact', 'excerpt'):
            return False
        evidence = {ev['id'] for ev in claim['evidence']}
        changed = {c['id'] for c in review['changes'] if c['kind'] != 'archived'}
        return bool(evidence & changed) if changed else bool(evidence)

    def _can_keep(self, thread, turn, threads, reviews, catalog):
        parent = turn.get('_review')
        if (not parent or thread['turns'][0]['id'] != turn['id'] or turn.get('_keptOriginal')
                or any(c.get('_reviewResolved') for c in turn['claims'])
                or turn['status'] != 'answered' or turn.get('assessment') == 'conflict'
                or self._stale(thread, catalog)):
            return False
        original = next((t for t in threads if t['id'] == parent['threadId']), None)
        if not original:
            return False
        try:
            _, previous = self._claim(original, parent['turnId'], parent['index'])
        except ValueError:
            return False
        current = next((r for r in reviews if (r['threadId'], r['turnId'], r['index']) ==
                        (original['id'], parent['turnId'], parent['index'])), None)
        if (not current or not _same_changes(current['changes'], parent['changes'])
                or not all(c['kind'] == 'new' for c in current['changes'])
                or any(c['id'] in previous.get('_reviewedNewVersions', {}) for c in current['changes'])
                or not previous.get('confirmed') or previous.get('_superseded')
                or not previous['evidence']
                or any(catalog.get(e['id']) != e['revision'] for e in previous['evidence'])):
            return False
        # A newly ingested historical document need not support a replacement.
        # Keeping the original is an explicit user decision, not an endorsement
        # of any claim about that document.
        relevant = {c['id'] for c in current['changes']} | {e['id'] for e in previous['evidence']}
        return any(c['kind'] in ('fact', 'excerpt') and any(e['id'] in relevant for e in c['evidence'])
                   for c in turn['claims'])

    def _public(self, thread, reviews, catalog=None, threads=None):
        out = copy.deepcopy(thread)
        for turn in out['turns']:
            turn.setdefault('assessment', '')
            turn['canKeepOriginal'] = self._can_keep(thread, turn, threads or [], reviews, catalog or {})
            turn['keptOriginal'] = bool(turn.get('_keptOriginal'))
            turn['reviewResolved'] = turn['keptOriginal'] or any(c.get('_reviewResolved') for c in turn['claims'])
            for index, claim in enumerate(turn['claims']):
                claim['canResolveReview'] = self._can_resolve(turn, claim)
                claim['superseded'] = bool(claim.get('_superseded'))
                claim['needsReview'] = any(r['threadId'] == out['id'] and r['turnId'] == turn['id'] and index in r.get('indexes', [r['index']]) for r in reviews)
                for k in list(claim):
                    if k.startswith('_'):
                        del claim[k]
            for k in list(turn):
                if k.startswith('_'):
                    del turn[k]
        out['stale'] = self._stale(thread, catalog)
        return out

    def _catalog(self):
        return {i['id']: i['revision'] for i in self.workspace.store.list_items()}

    def _known(self):
        return [i['id'] for i in self.workspace.store.list_items()] + [i['id'] for i in self.workspace.store.list_items(archived=True)]

    def _stale(self, thread, catalog=None):
        catalog = self._catalog() if catalog is None else catalog
        return any(catalog.get(k) != v for k, v in thread['versions'].items())

    def _reviews(self, threads):
        if not any((c.get('confirmed') or c.get('_tracked')) and not c.get('_superseded') and not c.get('_pendingReview') for t in threads for turn in t['turns'] for c in turn['claims']):
            return []
        snapshot = self.workspace.store.stream_snapshot()
        active = {i['id']: i for i in snapshot['active']}
        archived = {i['id']: i for i in snapshot['archived']}
        details = snapshot['details']
        edges = snapshot['edges']
        reviews = []
        candidates = {}
        for thread in threads:
            for turn in thread['turns']:
                for index, claim in enumerate(turn['claims']):
                    if not (claim.get('confirmed') or claim.get('_tracked')) or claim.get('_superseded') or claim.get('_pendingReview'):
                        continue
                    refs = {ev['id']: ev for ev in claim['evidence']}
                    changes = []
                    reasons = []
                    for key, ev in refs.items():
                        item = active.get(key) or archived.get(key)
                        if item and (key in archived or item['revision'] != ev['revision']):
                            kind = 'archived' if key in archived else 'updated'
                            changes.append({'id': key, 'title': item['title'], 'revision': item['revision'], 'kind': kind, 'published': item.get('published', '')})
                            reasons.append('引用资料已归档' if kind == 'archived' else '引用资料已更新')
                    known = set(claim.get('_known', []))
                    reviewed = claim.get('_reviewedNewVersions', {})
                    source_text = ' '.join([turn['query'], claim['text']] + [e['excerpt'] for e in claim['evidence']] + [refs[k]['title'] for k in refs])
                    terms = _terms(source_text)
                    source_ids = set(claim.get('_sourceIds', []))
                    title_entities = set().union(*(_title_entities(e['title']) for e in claim['evidence']))
                    changed_reviewed = {key for key, revision in reviewed.items()
                                        if key in active and active[key]['revision'] != revision}
                    for key in sorted((set(active) - known) | changed_reviewed):
                        item = details[key]
                        if str(item.get('origin') or '').startswith('research:'):
                            continue
                        connected = any((a == key and b in refs) or (b == key and a in refs) for a, b in edges)
                        if key not in candidates:
                            candidates[key] = (_terms(_match_text(item)), _source_ids(item.get('url'), item.get('origin'), item['title']), _title_entities(item['title']))
                        candidate_terms, candidate_sources, candidate_entities = candidates[key]
                        common = sorted(terms & candidate_terms)
                        shared_source = sorted(source_ids & candidate_sources)
                        identifiers = [v[3:] for v in common if v.startswith('id:')]
                        identifier = min(identifiers, key=lambda value: (' ' in value, value), default=None)
                        named_phrase = next((v[5:] for v in common if v.startswith('name:')), None)
                        chinese = [v[3:] for v in common if v.startswith('zh:')]
                        entity = next(iter(sorted(title_entities & candidate_entities)), None)
                        if key in changed_reviewed or connected or shared_source or identifier or named_phrase or entity or len(chinese) >= 2:
                            changes.append({'id': key, 'title': item['title'], 'revision': item['revision'], 'kind': 'new', 'published': item.get('published', '')})
                            reasons.append('已复核资料已更新' if key in changed_reviewed else ('同一来源标识：' + shared_source[0] if shared_source else ('人工关联' if connected else ('共同标识：' + identifier if identifier else '共同名称：' + (named_phrase or entity or '、'.join(chinese[:3]))))))
                    # When a real cited change triggers review, show every changed
                    # selected source that will be sent in the review scope.
                    if changes:
                        seen = {c['id'] for c in changes}
                        for key in thread['keys']:
                            item = active.get(key) or archived.get(key)
                            if item and key not in seen and (key in archived or item['revision'] != thread['versions'][key]):
                                kind = 'archived' if key in archived else 'updated'
                                changes.append({'id': key, 'title': item['title'], 'revision': item['revision'], 'kind': kind, 'published': item.get('published', '')})
                                reasons.append('所选范围中的资料已变化')
                    changes.sort(key=lambda c: (c['id'], c['kind']))
                    signature = json.dumps(changes, ensure_ascii=False, sort_keys=True)
                    if changes and signature != claim.get('_resolved'):
                        entry = {'threadId': thread['id'], 'turnId': turn['id'], 'index': index, 'query': turn['query'], 'text': claim['text'], 'reason': '；'.join(dict.fromkeys(reasons)), 'changes': changes}
                        if claim.get('_tracked') and not claim.get('confirmed'):
                            existing = next((r for r in reviews if r.get('_auto') and r['threadId'] == thread['id'] and r['turnId'] == turn['id']), None)
                            if existing:
                                existing['indexes'].append(index)
                                existing['text'] += '；' + claim['text']
                                existing['reason'] = '；'.join(dict.fromkeys((existing['reason'] + '；' + entry['reason']).split('；')))
                                existing['changes'] = sorted({c['id']: c for c in existing['changes'] + changes}.values(), key=lambda c: (c['id'], c['kind']))
                                continue
                            entry['_auto'] = True
                            entry['indexes'] = [index]
                        reviews.append(entry)
        for entry in reviews:
            entry.pop('_auto', None)
        return reviews

    def _all(self, db):
        return [json.loads(r[0]) for r in db.execute('SELECT body FROM threads')]

    @staticmethod
    def _claim(thread, turn_id, index):
        if type(index) is not int or index < 0:
            raise ValueError('判断编号无效。')
        turn = next ( (t for t in thread['turns'] if t['id'] == turn_id), None)
        if not turn or index >= len(turn['claims']):
            raise ValueError('判断不存在。')
        return turn, turn['claims'][index]

    def ask(self, data):
        if not isinstance(data, dict):
            raise ValueError('请求格式无效。')
        query = data.get('query')
        if not isinstance(query, str) or not query.strip() or len(query) > 400:
            raise ValueError('请输入 1 至 400 字的问题。')
        known = self._known()
        items = self._scope(data)
        with self._db() as db:
            if data.get('threadId'):
                thread = self._load(db, data['threadId'])
                if data.get('keys') != thread['keys'] or data.get('versions') != thread['versions'] or data.get('parentId') != thread['turns'][-1]['id']:
                    raise ValueError('会话范围或上一轮已变化，请刷新后重试。')
            else:
                if data.get('parentId'):
                    raise ValueError('新会话不能指定上一轮。')
                thread = {'id': uuid4().hex, 'keys': data['keys'], 'versions': data['versions'], 'turns': []}
        turn = self._answer(data, items, copy.deepcopy(thread['turns']))
        turn['_known'] = known
        if turn['status'] == 'answered' and turn.get('assessment') != 'conflict':
            for claim in turn['claims']:
                if claim['evidence']:
                    claim['_tracked'] = True
                    claim['_known'] = known
        # Serialize with knowledge writes only for the final validation and commit.
        with self.workspace.store._db(write=True), self._db(write=True) as db:
            self._scope(data)
            if data.get('threadId'):
                thread = self._load(db, data['threadId'])
                if data.get('keys') != thread['keys'] or data.get('versions') != thread['versions'] or data.get('parentId') != thread['turns'][-1]['id']:
                    raise ValueError('会话范围或上一轮已变化，请刷新后重试。')
            thread['turns'].append(turn)
            self._save(db, thread)
        return self.get({'id': [thread['id']]})

    def confirm(self, data):
        if (not isinstance(data, dict) or ('resolveReview' in data and type(data['resolveReview']) is not bool)
                or ('keepOriginal' in data and type(data['keepOriginal']) is not bool)
                or (data.get('keepOriginal') is True and ('index' in data or data.get('resolveReview') is True))):
            raise ValueError('请求格式无效。')
        with self.workspace.store._db(write=True), self._db(write=True) as db:
            thread = self._load(db, data.get('threadId'))
            if data.get('keepOriginal') is True:
                turn = next((t for t in thread['turns'] if t['id'] == data.get('turnId')), None)
                if not turn or not turn.get('_review') or thread['turns'][0]['id'] != turn['id']:
                    raise ValueError('该会话不是复核结果。')
                if not turn.get('_keptOriginal'):
                    threads = self._all(db)
                    reviews = self._reviews(threads)
                    catalog = self._catalog()
                    if not self._can_keep(thread, turn, threads, reviews, catalog):
                        raise ValueError('复核范围或证据已变化，无法保留原判断。')
                    items = self._scope(thread)
                    self._validated({'status': 'answered', 'message': '', 'method': '', 'warnings': [], 'claims': turn['claims']}, items)
                    parent = turn['_review']
                    original = self._load(db, parent['threadId'])
                    _, previous = self._claim(original, parent['turnId'], parent['index'])
                    previous['_known'] = sorted(set(previous.get('_known', [])) | {c['id'] for c in parent['changes']})
                    previous['_reviewedNewVersions'] = {**previous.get('_reviewedNewVersions', {}),
                                                        **{c['id']: c['revision'] for c in parent['changes']}}
                    turn['_keptOriginal'] = True
                    self._save(db, original)
                    self._save(db, thread)
            else:
                self._confirm_claim(db, thread, data)
        return self.get({'id': [thread['id']]})

    def _confirm_claim(self, db, thread, data):
        turn, claim = self._claim(thread, data.get('turnId'), data.get('index'))
        if (turn['status'] != 'answered' or turn.get('assessment') == 'conflict'
                or claim['kind'] not in ('fact', 'excerpt') or not claim['evidence']):
            raise ValueError('只有有证据的事实或摘录可以确认。')
        resolve = data.get('resolveReview') is True
        if resolve and not turn.get('_review'):
            raise ValueError('该判断不是复核结果。')
        if resolve and not self._can_resolve(turn, claim):
            raise ValueError('替代原判断须引用本次变动的现行资料；仅归档时须引用现行依据。')
        if not claim['confirmed'] or resolve:
            items = self._scope(thread)
            self._validated({'status': 'answered', 'message': '', 'method': '', 'warnings': [], 'claims': [claim]}, items)
        if resolve and not claim.get('_reviewResolved'):
            original = self._load(db, turn['_review']['threadId'])
            _, previous = self._claim(original, turn['_review']['turnId'], turn['_review']['index'])
            current = next((r for r in self._reviews(self._all(db)) if (r['threadId'], r['turnId'], r['index']) == (original['id'], turn['_review']['turnId'], turn['_review']['index'])), None)
            if not current or not _same_changes(current['changes'], turn['_review']['changes']):
                raise ValueError('复核范围已变化，请重新复核。')
            # The explicit action identifies this claim as the replacement.
            previous['_superseded'] = True
            self._save(db, original)
            claim['_reviewResolved'] = True
            claim.pop('_pendingReview', None)
        claim['confirmed'] = True
        claim.pop('_tracked', None)
        claim['_known'] = turn.get('_known', [])
        if turn.get('_review') and not turn.get('_keptOriginal') and not any(c.get('_reviewResolved') for c in turn['claims']):
            claim['_pendingReview'] = True
        else:
            claim.pop('_pendingReview', None)
        self._save(db, thread)

    def _attach_drafts(self, reviews, threads, catalog):
        """Offer the last usable draft only for this exact reminder and scope."""
        if not reviews:
            return
        pending = {(r['threadId'], r['turnId'], r['index']): r for r in reviews}
        for t in sorted(threads, key=lambda t: t['turns'][0]['created']):
            turn = t['turns'][0]
            parent = turn.get('_review')
            if not parent or turn['status'] != 'answered' or self._stale(t, catalog):
                continue
            reminder = pending.get((parent['threadId'], parent['turnId'], parent['index']))
            if (reminder and _same_changes(parent['changes'], reminder['changes'])
                    and any(c['kind'] in ('fact', 'excerpt') and not c['confirmed'] for c in turn['claims'])):
                reminder['draftId'] = t['id']

    def get(self, params):
        if not isinstance(params, dict) or ('id' in params and (not isinstance(params['id'], list) or len(params['id']) != 1 or not isinstance(params['id'][0], str) or not params['id'][0])):
            raise ValueError('会话编号无效。')
        with self._db() as db:
            threads = self._all(db)
            reviews = self._reviews(threads)
            catalog = self._catalog()
            if 'id' in params:
                return {'thread': self._public(self._load(db, params['id'][0]), reviews, catalog, threads)}
            self._attach_drafts(reviews, threads, catalog)
            summaries = [{'id': t['id'], 'title': t['turns'][0]['query'], 'updated': t['turns'][-1]['created'],
                          'keys': t['keys'], 'stale': self._stale(t, catalog),
                          'isReview': bool(t['turns'][0].get('_review'))} for t in threads]
            summaries.sort(key=lambda t: t['updated'], reverse=True)
            return {'threads': summaries, 'reviews': reviews}

    def review(self, data):
        if not isinstance(data, dict) or ('autoReview' in data and type(data['autoReview']) is not bool):
            raise ValueError('请求格式无效。')
        with self._db() as db:
            original = self._load(db, data.get('threadId'))
            turn, claim = self._claim(original, data.get('turnId'), data.get('index'))
            review = next((r for r in self._reviews(self._all(db)) if (r['threadId'], r['turnId'], r['index']) == (original['id'], turn['id'], data.get('index'))), None)
        supplied = data.get('changes')
        expected = [{k: c[k] for k in ('id', 'revision', 'kind')} for c in review['changes']] if review else None
        if not isinstance(supplied, list) or supplied != expected:
            raise ValueError('复核材料已变化，请刷新并重新确认范围。')
        # Build the scope only from versions visible in the original scope or in changes.
        versions = dict(original['versions'])
        for change in supplied:
            if change['kind'] == 'archived':
                versions.pop(change['id'], None)
            else:
                versions[change['id']] = change['revision']
        keys = [k for k in original['keys'] if k in versions]
        keys += [c['id'] for c in supplied if c['kind'] == 'new' and c['id'] not in keys]
        if not keys:
            raise ValueError('没有可用于复核的现行资料。')
        request = dict(data, query=turn['query'], keys=keys, versions={k: versions[k] for k in keys})
        known = self._known()
        items = self._scope(request)
        history = [{'query': t['query']} for t in original['turns'][:original['turns'].index(turn)]]
        new_turn = self._answer(request, items, history)
        new_turn['_known'] = known
        new_turn['reviewOf'] = turn['id']
        new_turn['_review'] = {'threadId': original['id'], 'turnId': turn['id'], 'index': data['index'], 'changes': review['changes']}
        new_turn['reviewSource'] = copy.deepcopy(review)
        thread = {'id': uuid4().hex, 'keys': keys, 'versions': request['versions'], 'turns': [new_turn]}
        with self.workspace.store._db(write=True), self._db(write=True) as db:
            self._scope(request)
            current = next((r for r in self._reviews(self._all(db)) if (r['threadId'], r['turnId'], r['index']) == (original['id'], turn['id'], data['index'])), None)
            if not current or not _same_changes(current['changes'], review['changes']):
                raise ValueError('复核材料已变化，请刷新并重新确认范围。')
            changed = {c['id'] for c in current['changes'] if c['kind'] != 'archived'}
            cited = {e['id'] for c in new_turn['claims'] for e in c['evidence']}
            valid = (data.get('autoReview') is True and new_turn['status'] == 'answered'
                     and new_turn.get('assessment') != 'conflict' and cited
                     and changed <= cited)
            if valid:
                original = self._load(db, original['id'])
                for index in current.get('indexes', [current['index']]):
                    _, previous = self._claim(original, turn['id'], index)
                    previous['_superseded'] = True
                for claim in new_turn['claims']:
                    if claim['evidence']:
                        claim['_tracked'] = True
                        claim['_known'] = known
                new_turn['claims'][0]['_reviewResolved'] = True
                self._save(db, original)
            self._save(db, thread)
        return self.get({'id': [thread['id']]})
