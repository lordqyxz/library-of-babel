"""Persist frozen model-generated research traces without altering knowledge."""
import hashlib
import json
import re
import sqlite3
from datetime import date
from contextlib import contextmanager, closing
from pathlib import Path
from threading import RLock

from . import trace_inference

_VERSION = 'trace-inference-2'


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _digest(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('请选择有效日期。')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError('请选择有效日期。') from None


class TraceService:
    def __init__(self, workspace, folder: Path):
        self.workspace = workspace
        self._inference = RLock()
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / 'trace.sqlite3'
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS baselines (key TEXT PRIMARY KEY, body TEXT NOT NULL, hash TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS latest (focus TEXT PRIMARY KEY, body TEXT NOT NULL)')

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path, timeout=60)) as db, db:
            yield db

    def _load(self, focus, specs):
        if not isinstance(focus, str) or len(focus) > 100:
            raise ValueError('关注范围无效。')
        if (not isinstance(specs, list) or not 1 <= len(specs) <= 12
                or any(not isinstance(s, dict) or set(s) != {'id', 'revision'}
                       or not isinstance(s['id'], str) or not s['id'] or len(s['id']) > 300
                       or type(s['revision']) is not int or s['revision'] < 1 for s in specs)
                or len({s['id'] for s in specs}) != len(specs)):
            raise ValueError('请选择一至十二份不重复的资料及版本。')
        if focus:
            if any(t['id'] == focus for t in self.workspace.topics.unfollowed()):
                raise ValueError('关注已停用。')
            view = self.workspace.topics.view(focus, with_baselines=False)
            allowed = {row['item']['id'] for row in view['materials']}
            if any(s['id'] not in allowed for s in specs):
                raise ValueError('资料不属于当前关注。')
        items = []
        for spec in specs:
            try:
                item = self.workspace.store.get(spec['id'])
            except (KeyError, ValueError):
                raise ValueError('资料不存在或已更新。') from None
            if item.get('archived') or item.get('revision') != spec['revision']:
                raise ValueError('资料已更新或归档。')
            published = item.get('published')
            if not isinstance(published, str) or len(published) < 10:
                raise ValueError('资料缺少有效发表日期。')
            day = _day(published[:10])
            if day > date.today():
                raise ValueError('不能使用未来发表的资料。')
            items.append(item)
        return sorted(items, key=lambda item: (item['published'][:10], item['id']))

    def run(self, data):
        if not isinstance(data, dict):
            raise ValueError('请求格式无效。')
        focus, specs = data.get('focus'), data.get('items')
        cutoff = data.get('cutoff')
        cutoff_day = _day(cutoff)
        if cutoff_day > date.today():
            raise ValueError('截止日期不能在未来。')
        name, backend = self.workspace.semantic_topics._backend(data)
        with self._inference:
            items = self._load(focus, specs)
            early = [item for item in items if _day(item['published'][:10]) <= cutoff_day]
            late = [item for item in items if _day(item['published'][:10]) > cutoff_day]
            if not early:
                raise ValueError('截止日前至少需要一份资料。')
            early_specs = sorted([{'id': x['id'], 'revision': x['revision']} for x in early], key=lambda x: x['id'])
            key = _digest({'focus': focus, 'items': early_specs, 'cutoff': cutoff,
                           'generator': name, 'version': _VERSION})
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                row = db.execute('SELECT body,hash FROM baselines WHERE key=?', (key,)).fetchone()
                if row:
                    baseline = json.loads(row[0])
                    baseline_hash = row[1]
                    if _digest(baseline) != baseline_hash:
                        raise ValueError('已封存结果校验失败。')
                else:
                    try:
                        baseline = trace_inference.analyze(backend, early)
                    except Exception as error:
                        self.workspace.semantic_topics._model_error(error)
                    baseline['sources'] = [{k: item.get(k, '') for k in ('id', 'title', 'kind', 'published')}
                                           for item in early]
                    baseline_hash = _digest(baseline)
                    self._load(focus, specs)
                    db.execute('INSERT INTO baselines VALUES (?,?,?)', (key, _json(baseline), baseline_hash))
            later = None
            if late:
                # A first, slow generation may outlive the selection. Recheck before sending the next batch.
                self._load(focus, specs)
                try:
                    later = trace_inference.analyze(backend, late, prior=baseline)
                except Exception as error:
                    self.workspace.semantic_topics._model_error(error)
            self._load(focus, specs)
            result = {'generator': name, 'cutoff': cutoff,
                      'items': [{'id': x['id'], 'revision': x['revision']} for x in items],
                      'baseline': baseline, 'later': later, 'baselineHash': baseline_hash}
            with self._db() as db:
                db.execute('INSERT OR REPLACE INTO latest VALUES (?,?)', (focus, _json(result)))
            return result

    def get(self, focus: str):
        if not isinstance(focus, str) or len(focus) > 100:
            raise ValueError('关注范围无效。')
        with self._db() as db:
            row = db.execute('SELECT body FROM latest WHERE focus=?', (focus,)).fetchone()
            if not row:
                return {'trace': None}
            try:
                result = json.loads(row[0])
                self._load(focus, result['items'])
                if _digest(result['baseline']) != result['baselineHash']:
                    return {'trace': None}
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                return {'trace': None}
            return {'trace': result}
