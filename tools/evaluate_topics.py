"""Evaluate topics offline from a snapshot, or explicitly refresh built-in public feeds."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab.knowledge import KnowledgeStore
from lab.ledger import Ledger, _article, _text
from lab.newsroom import Newsroom, today
from lab.topics import Topics


def safe_path(raw: str) -> Path:
    path = Path(raw).expanduser().resolve()
    if any(part.casefold() == '.newsroom' for part in path.parts):
        raise ValueError('不允许读取或写入个人 .newsroom 目录。')
    return path


def valid_snapshot(data: object) -> dict:
    if (not isinstance(data, dict) or not isinstance(data.get('articles'), list)
            or not isinstance(data.get('errors'), list)):
        raise ValueError('快照必须包含 asOf、articles 列表和 errors 列表。')
    day = data.get('asOf')
    try:
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError
        date.fromisoformat(day) - timedelta(days=29)
    except (ValueError, OverflowError):
        raise ValueError('asOf 必须为可计算近 30 日的有效 YYYY-MM-DD。') from None
    for error in data['errors']:
        if (not isinstance(error, dict) or not isinstance(error.get('id'), str)
                or not isinstance(error.get('error'), str)):
            raise ValueError('每个来源错误必须含字符串 id 和 error。')
    return data


def load_articles(ledger: Ledger, articles: list) -> None:
    # Keep original IDs and the ledger's order among equal timestamps.
    required = {'id', 'title', 'summary', 'source', 'lang', 'url', 'feed',
                'published', 'topic', 'thread'}
    rows = []
    for item in reversed(articles):
        if not isinstance(item, dict) or not required.issubset(item):
            raise ValueError('快照文章必须包含 ledger.articles() 的全部字段。')
        identifier = _text(item['id'], '新闻编号', 64)
        normalized = _article(item)
        rows.append((identifier, *normalized[1:]))
    try:
        with ledger._db() as db:
            db.executemany('INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?)', rows)
    except sqlite3.IntegrityError as exc:
        raise ValueError('快照中存在重复文章 ID、链接或同日标题来源。') from exc


def evaluate(snapshot: dict, top: int = 10) -> dict:
    data = valid_snapshot(snapshot)
    if type(top) is not int or top < 1:
        raise ValueError('展示数量必须为正整数。')
    fetched = data.get('fetchedCount', data.get('fetched'))
    source_counts = data.get('sourceCounts', data.get('counts'))
    if fetched is not None and (type(fetched) is not int or fetched < len(data['articles'])):
        raise ValueError('fetchedCount 必须为不小于快照记录数的整数。')
    with tempfile.TemporaryDirectory(prefix='shiye-topic-eval-') as folder:
        root = Path(folder)
        ledger = Ledger(root / 'desk.sqlite3')
        load_articles(ledger, data['articles'])
        records = ledger.articles()
        indexed = {row['id']: row for row in records}
        end = date.fromisoformat(data['asOf'])
        start = end - timedelta(days=29)
        window_count = sum(start <= date.fromisoformat(row['published'][:10]) <= end
                           for row in records)
        topics = Topics(root / 'topics.sqlite3', KnowledgeStore(root / 'knowledge.sqlite3'),
                        SimpleNamespace(ledger=ledger))
        with patch('lab.topics.today', return_value=data['asOf']):
            views = {key: topics.view(key, with_baselines=False)
                     for key in ('physical', 'embodied')}
        candidate_ids = {key: {row['id'] for row in view['candidates']}
                         for key, view in views.items()}
        overlap = candidate_ids['physical'] & candidate_ids['embodied']
        warnings = [
            '内置订阅抓取有页数和条数上限：量子位最多 5 页、40 条，其他来源最多 30 条；'
            '抓取来源数及近 30 日窗口均不代表该时段已完整覆盖。'
        ]
        if fetched is not None and fetched > len(records):
            warnings.append(f'订阅抓取 {fetched} 条，账本去重后保留 {len(records)} 条。')
        partial_failures, full_failures, unknown_failures = [], [], []
        for error in data['errors']:
            count = source_counts.get(error['id']) if isinstance(source_counts, dict) else None
            if type(count) is int and count > 0:
                partial_failures.append(error)
            elif type(count) is int and count == 0:
                full_failures.append(error)
            else:
                unknown_failures.append(error)
        if data['errors']:
            warnings.append(f"{len(partial_failures)} 个来源部分失败，{len(full_failures)} 个来源全部失败，"
                            f"{len(unknown_failures)} 个来源失败程度未知；结果不完整。")
        output = {}
        for key, view in views.items():
            candidates = view['candidates']
            rows = [{**row, 'rank': i} for i, row in enumerate(candidates[:top], 1)]
            truncated = len(candidates) > top
            if truncated:
                warnings.append(f"{view['topic']['name']}仅展示前 {top} 项，共 {len(candidates)} 项。")
            arxiv_count = sum(indexed[row['id']]['feed'] == 'arxiv_ro' for row in candidates)
            output[key] = {
                'name': view['topic']['name'], 'count': len(candidates),
                'uniqueCount': len(candidate_ids[key] - overlap),
                'arxivCount': arxiv_count, 'newsBlogCount': len(candidates) - arxiv_count,
                'truncated': truncated, 'candidates': rows,
            }
        return {
            'asOf': data['asOf'], 'rawCount': len(records), 'windowCount': window_count,
            'fetchedCount': fetched, 'sourceCounts': source_counts, 'errors': data['errors'],
            'partialFailures': partial_failures, 'fullFailures': full_failures,
            'unknownFailures': unknown_failures, 'topics': output, 'overlapCount': len(overlap), 'overlapIds': sorted(overlap),
            'physicalOnlyIds': sorted(candidate_ids['physical'] - overlap),
            'embodiedOnlyIds': sorted(candidate_ids['embodied'] - overlap), 'warnings': warnings,
        }


def live_snapshot() -> dict:
    # Newsroom.sync supplies the same source classification and deduplication as the app.
    with tempfile.TemporaryDirectory(prefix='shiye-topic-live-') as folder:
        root = Path(folder)
        (root / 'initialized').touch()
        news = Newsroom(root, object())
        topics = Topics(root / 'topics.sqlite3', KnowledgeStore(root / 'knowledge.sqlite3'), news)
        feeds = list(dict.fromkeys(topics.settings('physical')['feeds']
                                  + topics.settings('embodied')['feeds']))
        result = news.sync(feeds)
        return {
            'asOf': today(), 'articles': news.ledger.articles(), 'errors': result['errors'],
            'fetchedCount': result['fetched'], 'sourceCounts': result['counts'],
        }


def human(result: dict) -> str:
    lines = [f"快照日期：{result['asOf']}；账本订阅记录：{result['rawCount']}；"
             f"近 30 日去重记录：{result['windowCount']}；交叉：{result['overlapCount']}"]
    if result['fetchedCount'] is not None:
        lines.append(f"去重前抓取：{result['fetchedCount']} 条")
    for topic in result['topics'].values():
        lines.append(f"\n{topic['name']}：命中 {topic['count']}，独有 {topic['uniqueCount']}；"
                     f"预印本 {topic['arxivCount']}，新闻/博客 {topic['newsBlogCount']}")
        for row in topic['candidates']:
            lines.append(f"  {row['rank']}. {row['title']} · {row['source']} · {row['published'][:10]}")
            lines.append('     ' + '；'.join(row['reasons']))
    for key, label in (('partialFailures', '部分失败'), ('fullFailures', '全部失败'),
                       ('unknownFailures', '失败程度未知')):
        for error in result[key]:
            lines.append(f"来源{label}：{error['id']} · {error['error']}")
    lines.extend('提示：' + warning for warning in result['warnings'])
    lines.append('预印本按 arxiv_ro 来源识别，其他来源统一计为新闻/博客；命中和排序不等于相关性准确率，请人工核对原文。')
    return '\n'.join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='离线快照或显式联网的专题候选复测；不使用模型。')
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--snapshot', metavar='FILE', help='读取显式本地 JSON 快照')
    modes.add_argument('--live', action='store_true', help='请求内置公开订阅源')
    parser.add_argument('--save', metavar='FILE', help='仅与 --live 一起使用，保存为新 JSON 文件')
    parser.add_argument('--top', type=int, default=10, help='每专题展示的前列数量，默认 10')
    parser.add_argument('--json', action='store_true', help='输出机器可读 JSON')
    args = parser.parse_args(argv)
    if args.save and not args.live:
        parser.error('--save 只能与 --live 一起使用')
    try:
        if args.top < 1:
            raise ValueError('展示数量必须为正整数。')
        target = safe_path(args.save) if args.save else None
        if target is not None and (target.suffix.lower() != '.json' or target.exists()):
            raise ValueError('快照输出须为不存在的 JSON 文件，不能覆盖已有文件。')
        if args.live:
            snapshot = live_snapshot()
            if target is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('x', encoding='utf-8') as output:
                    json.dump(snapshot, output, ensure_ascii=False, indent=2)
                    output.write('\n')
        else:
            snapshot = json.loads(safe_path(args.snapshot).read_text(encoding='utf-8-sig'))
        result = evaluate(snapshot, args.top)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else human(result))
        return 0
    except (ValueError, OSError) as exc:
        print('专题复测失败：' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
