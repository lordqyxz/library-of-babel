"""Offline topic evaluation tests: no personal databases, models, or network."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import evaluate_topics as evaluation


def article(key, title, day='2024-05-10', feed='qbitai'):
    return {
        'id': key, 'title': title, 'summary': '抓取积木实验', 'source': '测试来源',
        'lang': 'zh', 'url': 'https://example.org/' + key, 'feed': feed,
        'published': day + 'T12:00:00+08:00', 'topic': '', 'thread': '',
    }


class EvaluateTopicsTests(unittest.TestCase):
    def snapshot(self):
        return {
            'asOf': '2024-05-10',
            'articles': [
                article('shared', 'sim-to-real 机械臂实验'),
                article('physical', '世界模型研究', feed='arxiv_ro'),
                article('embodied', '机械臂研究'),
                article('unrelated', '星空观测'),
                article('boundary', '其他领域', '2024-04-11'),
                article('future', '机械臂未来实验', '2024-05-11'),
                article('old', '机械臂旧实验', '2024-04-10'),
            ],
            'errors': [{'id': 'ithome', 'error': '模拟失败'}],
        }

    def test_snapshot_asof_overlap_sources_and_no_network(self):
        with patch('lab.newsroom.fetch_feeds', side_effect=AssertionError('network forbidden')):
            result = evaluation.evaluate(self.snapshot(), top=10)
        self.assertEqual(result['rawCount'], 7)
        self.assertEqual(result['windowCount'], 5)
        self.assertEqual(result['overlapIds'], ['shared'])
        self.assertEqual(result['physicalOnlyIds'], ['physical'])
        self.assertEqual(result['embodiedOnlyIds'], ['embodied'])
        physical, embodied = result['topics']['physical'], result['topics']['embodied']
        self.assertEqual((physical['count'], embodied['count']), (2, 2))
        self.assertEqual((physical['arxivCount'], physical['newsBlogCount']), (1, 1))
        self.assertEqual((embodied['arxivCount'], embodied['newsBlogCount']), (0, 2))
        self.assertIn('失败', ' '.join(result['warnings']))
        self.assertEqual(result['errors'][0]['id'], 'ithome')
        row = next(row for row in physical['candidates'] if row['id'] == 'shared')
        self.assertEqual(row['url'], 'https://example.org/shared')
        self.assertTrue(any('sim-to-real' in reason for reason in row['reasons']))
        self.assertIn('近 30 日去重记录：5', evaluation.human(result))
        self.assertIn('预印本 1，新闻/博客 1', evaluation.human(result))

    def test_legacy_counts_and_fetched_fields_and_truncation(self):
        data = self.snapshot()
        data.update(counts={'qbitai': 6, 'arxiv_ro': 2}, fetched=8)
        result = evaluation.evaluate(data, top=1)
        self.assertEqual(result['fetchedCount'], 8)
        self.assertEqual(result['sourceCounts'], data['counts'])
        topic = result['topics']['physical']
        self.assertEqual(topic['count'], 2)
        self.assertTrue(topic['truncated'])
        self.assertEqual(len(topic['candidates']), 1)
        self.assertEqual(topic['candidates'][0]['rank'], 1)
        self.assertTrue(any('仅展示前 1 项' in warning for warning in result['warnings']))

    def test_partial_full_and_unknown_feed_errors(self):
        data = self.snapshot()
        data['counts'] = {'qbitai': 12, 'ithome': 0}
        data['errors'] = [
            {'id': 'qbitai', 'error': '第二页失败'},
            {'id': 'ithome', 'error': '无法连接'},
            {'id': 'other', 'error': '状态未知'},
        ]
        result = evaluation.evaluate(data)
        self.assertEqual([e['id'] for e in result['partialFailures']], ['qbitai'])
        self.assertEqual([e['id'] for e in result['fullFailures']], ['ithome'])
        self.assertEqual([e['id'] for e in result['unknownFailures']], ['other'])
        text = evaluation.human(result)
        self.assertIn('来源部分失败：qbitai', text)
        self.assertIn('来源全部失败：ithome', text)
        self.assertIn('来源失败程度未知：other', text)
        self.assertIn('量子位最多 5 页、40 条', text)
        self.assertIn('不代表该时段已完整覆盖', text)

    def test_cli_reads_only_explicit_snapshot_and_json(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'snapshot.json'
            path.write_text(json.dumps(self.snapshot(), ensure_ascii=False), encoding='utf-8')
            with patch('lab.newsroom.fetch_feeds', side_effect=AssertionError('network forbidden')):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    status = evaluation.main(['--snapshot', str(path), '--json'])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(out.getvalue())['asOf'], '2024-05-10')
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                evaluation.main([])
            with patch.object(evaluation, 'live_snapshot', side_effect=AssertionError('network forbidden')):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(evaluation.main(['--live', '--top', '0']), 1)

    def test_invalid_or_duplicate_input_fails_without_discarding(self):
        data = self.snapshot()
        data['asOf'] = '2024-02-30'
        with self.assertRaises(ValueError):
            evaluation.evaluate(data)
        data = self.snapshot()
        data['articles'].append(data['articles'][0])
        with self.assertRaisesRegex(ValueError, '重复'):
            evaluation.evaluate(data)
        with self.assertRaises(ValueError):
            evaluation.safe_path(str(Path('x') / '.newsroom' / 'secret.json'))

    def test_mock_live_uses_newsroom_sync_and_source_classification(self):
        raw = article('ignored', '机械臂研究', feed='openai')
        raw.pop('id')
        fake = {'articles': [raw], 'errors': [{'id': 'ithome', 'error': '模拟失败'}],
                'counts': {'openai': 1, 'ithome': 0}}
        with patch('lab.newsroom.fetch_feeds', return_value=fake) as fetch:
            with patch.object(evaluation.Newsroom, '_seed', side_effect=AssertionError('no seed')):
                snapshot = evaluation.live_snapshot()
        ids = fetch.call_args.args[0]
        self.assertTrue(ids)
        self.assertTrue(all(isinstance(item, str) and '://' not in item for item in ids))
        self.assertEqual(snapshot['errors'], fake['errors'])
        self.assertEqual(snapshot['fetchedCount'], 1)
        self.assertEqual(snapshot['sourceCounts'], fake['counts'])
        self.assertEqual(snapshot['articles'][0]['topic'], '人工智能')

    def test_save_is_exclusive_json_and_checks_before_live(self):
        with tempfile.TemporaryDirectory() as folder:
            existing = Path(folder) / 'snapshot.json'
            existing.write_text('unchanged', encoding='utf-8')
            with patch.object(evaluation, 'live_snapshot', side_effect=AssertionError('network forbidden')):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(evaluation.main(['--live', '--save', str(existing)]), 1)
                    self.assertEqual(evaluation.main(['--live', '--save', str(Path(folder) / 'code.py')]), 1)
            self.assertEqual(existing.read_text(encoding='utf-8'), 'unchanged')
            new = Path(folder) / 'new.json'
            with patch.object(evaluation, 'live_snapshot', return_value=self.snapshot()):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(evaluation.main(['--live', '--save', str(new)]), 0)
            self.assertEqual(json.loads(new.read_text(encoding='utf-8'))['asOf'], '2024-05-10')


if __name__ == '__main__':
    unittest.main()
