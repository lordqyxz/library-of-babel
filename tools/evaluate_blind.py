"""Replay a SHA-locked blind retrieval fixture against one explicitly selected checkout."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import re
from pathlib import Path
import socket
import sys
import tempfile
import time
from unittest.mock import patch

FROZEN_SHA256 = {
    "natural": "b7e1649b1f7773964033c982f1912df539b01acbd793504e9a4674f904907a7b",
    "holdout": "3f2b2f3ca0651393fdb07cebcf4953bd2cfd4001d461a7d9aa8e783cffa8ce15",
    "reserve": "ed28bcbed85e7813db96026575f0b301b597db17d69ff479ed787c834ee1083c"
}


def read_fixture(path: Path) -> dict:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest not in FROZEN_SHA256.values():
        raise ValueError(f'Fixture SHA-256 mismatch: expected {FROZEN_SHA256}; got {digest}')
    data = json.loads(raw.decode('utf-8'))
    if data.get('schema') != 'blind-study-v1':
        raise ValueError('Unsupported fixture schema')
    docs = data['documents']
    questions = data['questions']
    indexed = {d['id']: d for d in docs}
    if len(indexed) != len(docs) or len({q['id'] for q in questions}) != len(questions):
        raise ValueError('Duplicate document or question ID')
    if any(not isinstance(d['pages'], list) or not d['pages'] or any(not isinstance(p, str) or not p.strip() for p in d['pages']) for d in docs):
        raise ValueError('Invalid document pages')
    corpus = '\n'.join(page for doc in docs for page in doc['pages']).casefold()
    for q in questions:
        if q['answerable']:
            if not q['expected']:
                raise ValueError('Positive question has no expected evidence')
            for ref in q['expected']:
                doc = indexed[ref['document']]
                if not 1 <= ref['page'] <= len(doc['pages']) or ref['anchor'] not in doc['pages'][ref['page'] - 1]:
                    raise ValueError('Expected anchor does not occur on the stated page')
        elif q['expected'] or not q.get('missing') or q['missing'].casefold() in corpus:
            raise ValueError('Negative fixture failed literal absence audit')
    data["fixtureSha256"] = digest
    return data


@contextmanager
def only_local_model(port: int):
    connect = socket.socket.connect
    resolve = socket.getaddrinfo
    def safe_connect(sock, address):
        if not isinstance(address, tuple) or address[0] not in ('127.0.0.1', '::1') or address[1] != port:
            raise OSError('Network blocked: only the specified loopback model port is allowed')
        return connect(sock, address)
    def safe_resolve(host, service, *args, **kwargs):
        if host not in ('127.0.0.1', '::1', 'localhost') or int(service) != port:
            raise OSError('Network blocked: only the specified loopback model port is allowed')
        return resolve(host, service, *args, **kwargs)
    with patch.object(socket.socket, 'connect', safe_connect), patch.object(socket, 'getaddrinfo', safe_resolve):
        yield


class BGEOnly:
    def __init__(self, client, port):
        self.client = client
        self.port = port
    def models(self):
        name, _ = self.client.models()
        if not isinstance(name, str) or not re.fullmatch(r'bge-m3(?::[^/]+)?', name, re.I):
            return None, []
        return name, []
    def embed(self, model, texts):
        if not isinstance(model, str) or not re.fullmatch(r'bge-m3(?::[^/]+)?', model, re.I):
            raise ValueError('Only BGE-M3 is permitted')
        return self.client.embed(model, texts)
    def answer(self, *args, **kwargs):
        raise AssertionError('Generation is disabled')


class NoVector:
    port = 11435
    def models(self):
        return None, []
    def embed(self, *args, **kwargs):
        raise AssertionError('Fallback must not call embeddings')
    def answer(self, *args, **kwargs):
        raise AssertionError('Generation is disabled')


def is_correct(source: dict, expected: list[dict], ids: dict[str, str]) -> bool:
    return any(source.get('id') == ids[ref['document']]
               and source.get('page') == ref['page']
               and ref['anchor'] in source.get('text', '') for ref in expected)


def summarize(rows: list[dict]) -> dict:
    positives = [r for r in rows if r['answerable']]
    negatives = [r for r in rows if not r['answerable']]
    successful = [r for r in positives if r.get('status') == 'ok']
    evaluated_negatives = [r for r in negatives if r.get('status') == 'ok']
    denominator = len(successful)
    return {
        'positiveTotal': len(positives), 'positiveEvaluated': denominator,
        'negativeTotal': len(negatives), 'negativeEvaluated': len(evaluated_negatives),
        'errors': sum(r.get('status') != 'ok' for r in rows),
        'top1': sum(r['top1'] for r in successful) / denominator if denominator else None,
        'top3': sum(r['top3'] for r in successful) / denominator if denominator else None,
        'mrr3': sum(r['reciprocalRank'] for r in successful) / denominator if denominator else None,
        'correctAndShown': sum(r['correctAndShown'] for r in successful),
        'falseRefusal': sum(r['refused'] for r in successful),
        'negativeFalsePositive': sum(not r['refused'] for r in evaluated_negatives),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Replay the frozen fixture against one checkout; results never overwrite.')
    parser.add_argument('--root', required=True, help='Checkout root containing lab/')
    parser.add_argument('--fixtures', required=True, help='Frozen UTF-8 fixture JSON')
    parser.add_argument('--output', required=True, help='New result JSON file')
    parser.add_argument('--port', type=int, default=11435, help='Loopback-only Ollama port')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('Invalid model port')
    root = Path(args.root).resolve()
    fixture_path = Path(args.fixtures).resolve()
    output = Path(args.output).resolve()
    if any(part.casefold() == '.newsroom' for path in (root, fixture_path, output) for part in path.parts):
        parser.error('Personal .newsroom paths are not allowed')
    if not (root / 'lab' / 'workspace.py').is_file():
        parser.error('Checkout has no lab/workspace.py')
    if output.exists() or output.suffix.lower() != '.json':
        parser.error('Output must be a new JSON file')
    data = read_fixture(fixture_path)
    sys.path.insert(0, str(root))
    from lab.library import Library
    from lab.newsroom import Newsroom
    from lab.ollama import Ollama
    from lab.workspace import Workspace
    import lab.library as library_module
    from lab.chat import ChatBackend

    started = time.perf_counter()
    all_rows = []
    with tempfile.TemporaryDirectory(prefix='shiye-blind-') as directory, only_local_model(args.port):
        folder = Path(directory)
        (folder / 'initialized').touch()
        engine = BGEOnly(Ollama(args.port), args.port)
        fallback = NoVector()
        fallback.port = args.port
        with patch.object(library_module, 'backends', side_effect=AssertionError('Generation is forbidden')), \
             patch.object(ChatBackend, 'complete', side_effect=AssertionError('Generation is forbidden')):
            news = Newsroom(folder, engine)
            workspace = Workspace(folder, Library(engine), news)
            ids = {}
            versions = {}
            for doc in data['documents']:
                content = '\f'.join(doc['pages']).encode('utf-8')
                item = workspace.upload(doc['name'], content, 'Blind evaluation')['item']
                if len(item['pages']) != len(doc['pages']):
                    raise ValueError('Ingestion lost one or more pages')
                ids[doc['id']] = item['id']
                versions[item['id']] = item['revision']
            probe_error = None
            try:
                embedder, _ = engine.models()
            except Exception as exc:
                embedder = None
                probe_error = f'{type(exc).__name__}: {exc}'
            fallback_workspace = Workspace(folder, Library(fallback), Newsroom(folder, fallback))
            plans = [('normal', workspace, method) for method in ('bm25', 'vector', 'hybrid')]
            plans += [('forced_no_vector', fallback_workspace, method) for method in ('vector', 'hybrid')]
            for scenario, target, method in plans:
                for question in data['questions']:
                    record = {'id': question['id'], 'groups': question['groups'],
                              'answerable': question['answerable'], 'scenario': scenario,
                              'requestedMethod': method}
                    begin = time.perf_counter()
                    try:
                        result = target.post('/api/query', {'knowledge': True, 'keys': list(versions),
                            'versions': versions, 'query': question['question'], 'method': method,
                            'limit': 3, 'generator': ''})
                        actual = result['method']
                        ranked = result['scores'][actual][:3]
                        sources = [result['sources'][str(hit['index'])] for hit in ranked]
                        matches = [is_correct(source, question['expected'], ids) for source in sources]
                        first = next((i + 1 for i, match in enumerate(matches) if match), None)
                        refused = result.get('mode') == 'insufficient'
                        if result.get('mode') not in ('extract', 'insufficient') or result.get('generator'):
                            raise ValueError('Unexpected generated answer')
                        if not refused and (not sources or result['answer'] != sources[0]['text']):
                            raise ValueError('Displayed extract does not match the first source')
                        if scenario == 'forced_no_vector' and (actual != 'bm25' or not result['warnings']):
                            raise ValueError('Expected explicit BM25 fallback')
                        expected_status = 'insufficient' if refused else 'sufficient'
                        if result.get('evidenceStatus', expected_status) != expected_status:
                            raise ValueError('Inconsistent evidence status')
                        record.update(evidenceReason=result.get('evidenceReason'), status='ok', actualMethod=actual, mode=result['mode'],
                            embedder=result.get('embedder'), warnings=result.get('warnings', []),
                            degraded=actual != method, refused=refused, top1=first == 1,
                            top3=first is not None, reciprocalRank=1 / first if first else 0.0,
                            correctAndShown=first == 1 and not refused,
                            topSources=[{'document': next((k for k, v in ids.items() if v == source['id']), None),
                                'id': source['id'], 'page': source.get('page'), 'revision': source.get('revision'),
                                'text': source.get('text', ''), 'score': hit['score'], 'correct': matches[i]}
                                for i, (source, hit) in enumerate(zip(sources, ranked))])
                    except Exception as exc:
                        record.update(status='error', error=f'{type(exc).__name__}: {exc}')
                    record['elapsedMs'] = round((time.perf_counter() - begin) * 1000, 2)
                    all_rows.append(record)
    sections = {}
    for scenario, _, method in plans:
        rows = [r for r in all_rows if r['scenario'] == scenario and r['requestedMethod'] == method]
        eligible = [r for r in rows if r.get('status') == 'ok' and
                    (scenario == 'forced_no_vector' or r.get('actualMethod') == method)]
        groups = defaultdict(list)
        for row in eligible:
            for group in row['groups']:
                groups[group].append(row)
        sections[f'{scenario}:{method}'] = {
            'requested': len(rows), 'eligible': len(eligible),
            'degraded': sum(bool(r.get('degraded')) for r in rows),
            'errors': sum(r['status'] != 'ok' for r in rows),
            'actualMethods': {actual: sum(r.get('actualMethod') == actual for r in rows)
                              for actual in sorted({r['actualMethod'] for r in rows if 'actualMethod' in r})},
            'metrics': summarize(eligible),
            'groups': {name: summarize(group) for name, group in sorted(groups.items())},
            'elapsedMs': round(sum(r['elapsedMs'] for r in rows), 2),
        }
    code_hashes = {f.name: hashlib.sha256(f.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                   for f in sorted((root / 'lab').glob('*.py'))}
    output_data = {
        'codeSha256': hashlib.sha256(json.dumps(code_hashes, sort_keys=True).encode()).hexdigest(),
        'codeModules': code_hashes,
        'fixtureSha256': data['fixtureSha256'], 'root': str(root), 'modelPort': args.port,
        'detectedEmbedder': embedder, 'modelProbeError': probe_error,
        'definitions': {
            'rank': 'A hit is correct only when document, original page and frozen anchor all match; evaluate first 3 hits.',
            'mrr3': 'Mean reciprocal rank in first three over evaluated answerable questions.',
            'shown': 'mode=extract; insufficient is a refusal. Positive success requires correct first hit and extract.',
            'negativeFalsePositive': 'An unanswerable case with mode other than insufficient.',
            'eligibility': 'Normal requested-method metrics exclude degraded results; errors and actual methods are reported separately. Forced fallback is reported separately.',
            'negativeAudit': 'Fixture audit confirms missing strings are absent from all pages; semantic absence is manually annotated, not automatically proved.',
        },
        'summary': sections, 'questions': all_rows,
        'elapsedMs': round((time.perf_counter() - started) * 1000, 2),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as file:
        json.dump(output_data, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(json.dumps({'output': str(output), 'fixtureSha256': data['fixtureSha256'],
                      'detectedEmbedder': embedder, 'summary': {name: group['metrics'] for name, group in sections.items()}}, ensure_ascii=False, indent=2))
    if any(row['status'] != 'ok' for row in all_rows):
        return 1
    if any(row.get('degraded') for row in all_rows if row['scenario'] == 'normal'):
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
