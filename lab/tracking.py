"""Versioned, explicitly scoped research tracking."""

import copy
import json
import hashlib
import re
from urllib.parse import urlsplit
from datetime import datetime, timezone
from threading import RLock

from .kernel import current_kernel

_LOCK = RLock()
_LIMIT = 8
_TEXT_LIMIT = 2500


def _now():
    return datetime.now(timezone.utc).isoformat()


def _identity(data):
    if not isinstance(data, dict):
        raise ValueError('请求格式无效。')
    a, b, v = data.get('threadId'), data.get('turnId'), data.get('expectedVersion')
    if any(not isinstance(x, str) or not x or len(x) > 128 for x in (a, b)) or type(v) is not int or v < 0:
        raise ValueError('跟踪编号或版本无效。')
    return a, b, v


class TrackingService:
    def __init__(self, workspace):
        self.workspace = workspace
        self.store = workspace.store
        with self.store._db(write=True) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS kb_tracking (thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(thread_id,turn_id,version))'
            )

    def _catalog(self):
        return {x['id']: x for x in self.store.list_items()}

    def _history(self, a, b):
        with self.store._db() as db:
            return [
                json.loads(r[0])
                for r in db.execute(
                    'SELECT body FROM kb_tracking WHERE thread_id=? AND turn_id=? ORDER BY version', (a, b)
                )
            ]

    def _public(self, snap, catalog):
        seen = snap['_seen']
        refs = {e['id']: e['revision'] for belief in snap['beliefs'] for e in belief['evidence']}
        stale = any(k not in catalog or catalog[k]['revision'] != v for k, v in refs.items())
        pending = [
            {'id': x['id'], 'title': x['title'], 'revision': x['revision'], 'published': x.get('published', '')}
            for x in catalog.values()
            if not x.get('origin', '').startswith('research:')
            and seen.get(x['id']) != x['revision']
            and x['id'] not in refs
        ]
        return {
            'threadId': snap['threadId'],
            'turnId': snap['turnId'],
            'question': snap['question'],
            'version': snap['version'],
            'active': snap['_active'],
            'keys': list(refs),
            'pending': pending,
            'stale': stale,
            'changed': len(pending),
            'created': snap['created'],
        }

    @staticmethod
    def _clean(snap):
        return {k: v for k, v in snap.items() if not k.startswith('_')}

    def get(self, thread_id, turn_id):
        history = self._history(thread_id, turn_id)
        return {
            'history': [self._clean(s) for s in history],
            'track': self._public(history[-1], self._catalog()) if history else None,
        }

    def list(self):
        with self.store._db() as db:
            rows = db.execute(
                'SELECT body FROM kb_tracking t WHERE version=(SELECT MAX(version) FROM kb_tracking WHERE thread_id=t.thread_id AND turn_id=t.turn_id)'
            ).fetchall()
        catalog = self._catalog()
        tracks = [self._public(json.loads(r[0]), catalog) for r in rows]
        tracks.sort(key=lambda x: x['created'], reverse=True)
        return {'tracks': tracks}

    def _save(self, snap, expected):
        with self.store._db(write=True) as db:
            row = db.execute(
                'SELECT MAX(version) FROM kb_tracking WHERE thread_id=? AND turn_id=?',
                (snap['threadId'], snap['turnId']),
            ).fetchone()
            if (row[0] or 0) != expected:
                raise ValueError('跟踪版本已变化，请刷新后重试。')
            # Recheck every sent source in the same transaction as the snapshot.
            for key, revision in snap['_checked'].items():
                row = db.execute(
                    'SELECT i.current,v.archived FROM kb_items i JOIN kb_versions v ON v.id=i.id AND v.revision=i.current WHERE i.id=?',
                    (key,),
                ).fetchone()
                if not row or row[0] != revision or row[1]:
                    raise ValueError('资料已更新或归档，请刷新后重试。')
            db.execute(
                'INSERT INTO kb_tracking VALUES (?,?,?,?)',
                (snap['threadId'], snap['turnId'], snap['version'], json.dumps(snap, ensure_ascii=False)),
            )

    def _items(self, versions):
        if (
            not isinstance(versions, dict)
            or not 1 <= len(versions) <= _LIMIT
            or any(not isinstance(k, str) or type(v) is not int or v < 1 for k, v in versions.items())
        ):
            raise ValueError('请选择 1 至 8 份资料及版本。')
        items = self.store.get_many(list(versions))
        if any(i.get('archived') or i['revision'] != versions[i['id']] for i in items):
            raise ValueError('资料版本已变化，请刷新后重试。')
        return items

    @staticmethod
    def _working(beliefs):
        result = copy.deepcopy(beliefs)
        for belief in result:
            ev = belief['evidence']
            belief['evidence'] = [ev[0]] + ([ev[-1]] if len(ev) > 1 and ev[-1] != ev[0] else [])
        return result

    @staticmethod
    def _source_groups(items):
        # Group only exact canonical URLs, arXiv versions, or identical content.
        parents = list(range(len(items)))

        def root(i):
            while parents[i] != i:
                parents[i] = parents[parents[i]]
                i = parents[i]
            return i

        seen = {}
        for i, item in enumerate(items):
            text = '\n'.join(p['text'] for p in item['pages'])
            identities = {'content:' + hashlib.sha256(text.strip().encode('utf-8')).hexdigest()}
            urls = [item.get('url', ''), item.get('origin', '')]
            urls += [
                line.strip() for line in text.splitlines()[:8] if re.fullmatch(r'https://[^\s]+', line.strip())
            ]
            for url in urls:
                try:
                    parsed = urlsplit(url)
                    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
                        continue
                    host, path = parsed.hostname.casefold(), parsed.path.rstrip('/')
                    arxiv = (
                        re.fullmatch(r'/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?', path, re.I)
                        if host in ('arxiv.org', 'www.arxiv.org', 'export.arxiv.org')
                        else None
                    )
                    identities.add('arxiv:' + arxiv.group(1) if arxiv else 'url:' + host + path)
                except ValueError:
                    continue
            for identity in identities:
                if identity in seen:
                    parents[root(i)] = root(seen[identity])
                else:
                    seen[identity] = i
        labels = {}
        return {
            item['id']: 'G' + str(labels.setdefault(root(i), len(labels) + 1)) for i, item in enumerate(items)
        }

    def _docs(self, old, new, prior):
        groups = self._source_groups(old + new)
        docs, lookup, warnings = [], {}, []
        for item in old + new:
            remaining = _TEXT_LIMIT
            required = [e for b in prior for e in b.get('evidence', []) if e['id'] == item['id']]
            # Reserve the cited spans on every page before filling surrounding context.
            spans = {}
            for page in item['pages']:
                matches = [e['excerpt'] for e in required if e['page'] == page['page']]
                if not matches:
                    continue
                offsets = [(page['text'].find(q), len(q)) for q in matches]
                lo = min(pos for pos, length in offsets)
                hi = max(pos + length for pos, length in offsets)
                if lo < 0:
                    raise ValueError('旧证据无法在本批范围内完整保留。')
                spans[page['page']] = (lo, hi)
            reserve = sum(hi - lo for lo, hi in spans.values())
            if reserve > remaining:
                raise ValueError('引文跨度超过单份资料 2500 字上限，请缩小问题范围。')
            pages = sorted(item['pages'], key=lambda p: p['page'] not in spans)
            for page in pages:
                text = page['text']
                if page['page'] in spans:
                    lo, hi = spans.pop(page['page'])
                    reserve -= hi - lo
                    budget = hi - lo + (remaining - reserve - (hi - lo)) // (len(spans) + 1)
                    start = max(0, min((lo + hi - budget) // 2, len(text) - budget))
                    part = text[start : start + budget]
                else:
                    part = text[:remaining]
                if not part:
                    continue
                phase = 'old' if item in old else 'new'
                key = ('O' if phase == 'old' else 'N') + str(1 + sum(d['phase'] == phase for d in docs))
                docs.append(
                    {
                        'key': key,
                        'title': item['title'],
                        'published': item.get('published', ''),
                        'text': part,
                        'group': groups[item['id']],
                        'phase': phase,
                        'page': page['page'],
                    }
                )
                lookup[key] = (item, page['page'], part)
                remaining -= len(part)
                if remaining <= 0:
                    break
            if sum(len(p['text']) for p in item['pages']) > _TEXT_LIMIT:
                warnings.append('资料《%s》仅发送最多 2500 字。' % item['title'])
            for ev in required:
                if not any(
                    i['id'] == ev['id'] and page == ev['page'] and ev['excerpt'] in text
                    for i, page, text in lookup.values()
                ):
                    raise ValueError('旧证据无法在本批范围内完整保留。')
        return docs, lookup, warnings

    def _validate(self, result, lookup, previous=None):
        if result == [] and previous is None:
            raise ValueError('原回答没有可跟踪的判断。')
        if not isinstance(result, list) or not 1 <= len(result) <= 4:
            raise ValueError('模型结果格式无效。')
        output, ids = [], set()
        for row in result:
            if (
                not isinstance(row, dict)
                or row.get('kind') not in ('inference', 'hypothesis', 'conditional')
                or row.get('status') not in ('baseline', 'revised', 'qualified', 'uncertain', 'retained')
            ):
                raise ValueError('模型结果格式无效。')
            if (
                any(
                    not isinstance(row.get(k), str) or len(row[k]) > 2000
                    for k in ('id', 'text', 'condition', 'test', 'reason')
                )
                or not row['id']
                or not row['text'].strip()
                or row['id'] in ids
            ):
                raise ValueError('模型结果格式无效。')
            if row['status'] not in (
                ('baseline',) if previous is None else ('revised', 'qualified', 'retained', 'uncertain')
            ):
                raise ValueError('模型结果状态无效。')
            ids.add(row['id'])
            if not isinstance(row.get('evidence'), list) or not row['evidence'] or len(row['evidence']) > 30:
                raise ValueError('模型引用无效。')
            evidence = []
            for ref in row['evidence']:
                if (
                    not isinstance(ref, dict)
                    or ref.get('key') not in lookup
                    or not isinstance(ref.get('quote'), str)
                    or not ref['quote'].strip()
                    or ref['quote'] not in lookup[ref['key']][2]
                ):
                    raise ValueError('模型引用无法定位。')
                item, page, _ = lookup[ref['key']]
                evidence.append(
                    {
                        'id': item['id'],
                        'revision': item['revision'],
                        'title': item['title'],
                        'page': page,
                        'excerpt': ref['quote'],
                        'published': item.get('published', ''),
                    }
                )
            if previous is not None and row['status'] in ('revised', 'qualified'):
                prior = next((b for b in previous if b['id'] == row['id']), None)
                old_refs = prior['evidence'] if prior else []
                if not any(ref in row['evidence'] for ref in old_refs) or not any(
                    ref.get('key', '').startswith('N') for ref in row['evidence']
                ):
                    raise ValueError('修正必须引用旧证据和新证据。')
            if previous is not None:
                prior = next((b for b in previous if b['id'] == row['id']), None)
                if prior:
                    first = prior['evidence'][0]
                    item, page, _ = lookup[first['key']]
                    earliest = {
                        'id': item['id'],
                        'revision': item['revision'],
                        'title': item['title'],
                        'page': page,
                        'excerpt': first['quote'],
                        'published': item.get('published', ''),
                    }
                    evidence = [earliest] + [e for e in evidence if e != earliest]
            # Keep all validated citations in the immutable snapshot. Only _working bounds the next prompt.
            output.append(
                {
                    **{k: row[k] for k in ('id', 'kind', 'text', 'condition', 'test', 'status', 'reason')},
                    'evidence': evidence,
                }
            )
        if previous is not None and ids != {b['id'] for b in previous}:
            raise ValueError('模型结果缺少原有判断。')
        return output

    def start(self, data):
        a, b, version = _identity(data)
        with _LOCK:
            if version != 0 or self._history(a, b):
                raise ValueError('跟踪已存在或版本已变化。')
            thread = self.workspace.qa.get({'id': [a]})['thread']
            turn = next((x for x in thread['turns'] if x['id'] == b), None)
            if not turn or not turn.get('claims') or not any(c.get('evidence') for c in turn['claims']):
                raise ValueError('原问答轮次缺少可跟踪的证据。')
            catalog = self._catalog()
            cited = {e['id']: e['revision'] for c in turn['claims'] for e in c.get('evidence', [])}
            if len(cited) > _LIMIT:
                raise ValueError('本轮引用超过 8 份，请缩小问题范围再追踪。')
            if any(thread['versions'].get(k) != v for k, v in cited.items()):
                raise ValueError('问答引用与原版本不符，请先复核回答。')
            limited = len(thread['versions']) > _LIMIT
            old = self._items(cited if limited else thread['versions'])
            name, backend = self.workspace.semantic_topics._backend(data)
            docs, lookup, warnings = self._docs(old, [], turn['claims'])
            if limited:
                warnings.append('所选范围超过 8 份，仅使用本轮实际引用的资料。')
            from .tracking_reasoning import seed

            try:
                result = seed(backend, turn['query'], [c['text'] for c in turn['claims']], docs)
            except Exception as error:
                self.workspace.semantic_topics._model_error(error)
            beliefs = self._validate(result, lookup)
            # Verify the original QA still exists and has not changed during generation.
            current = self.workspace.qa.get({'id': [a]})['thread']
            current_turn = next((t for t in current['turns'] if t['id'] == b), None)
            core = lambda claims: [{k: claim.get(k) for k in ('text', 'kind', 'evidence')} for claim in claims]
            if (
                not current_turn
                or current['versions'] != thread['versions']
                or current_turn['query'] != turn['query']
                or core(current_turn['claims']) != core(turn['claims'])
            ):
                raise ValueError('原问答已变化，请刷新后重试。')
            snap = {
                'threadId': a,
                'turnId': b,
                'question': turn['query'],
                'version': 1,
                'event': 'start',
                'created': _now(),
                'model': name,
                'kernel': current_kernel(),
                'beliefs': beliefs,
                'reviewed': [],
                'warnings': warnings,
                '_seen': {k: v['revision'] for k, v in catalog.items()},
                '_active': True,
                '_checked': {i['id']: i['revision'] for i in old},
            }
            self._save(snap, 0)
            return self.get(a, b)

    def review(self, data):
        a, b, version = _identity(data)
        with _LOCK:
            history = self._history(a, b)
            if not history or history[-1]['version'] != version or not history[-1]['_active']:
                raise ValueError('跟踪已暂停或版本已变化。')
            last = history[-1]
            catalog = self._catalog()
            public = self._public(last, catalog)
            if public['stale']:
                raise ValueError('旧证据已更新或归档，不能静默替换。')
            versions = data.get('versions')
            allowed = {p['id']: p['revision'] for p in public['pending']}
            if not isinstance(versions, dict) or any(allowed.get(k) != v for k, v in versions.items()):
                raise ValueError('所选新资料不在待复核范围。')
            new = self._items(versions)
            working = self._working(last['beliefs'])
            old_versions = {e['id']: e['revision'] for belief in working for e in belief['evidence']}
            old = self._items(old_versions)
            name, backend = self.workspace.semantic_topics._backend(data)
            docs, lookup, warnings = self._docs(old, new, working)
            all_refs = {e['id']: e['revision'] for b in last['beliefs'] for e in b['evidence']}
            if working != last['beliefs']:
                warnings.append('每条旧判断仅用最早与最近两处引文参与本次对照，完整引文保留在旧版。')
            previous = copy.deepcopy(working)
            for belief in previous:
                belief['evidence'] = [
                    {
                        'key': next(
                            k
                            for k, (item, page, text) in lookup.items()
                            if item['id'] == e['id'] and page == e['page'] and e['excerpt'] in text
                        ),
                        'quote': e['excerpt'],
                    }
                    for e in belief['evidence']
                ]
            from .tracking_reasoning import compare

            try:
                result = compare(backend, last['question'], previous, docs)
            except Exception as error:
                self.workspace.semantic_topics._model_error(error)
            beliefs = self._validate(result, lookup, previous)
            snap = copy.deepcopy(last)
            snap.update(
                version=version + 1,
                event='review',
                created=_now(),
                model=name,
                kernel=current_kernel(),
                beliefs=beliefs,
                warnings=warnings,
                reviewed=[
                    {
                        'id': i['id'],
                        'title': i['title'],
                        'revision': i['revision'],
                        'published': i.get('published', ''),
                    }
                    for i in new
                ],
                _checked={**all_refs, **versions},
            )
            snap['_seen'].update(versions)
            self._save(snap, version)
            return self.get(a, b)

    def pause(self, data):
        a, b, version = _identity(data)
        if type(data.get('active')) is not bool:
            raise ValueError('状态无效。')
        with _LOCK:
            history = self._history(a, b)
            if not history or history[-1]['version'] != version:
                raise ValueError('跟踪版本已变化，请刷新后重试。')
            if history[-1]['_active'] == data['active']:
                return self.get(a, b)
            snap = copy.deepcopy(history[-1])
            snap.update(
                version=version + 1,
                event='resume' if data['active'] else 'pause',
                created=_now(),
                _active=data['active'],
                _checked={},
            )
            self._save(snap, version)
            return self.get(a, b)
