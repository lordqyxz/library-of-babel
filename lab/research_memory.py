"""Versioned machine assessments and their sources live in knowledge.sqlite3."""
import copy
import hashlib
import json
from datetime import datetime, timezone

from .knowledge import _get, _url


def _pinned(db, refs):
    for key, revision in refs.items():
        item = _get(db, key)
        if item['archived'] or item['revision'] != revision:
            raise ValueError('研究所据的资料有变化，请重新打开资料并复核。')


def _plain(item):
    return {k: item[k] for k in ('key', 'group', 'independent', 'authors', 'institutions',
                                 'title', 'url', 'published', 'id', 'page', 'revision')}


def _citations(result):
    yield from result['evidence']
    for change in result['changes']:
        yield from change['evidence']


class ResearchMemory:
    """Separate machine revisions from authored documents and personal judgements."""

    def __init__(self, store):
        self.store = store

    def history(self, thread_id, turn_id=None):
        with self.store._db() as db:
            bindings = (thread_id,) if turn_id is None else (thread_id, turn_id)
            sql = 'SELECT body FROM kb_studies WHERE thread_id=?'
            if turn_id is not None:
                sql += ' AND turn_id=?'
            results = [json.loads(row[0]) for row in db.execute(sql + ' ORDER BY version', bindings)]
            if results:
                active = dict(db.execute('SELECT i.id, i.current FROM kb_items i JOIN kb_versions v '
                                         'ON i.id=v.id AND i.current=v.revision WHERE v.archived=0'))
                overlaps = {}
                for study in reversed(results):
                    study['stale'] = any(active.get(ref['id']) != ref['revision'] for ref in study['sources'])
                    # Display later attribution findings alongside the older
                    # record without modifying the frozen database row.
                    seen = overlaps.setdefault(study['turnId'], set())
                    for src in study['sources']:
                        if src['independent'] and src['id'] in seen:
                            src['independent'] = False
                            study['warnings'].append('后续查到署名或机构重叠，已撤下独立来源提示：' + src['title'])
                    seen.update(study.get('overlaps', []))
            return results

    def attach(self, response):
        if 'thread' in response:
            thread = response['thread']
            rows = self.history(thread['id'])
            if rows:
                for turn in thread['turns']:
                    turn['studies'] = [s for s in rows if s['turnId'] == turn['id']]
        return response

    def latest(self):
        """Lightweight, read-only resume links, even if the plugin has been disabled."""
        with self.store._db() as db:
            rows = db.execute(
                'SELECT s.thread_id, s.turn_id, s.body FROM kb_studies s '
                'JOIN (SELECT thread_id, turn_id, MAX(version) AS version FROM kb_studies '
                'GROUP BY thread_id, turn_id) r USING(thread_id, turn_id, version) '
                'ORDER BY s.rowid DESC LIMIT 30')
            result = []
            active = dict(db.execute('SELECT i.id, i.current FROM kb_items i JOIN kb_versions v '
                                     'ON i.id=v.id AND i.current=v.revision WHERE v.archived=0'))
            for thread_id, turn_id, raw in rows:
                s = json.loads(raw)
                result.append(dict(threadId=thread_id, turnId=turn_id, question=s['question'],
                                   status=s['status'], version=s['version'], created=s['created'],
                                   stale=any(active.get(ref['id']) != ref['revision'] for ref in s['sources']),
                                   keys=[src['id'] for src in s['sources']]))
            return result

    def _ingest(self, db, doc):
        url = _url(doc['url'])
        origin = 'research:' + hashlib.sha256(url.lower().encode('utf8')).hexdigest()
        # Never restore archived sources or silently replace edited material.
        match = db.execute('SELECT id FROM kb_items WHERE origin=? OR url=? ORDER BY origin=? DESC LIMIT 1',
                           (origin, url, origin)).fetchone()
        if match:
            item = _get(db, match[0])
            if item['archived'] or item['pages'][0]['text'] != doc['text']:
                raise ValueError('已有同一来源的其他版本或归档，未修改任何资料。')
            return item, False
        item = self.store._insert(db, kind='note', title=doc['title'], pages=[(1, doc['text'])],
                                  tags=['论文摘要'], space='默认空间', origin=origin, url=url,
                                  source=doc['provider'] + ' · 论文摘要', published=doc['published'])
        return item, True

    def save(self, thread, turn, version, result, old, new, *, queries, searched, warnings, model):
        """One transaction for all cited public abstracts and the append-only result."""
        answer = copy.deepcopy(result)
        by_key = {d['key']: d for d in old + new}
        cited = {}
        for ref in _citations(answer):
            doc = by_key.get(ref['key'])
            if not doc or not ref['quote'].strip() or ref['quote'] not in doc['text']:
                raise ValueError('研究引用无法逐字定位，不写入知识库。')
            cited[doc['key']] = doc
        if not any(d['key'] in cited for d in new):
            raise ValueError('没有通过核验的新依据，已保留原回答。')
        if answer['status'] == 'revised':
            def compared(change):
                docs = [by_key[r['key']] for r in change['evidence']]
                return (change['kind'] in ('limit', 'counter')
                        and any('id' in d and d.get('comparable') for d in docs)
                        and any('id' not in d and d['independent'] for d in docs))
            if not any(map(compared, answer['changes'])):
                answer['status'] = 'uncertain'
                answer['summary'] = '无法确认比较双方的来源独立性，暂不修正原认识。'
        with self.store._db(write=True) as db:
            row = db.execute('SELECT COALESCE(MAX(version),0) FROM kb_studies WHERE thread_id=? AND turn_id=?',
                             (thread['id'], turn['id'])).fetchone()
            if row[0] != version:
                raise ValueError('研究版本已变化，请刷新对话。')
            _pinned(db, {**thread['versions'], **{d['id']: d['revision'] for d in old}})
            sources, added = [], 0
            for doc in cited.values():
                if 'id' not in doc:
                    item, created = self._ingest(db, doc)
                    added += int(created)
                    doc = dict(doc, id=item['id'], page=1, revision=item['revision'], title=item['title'])
                else:
                    item = _get(db, doc['id'])
                page = next(p['text'] for p in item['pages'] if p['page'] == doc['page'])
                if doc['text'] not in page:
                    raise ValueError('引用页已变化，研究未写入。')
                sources.append(_plain(doc))
            source_groups = {d['group'] for d in old if d['id'] in thread['versions']}
            overlaps = [d['id'] for d in old if d['id'] not in thread['versions'] and d['group'] in source_groups]
            answer.update(turnId=turn['id'], question=turn['query'], version=version + 1, model=model,
                          previousVersion=version, sources=sources, queries=queries, searched=searched, overlaps=overlaps,
                          warnings=warnings, added=added, created=datetime.now(timezone.utc).isoformat())
            db.execute('INSERT INTO kb_studies VALUES (?,?,?,?)',
                       (thread['id'], turn['id'], version + 1, json.dumps(answer, ensure_ascii=False)))
        return added
