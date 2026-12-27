"""Offline synthetic SQLite search and optional vector comparisons. No user data."""
import argparse
import random
import re
import sqlite3
import struct
import sys
import time
from pathlib import Path

MODEL = re.compile(r'(?<![A-Za-z0-9])ZX-17(?![A-Za-z0-9])', re.I)


def elapsed(fn, repetitions=30):
    start = time.perf_counter()
    for _ in range(repetitions):
        fn()
    return (time.perf_counter() - start) * 1000 / repetitions


def compare_vectors():
    """Compare exact scans over the same synthetic float32 vectors, not ANN indexes."""
    try:
        import sqlite_vec
    except ImportError:
        print('sqlite-vec unavailable; set PYTHONPATH to a trusted local installation')
        sqlite_vec = None
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from lab.ranking import _semantic

    rng = random.Random(2026)
    def vector():
        return list(struct.unpack('<384f', struct.pack('<384f', *(rng.uniform(-1, 1) for _ in range(384)))))
    vectors = [vector() for _ in range(2000)]
    queries = [vector() for _ in range(5)]
    def blob(values):
        return struct.pack('<384f', *values)
    def python_top(query, selected=False):
        indices = [i for i in range(len(vectors)) if not selected or i % 3 == 0]
        return [indices[hit['index']] for hit in _semantic([vectors[i] for i in indices], query)[:10]]
    start = time.perf_counter()
    baseline = [python_top(q) for q in queries]
    python_ms = (time.perf_counter() - start) * 1000
    print(f'vectors=2000x384 float32; queries=5; Python total={python_ms:.1f} ms')
    if sqlite_vec is not None:
        with sqlite3.connect(':memory:') as conn:
            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
            conn.execute('CREATE TABLE vectors (id INTEGER PRIMARY KEY, selected INTEGER, embedding BLOB)')
            conn.executemany('INSERT INTO vectors VALUES (?,?,?)',
                             ((i, int(i % 3 == 0), blob(v)) for i, v in enumerate(vectors)))
            conn.execute('CREATE INDEX vector_selection ON vectors(selected)')
            def sql_top(query, selected=False):
                where = 'WHERE selected=1' if selected else ''
                return [r[0] for r in conn.execute(
                    f'SELECT id FROM vectors {where} ORDER BY vec_distance_cosine(embedding, ?), id LIMIT 10',
                    (blob(query),))]
            start = time.perf_counter()
            actual = [sql_top(q) for q in queries]
            sqlite_ms = (time.perf_counter() - start) * 1000
            assert actual == baseline, 'sqlite-vec Top10 differs from Python'
            assert all(sql_top(q, True) == python_top(q, True) for q in queries)
            print(f'sqlite-vec exact scan total={sqlite_ms:.1f} ms; Top10 and filtered Top10 match')
    try:
        import duckdb
    except ImportError:
        print('DuckDB unavailable; optional comparison skipped')
        return
    con = duckdb.connect(':memory:')
    try:
        con.execute('CREATE TABLE vectors (id INTEGER, selected BOOLEAN, embedding FLOAT[384])')
        con.executemany('INSERT INTO vectors VALUES (?, ?, ?)',
                        [(i, i % 3 == 0, v) for i, v in enumerate(vectors)])
        def duck_top(query, selected=False):
            where = 'WHERE selected' if selected else ''
            return [r[0] for r in con.execute(
                f'SELECT id FROM vectors {where} ORDER BY array_cosine_similarity(embedding, ?::FLOAT[384]) DESC, id LIMIT 10',
                [query]).fetchall()]
        start = time.perf_counter()
        actual = [duck_top(q) for q in queries]
        duck_ms = (time.perf_counter() - start) * 1000
        assert actual == baseline, 'DuckDB Top10 differs from Python'
        assert all(duck_top(q, True) == python_top(q, True) for q in queries)
        print(f'DuckDB exact scan total={duck_ms:.1f} ms; Top10 and filtered Top10 match')
    finally:
        con.close()


