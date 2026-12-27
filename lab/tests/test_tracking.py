import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lab.knowledge import KnowledgeStore
from lab.tracking import TrackingService


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = KnowledgeStore(Path(self.temp.name) / 'knowledge.sqlite3')
        self.old = self.create('旧资料', '旧证据文字')
        claim = {
            'text': '原判断',
            'kind': 'inference',
            'evidence': [
                {'id': self.old['id'], 'revision': 1, 'title': '旧资料', 'page': 1, 'excerpt': '旧证据文字'}
            ],
        }
        self.thread = {
            'id': 'thread',
            'keys': [self.old['id']],
            'versions': {self.old['id']: 1},
            'turns': [{'id': 'turn', 'query': '问题', 'claims': [claim]}],
        }
        self.qa = SimpleNamespace(get=lambda args: {'thread': self.thread})
        self.workspace = SimpleNamespace(
            store=self.store,
            qa=self.qa,
            semantic_topics=SimpleNamespace(_backend=lambda data: ('mock', object())),
        )
        self.service = TrackingService(self.workspace)
        self.data = {
            'threadId': 'thread',
            'turnId': 'turn',
            'expectedVersion': 0,
            'generator': 'mock',
            'cloudConfirmed': True,
        }

    def create(self, title, text, origin=''):
        return self.store.create(kind='note', title=title, pages=[(1, text)], tags=[], origin=origin)

    @staticmethod
    def result(docs):
        return [
            {
                'id': 'b',
                'kind': 'inference',
                'text': '判断',
                'condition': '',
                'test': '',
                'status': 'baseline',
                'reason': '',
                'evidence': [{'key': docs[0]['key'], 'quote': docs[0]['text']}],
            }
        ]

    def start(self):
        with patch(
            'lab.tracking_reasoning.seed',
            side_effect=lambda backend, question, baseline, docs: self.result(docs),
        ):
            return self.service.start(self.data)

    def test_large_scope_uses_citations_including_late_pages(self):
        paper = self.store.create(
            kind='file', title='多页论文', pages=[(1, '无关内容' * 800), (12, '后文证据')], tags=[]
        )
        scope = [paper] + [self.create(str(i), '其他材料') for i in range(8)]
        self.thread['versions'] = {i['id']: i['revision'] for i in scope}
        self.thread['turns'][0]['claims'][0]['evidence'] = [
            dict(id=paper['id'], revision=1, title='多页论文', page=12, excerpt='后文证据')
        ]
        result = self.start()['history'][0]
        self.assertEqual(result['beliefs'][0]['evidence'][0]['page'], 12)
        self.assertTrue(result['warnings'])

    def test_long_pages_share_the_budget_without_losing_citations(self):
        paper = self.store.create(
            kind='file',
            title='多处引用',
            tags=[],
            pages=[(2, '前' * 3000 + '第一个结论'), (7, '第二个结论' + '后' * 3000)],
        )
        prior = [
            {
                'evidence': [
                    dict(id=paper['id'], page=n, excerpt=t) for n, t in [(2, '第一个结论'), (7, '第二个结论')]
                ]
            }
        ]
        docs, _, warnings = self.service._docs([paper], [], prior)
        self.assertLessEqual(sum(len(d['text']) for d in docs), 2500)
        self.assertIn('第一个结论', docs[0]['text'])
        self.assertIn('第二个结论', docs[1]['text'])
        self.assertTrue(warnings)

    def test_middle_evidence_staleness_is_not_compressed_away(self):
        extra = [self.create('补充' + str(i), '新证据' + str(i)) for i in range(2)]
        self.thread['versions'].update({i['id']: 1 for i in extra})

        def propose(backend, question, baseline, docs):
            result = self.result(docs)
            result[0]['evidence'] = [{'key': d['key'], 'quote': d['text']} for d in docs]
            return result

        with patch('lab.tracking_reasoning.seed', side_effect=propose):
            first = self.service.start(self.data)
        refs = first['history'][0]['beliefs'][0]['evidence']
        self.assertEqual(len(first['track']['keys']), 3)
        self.store.archive(refs[1]['id'], True)
        self.assertTrue(self.service.get('thread', 'turn')['track']['stale'])

    def test_start_pending_review_pause_and_history(self):
        result = self.start()
        self.assertEqual(result['track']['version'], 1)
        item = self.create('新资料', '新证据')
        self.create('研究摘要', '摘要', 'research:test')
        self.assertEqual(
            [x['id'] for x in self.service.get('thread', 'turn')['track']['pending']], [item['id']]
        )
        data = dict(self.data, expectedVersion=1, versions={item['id']: 1})
        with patch(
            'lab.tracking_reasoning.compare',
            side_effect=lambda backend, question, beliefs, docs: [dict(beliefs[0], status='retained')],
        ):
            result = self.service.review(data)
        self.assertEqual(result['track']['version'], 2)
        self.assertEqual(result['track']['pending'], [])
        self.assertEqual(len(result['history']), 2)
        result = self.service.pause(dict(data, expectedVersion=2, active=False))
        self.assertFalse(result['track']['active'])
        self.assertEqual(len(result['history']), 3)
        with self.assertRaises(ValueError):
            self.service.review(data)

    def test_invalid_quote_and_duplicate_do_not_save(self):
        with patch(
            'lab.tracking_reasoning.seed',
            return_value=[
                {
                    'id': 'x',
                    'kind': 'inference',
                    'text': 'x',
                    'condition': '',
                    'test': '',
                    'reason': '',
                    'status': 'baseline',
                    'evidence': [{'key': 'fake', 'quote': 'x'}],
                }
            ],
        ):
            with self.assertRaises(ValueError):
                self.service.start(self.data)
        self.assertIsNone(self.service.get('thread', 'turn')['track'])
        self.start()
        with self.assertRaises(ValueError):
            self.service.start(self.data)

    def test_qualified_test_survives_storage_and_keeps_history(self):
        self.start()
        item = self.create('补充对照', '补充对照的原文')
        data = dict(self.data, expectedVersion=1, versions={item['id']: 1})

        def qualify(backend, question, beliefs, docs):
            new = next(d for d in docs if d['phase'] == 'new')
            return [
                dict(
                    beliefs[0],
                    status='qualified',
                    test='增加一项对照',
                    evidence=beliefs[0]['evidence'] + [{'key': new['key'], 'quote': new['text']}],
                )
            ]

        with patch('lab.tracking_reasoning.compare', side_effect=qualify):
            result = self.service.review(data)['history']
        self.assertEqual(result[1]['beliefs'][0]['status'], 'qualified')
        self.assertEqual(result[1]['beliefs'][0]['test'], '增加一项对照')
        self.assertEqual(result[0]['beliefs'][0]['test'], '')

    def test_original_turn_required(self):
        self.thread['turns'] = []
        with self.assertRaises(ValueError):
            self.service.start(self.data)

    def test_opaque_keys_groups_and_excluded_content(self):
        a = self.create('a', 'https://arxiv.org/abs/2401.12345v1\nfirst')
        b = self.create('b', 'https://arxiv.org/pdf/2401.12345v2.pdf\nsecond')
        c = self.create('c', 'https://example.com/a?x=1\nthird')
        d = self.create('d', 'https://example.com/a?x=2\nfourth')
        secret = self.create('excluded', 'secret material')
        docs, lookup, _ = self.service._docs([a, c], [b, d], [])
        self.assertEqual([x['key'] for x in docs], ['O1', 'O2', 'N1', 'N2'])
        self.assertEqual(docs[0]['group'], docs[2]['group'])
        self.assertEqual(docs[1]['group'], docs[3]['group'])
        self.assertNotIn(secret['id'], str(docs))
        self.assertNotIn('secret material', str(docs))
        self.assertNotIn(a['id'], str(docs))

    def test_revision_and_archive_are_stale(self):
        self.start()
        self.store.update(self.old['id'], title='changed', tags=[], space='默认空间', revision=1)
        self.assertTrue(self.service.get('thread', 'turn')['track']['stale'])
        new = self.create('new', 'new text')
        with self.assertRaises(ValueError):
            self.service.review(dict(self.data, expectedVersion=1, versions={new['id']: 1}))
        self.store.archive(self.old['id'], True)
        self.assertTrue(self.service.get('thread', 'turn')['track']['stale'])

    def test_concurrent_instances_and_failure_retry(self):
        other = TrackingService(self.workspace)
        with patch(
            'lab.tracking_reasoning.seed',
            side_effect=lambda backend, question, baseline, docs: self.result(docs),
        ):

            def run(service):
                try:
                    service.start(self.data)
                    return True
                except ValueError:
                    return False

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(run, [self.service, other]))
        self.assertEqual(sorted(results), [False, True])
        item = self.create('new', 'new text')
        data = dict(self.data, expectedVersion=1, versions={item['id']: 1})
        with patch('lab.tracking_reasoning.compare', return_value=[]):
            with self.assertRaises(ValueError):
                self.service.review(data)
        self.assertEqual(self.service.get('thread', 'turn')['track']['version'], 1)
        with patch(
            'lab.tracking_reasoning.compare',
            side_effect=lambda backend, question, beliefs, docs: [dict(beliefs[0], status='retained')],
        ):
            self.assertEqual(self.service.review(data)['track']['version'], 2)

    def test_many_batches_retain_first_and_latest_evidence(self):
        self.start()
        for index in range(10):
            item = self.create('new ' + str(index), 'text ' + str(index))
            data = dict(self.data, expectedVersion=index + 1, versions={item['id']: 1})

            def compare(backend, question, beliefs, docs):
                new = next(d for d in docs if d['phase'] == 'new')
                return [
                    dict(
                        beliefs[0],
                        status='revised',
                        evidence=beliefs[0]['evidence'] + [{'key': new['key'], 'quote': new['text']}],
                    )
                ]

            with patch('lab.tracking_reasoning.compare', side_effect=compare):
                result = self.service.review(data)
            snapshot = result['history'][-1]['beliefs']
            self.assertEqual(len(snapshot[0]['evidence']), min(3, index + 2))
            self.assertLessEqual(len(self.service._working(snapshot)[0]['evidence']), 2)
        self.assertEqual(len(result['history']), 11)
        self.assertEqual(result['history'][-1]['beliefs'][0]['evidence'][0]['id'], self.old['id'])
        self.assertEqual(result['history'][-1]['beliefs'][0]['evidence'][-1]['id'], item['id'])
        paused = self.service.pause(dict(self.data, expectedVersion=11, active=False))
        self.assertEqual(paused['history'][-1]['event'], 'pause')
        resumed = self.service.pause(dict(self.data, expectedVersion=12, active=True))
        self.assertEqual(resumed['history'][-1]['event'], 'resume')


if __name__ == '__main__':
    unittest.main()
