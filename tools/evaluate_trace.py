"""Time-separated evaluation of automatic traces. No expected pairs or judgments as inputs."""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import semantic_transport
from lab.credential_store import windows_store
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server

CUTOFF = '2025-06-30'
ENGINE = ['trace_inference', 'trace_service', 'semantic_transport']
EARLY_RUN = {
    'trace_inference': 'edc7e7829dccb042e23129bb78055fa4f0b7f28cb60dac0ddfea4351562ef1d0',
    'trace_service': 'ab180e8b9f9ddd7f0dfb97735ed88ca1f4711b66decef8537ee8cbd458e642eb',
    'semantic_transport': '7678454054d5818ecf86b7986196621bb6683073de4bdf559e13cbdf2a588b92',
}
INPUTS = {
    'early': 'e41eb78f09bc1c1eb3f5230727d2919e652ff5707e08b135ab0abff66b8bf755',
    'late': '75a7885e0245e2b6868bb014d4f2ab25c1d1115b9ecf911b0ddd989f0515e2c6',
}
SECOND_INPUTS = {
    'early': 'c6367711e6b2b32ec6392479cf7342cb2689d73d501826cf0d056f3ba1fc49f1',
    'late': 'c40f4495377ba88fca5a7374f5ef687a73e7dbd09cea0e4aadd3571c39bbf9f2',
}
NEWS_COUNT = 3
PATH = ROOT / 'tmp' / 'trace-blind'
SERVICE = PATH / 'host'
ENDPOINT = '/api/knowledge/trace'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fingerprint():
    return {name: digest((ROOT / 'lab' / (name + '.py')).read_bytes().replace(b'\r\n', b'\n'))
            for name in ENGINE}


def sources(phase):
    raw = (PATH / (phase + '.json')).read_bytes()
    if digest(raw) != INPUTS[phase]:
        raise ValueError('材料与封存版本不一致。')
    rows = json.loads(raw.decode('utf-8-sig'))
    assert len(rows) == 3 + NEWS_COUNT and sorted(x['kind'] for x in rows) == ['file'] * 3 + ['news'] * NEWS_COUNT
    for row in rows:
        assert set(row) == {'title', 'url', 'published', 'kind', 'source', 'pages'}
        assert (row['published'] <= CUTOFF) == (phase == 'early')
        assert urlsplit(row['url']).scheme == 'https'
    return rows


def prepare(w, rows):
    assert not w.store.list_items(archived=True)
    existing = {x['url']: x for x in w.store.list_items()}
    assert set(existing) <= {row['url'] for row in rows}
    for row in rows:
        if row['url'] not in existing:
            w.store.create(**row, tags=[], origin='trace:' + digest(row['url'].encode()))
    return validate_library(w, rows)


def validate_library(w, rows):
    assert not w.store.links() and not w.store.list_items(archived=True)
    material = {x['url']: w.store.get(x['id']) for x in w.store.list_items()}
    assert len(material) == len(rows)
    for row in rows:
        item = material[row['url']]
        assert item['revision'] == 1 and not item['tags']
        assert item['title'] == row['title'].strip() and item['published'][:10] == row['published']
        assert [[p['page'], p['text']] for p in item['pages']] == row['pages']
    return {x['id']: x for x in material.values()}