def main():
    if not __debug__:
        raise RuntimeError('Run without -O to verify correctness before reporting timings.')
    parser = argparse.ArgumentParser()
    parser.add_argument('--rows', type=int, default=20000)
    parser.add_argument('--compare', action='store_true', help='compare optional local vector extensions')
    args = parser.parse_args()
    if not 100 <= args.rows <= 100000:
        parser.error('rows must be 100..100000')
    db = sqlite3.connect(':memory:')
    db.executescript('''CREATE TABLE docs(id INTEGER PRIMARY KEY, model TEXT, tag TEXT,
                      version INTEGER, effective INTEGER, conditions TEXT, body TEXT);
                      CREATE INDEX model_version ON docs(model, effective, version);
                      CREATE VIRTUAL TABLE docs_fts USING fts5(body, tokenize="trigram");''')
    rng = random.Random(42)
    models = ['ZX-17', 'ZX-170', 'AZX-17', 'ZX-17B', 'QP-42']
    tags = ['维护', '设计', '产品']
    phrases = ['检查伺服电机与接线', '记录校准步骤', '更换保护罩', '检查冷却系统']
    rows = []
    for i in range(1, args.rows + 1):
        model = models[i % len(models)]
        version = 1 + i % 3
        tag = tags[(i // 15) % 3]
        phrase = rng.choice(phrases)
        body = f'{model} {tag} 手册版本 {version} {phrase} 条件 常温 干燥'
        rows.append((i, model, tag, version, int(version == 3), '常温干燥', body))
    with db:
        db.executemany('INSERT INTO docs VALUES (?,?,?,?,?,?,?)', rows)
        db.executemany('INSERT INTO docs_fts(rowid,body) VALUES (?,?)', [(r[0], r[-1]) for r in rows])
    def ids(sql, params=()):
        return {r[0] for r in db.execute(sql, params)}
    def like(term):
        return ids('SELECT id FROM docs WHERE body LIKE ?', (f'%{term}%',))
    def fts(term):
        return ids('SELECT rowid FROM docs_fts WHERE docs_fts MATCH ?', ('"' + term.replace('"', '""') + '"',))
    def exact():
        return ids('SELECT id FROM docs WHERE model=? AND effective=1 AND tag=?', ('ZX-17', '维护'))
    expected = {r[0] for r in rows if r[1] == 'ZX-17' and r[2] == '维护' and r[4] == 1}
    assert exact() == expected
    boundary = {r[0] for r in rows if MODEL.search(r[-1])}
    model_ids = {r[0] for r in rows if r[1] == 'ZX-17'}
    assert boundary == model_ids
    phrase = '伺服电机'
    assert like(phrase) == fts(phrase)
    short = '维护'
    short_like, short_fts = like(short), fts(short)
    assert short_like and not short_fts
    old = ids('SELECT id FROM docs WHERE model=? AND version=? AND effective=0', ('ZX-17', 1))
    assert old == {r[0] for r in rows if r[1] == 'ZX-17' and r[3] == 1 and not r[4]}
    naive = like('ZX-17')
    chosen = next(iter(like(phrase)))
    with db:
        db.execute('UPDATE docs SET body=? WHERE id=?', ('ZX-17 全新测试内容', chosen))
        db.execute('UPDATE docs_fts SET body=? WHERE rowid=?', ('ZX-17 全新测试内容', chosen))
    assert chosen not in like(phrase) and chosen not in fts(phrase)
    assert like('全新测试') == fts('全新测试') == {chosen}
    print(f'rows={args.rows}; SQLite={sqlite3.sqlite_version}; seed=42; database=memory')
    print(f'model exact={len(model_ids)}; naive substring={len(naive)}; false positives={len(naive-model_ids)}; boundary matches exact=yes')
    print(f'current model+tag={len(expected)}; old version={len(old)}; indexed filter={elapsed(exact):.3f} ms/query')
    print(f'Chinese {phrase}: LIKE={len(like(phrase))}, FTS={len(fts(phrase))}; LIKE={elapsed(lambda: like(phrase)):.3f} ms; FTS={elapsed(lambda: fts(phrase)):.3f} ms')
    print(f'short {short}: LIKE={len(short_like)}, FTS MATCH={len(short_fts)}; requires fallback')
    print('update consistency=pass (both tables updated explicitly); build time excluded; no concurrency or disk I/O')
    db.close()
    if args.compare:
        compare_vectors()


if __name__ == '__main__':
    main()