def audit(result, items):
    """Check original text, identity, versions, timestamps and both ends of each link."""
    assert {x['id'] for x in result['items']} == set(items)
    assert all(x['revision'] == items[x['id']]['revision'] for x in result['items'])
    assert result['cutoff'] == CUTOFF
    baseline = result['baseline']
    assert digest(json.dumps(baseline, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode()) == result['baselineHash']
    claims = {c['id'] for c in baseline['claims']}
    refs = 0
    for index, part in enumerate([baseline, result['later']]):
        if part is None:
            continue
        assert not (part['claims'] if index else part['updates'])
        for category in ('edges', 'claims', 'updates'):
            for row in part[category]:
                ids = {e['id'] for e in row['evidence']}
                assert ids
                if category == 'edges':
                    assert ids == {row['from'], row['to']} and len(ids) == 2
                if category == 'updates':
                    assert row['claimId'] in claims
                newer = {key for key in ids if items[key]['published'][:10] > CUTOFF}
                if not index:
                    assert not newer
                else:
                    assert newer
                    if category == 'updates':
                        assert newer == ids
                for e in row['evidence']:
                    item = items[e['id']]
                    assert item['revision'] == e['revision'] and e['excerpt'].strip()
                    assert any(p['page'] == e['page'] and e['excerpt'] in p['text'] for p in item['pages'])
                    refs += 1
    return refs


def save(path, data):
    with path.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def run(args):
    global PATH, SERVICE, INPUTS, NEWS_COUNT
    if args.batch == 'B':
        PATH = ROOT / 'tmp' / 'trace-blind-b'
        SERVICE = PATH / 'host'
        INPUTS = SECOND_INPUTS
        NEWS_COUNT = 2
    elif args.phase != 'audit':
        raise ValueError('A 组已封存，实验程序见 91c9cee。当前版可审计 A 或运行 B。')
    if not __debug__:
        raise RuntimeError('验收不可禁用断言。')
    if args.phase != 'audit' and (not args.generator or not args.confirm_send):
        raise ValueError('生成阶段请显式选择模型并确认发送。')
    initial = PATH / 'frozen.json'
    latest = PATH / 'results.json'
    output = initial if args.phase == 'early' else latest
    rows = sources('early')
    engine = fingerprint() if args.batch == 'B' else EARLY_RUN
    if args.phase != 'early':
        frozen = json.loads(initial.read_text(encoding='utf8'))
        assert frozen['engine'] == engine and frozen['input'] == INPUTS['early']
        if args.phase == 'late':
            assert args.generator == frozen['trace']['generator']
        rows += sources('late')
    SERVICE.mkdir(exist_ok=True)
    (SERVICE / 'initialized').touch()
    library = Library(Ollama(11434), credential_store=windows_store() if args.phase != 'audit' else None)
    with Server(0, library, folder=SERVICE) as s:
        w = s.workspace
        if args.phase == 'audit':
            saved = json.loads(output.read_text(encoding='utf8'))
            assert saved['input'] == INPUTS['late'] and saved['engine'] == engine
            result = saved['trace']
        else:
            if output.exists():
                raise ValueError('该阶段已经封存，不能覆盖。')
            items = prepare(w, rows)
            payload = dict(focus='', generator=args.generator, cutoff=CUTOFF, cloudConfirmed=True,
                           items=[dict(id=k, revision=v['revision']) for k, v in items.items()])
            # Record only request shape and digest. Never serialize the client or credentials.
            calls = []
            complete = semantic_transport.complete

            def record(backend, system, body):
                parsed = json.loads(body)
                assert parsed['phase'] == ('initial' if args.phase == 'early' else 'update')
                assert not calls
                calls.append(dict(phase=parsed['phase'], chars=len(body), digest=digest(body.encode())))
                return complete(backend, system, body)

            with patch.object(semantic_transport, 'complete', record):
                result = w.post(ENDPOINT, payload)
            assert len(calls) == 1
            save(output, dict(input=INPUTS[args.phase], engine=engine, trace=result, calls=calls,
                              timestamp=datetime.now(timezone.utc).isoformat()))
        items = validate_library(w, rows)
        if args.phase != 'early':
            assert frozen['trace']['baseline'] == result['baseline']
            assert frozen['trace']['baselineHash'] == result['baselineHash']
        assert w.get(ENDPOINT, {'focus': ['']})['trace'] == result
        refs = audit(result, items)
        print(json.dumps({'phase': args.phase, 'refs': refs, 'items': len(items),
                          'baselineHash': result['baselineHash'],
                          'resultHash': digest(output.read_bytes())}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['early', 'late', 'audit'])
    parser.add_argument('--batch', choices=['A', 'B'], default='A')
    parser.add_argument('--generator', help='显示在模型列表中的完整名称')
    parser.add_argument('--confirm-send', action='store_true')
    run(parser.parse_args())
