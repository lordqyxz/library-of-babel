import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from lab.knowledge import KnowledgeStore
from lab.qa_service import QAService, _terms


class FakeWorkspace:
    def __init__(self, folder):
        self.store = KnowledgeStore(Path(folder) / 'knowledge.sqlite3')
        self.semantic_topics = types.SimpleNamespace(_backend=self.backend)

    def backend(self, data):
        if data.get('generator') == 'cloud' and data.get('cloudConfirmed') is not True:
            raise ValueError('需要确认云端发送')
        return data['generator'], None

    def _scope(self, data):
        items = self.store.get_many(data['keys'])
        if data['versions'] != {i['id']: i['revision'] for i in items}:
            raise ValueError('版本已变化')
        return {'items': items}


def response(workspace, data, items, history):
    item = items[0]
    return {'status': 'answered', 'message': '回答', 'method': 'bm25', 'warnings': [], 'claims': [{'text': 'Atlas9 控制性能', 'kind': 'fact', 'evidence': [{'id': item['id'], 'title': item['title'], 'revision': item['revision'], 'page': item['pages'][0]['page'], 'excerpt': item['pages'][0]['text']}]}]}


class QATest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = FakeWorkspace(self.tmp.name)
        self.item = self.create('Atlas9 performance', 'Atlas9 真实测试资料')
        self.service = QAService(self.ws, self.tmp.name)
        self.patcher = patch('lab.qa_evidence.answer', side_effect=response)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def create(self, title, text, tags=None):
        return self.ws.store.create(kind='note', title=title, pages=[(1, text)], tags=tags or ['robot'])

    def request(self):
        return {'query': 'Atlas9 性能如何？', 'keys': [self.item['id']], 'versions': {self.item['id']: 1}, 'method': 'bm25', 'generator': ''}

    def confirm(self, thread, resolve=False, index=0):
        return self.service.confirm({'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': index, 'resolveReview': resolve})['thread']

    def test_persistence_and_scope(self):
        t = self.service.ask(self.request())['thread']
        self.assertEqual(QAService(self.ws, self.tmp.name).get({'id': [t['id']]})['thread']['id'], t['id'])
        with self.assertRaises(ValueError):
            self.service.ask(dict(self.request(), threadId=t['id'], parentId='wrong'))
        with self.assertRaises(ValueError):
            self.service.ask(dict(self.request(), versions={}))
        with self.assertRaises(ValueError):
            self.service.ask(dict(self.request(), generator='cloud'))

    def test_fake_evidence_rejected(self):
        def fake(ws, data, items, history):
            result = response(ws, data, items, history)
            result['claims'][0]['evidence'][0]['excerpt'] = '伪造的原文'
            return result
        with patch('lab.qa_evidence.answer', side_effect=fake):
            with self.assertRaises(ValueError):
                self.service.ask(self.request())

    def test_changed_before_confirm(self):
        t = self.service.ask(self.request())['thread']
        self.ws.store.archive(self.item['id'], True)
        with self.assertRaises(ValueError):
            self.confirm(t)

    def test_review_and_irrelevant(self):
        t = self.confirm(self.service.ask(self.request())['thread'])
        self.create('Unrelated cooking', 'unrelated recipes')
        self.assertEqual(self.service.get({})['reviews'], [])
        added = self.create('Atlas9 update', 'Atlas9 新实验')
        r = self.service.get({})['reviews'][0]
        self.assertEqual(r['changes'][0]['id'], added['id'])
        payload = {'threadId': t['id'], 'turnId': t['turns'][0]['id'], 'index': 0, 'method': 'bm25', 'generator': '', 'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in r['changes']]}
        new = self.service.review(payload)['thread']
        self.assertEqual(len(self.service.get({})['reviews']), 1)
        self.confirm(new, resolve=True)
        self.assertEqual(self.service.get({})['reviews'], [])
        with self.assertRaises(ValueError):
            self.service.review(payload)

    def test_draft_requires_same_versions_and_changes(self):
        self.confirm(self.service.ask(self.request())['thread'])
        self.create('Atlas9 later', 'Atlas9 后续记录')
        reminder = self.service.get({})['reviews'][0]
        anchor = {k: reminder[k] for k in ('threadId', 'turnId', 'index')}
        changes = [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]
        result = self.service.review(dict(anchor, changes=changes))['thread']
        listing = QAService(self.ws, self.tmp.name).get({})
        self.assertEqual(listing['reviews'][0]['draftId'], result['id'])
        self.assertEqual([t['id'] for t in listing['threads'] if t['isReview']], [result['id']])
        self.create('Atlas9 correction', 'Atlas9 补录')
        self.assertNotIn('draftId', self.service.get({})['reviews'][0])
        with self.assertRaises(ValueError):
            self.confirm(result, resolve=True)

    def test_modified_during_answer_and_archived_review(self):
        def changes(ws, data, items, history):
            result = response(ws, data, items, history)
            ws.store.archive(self.item['id'], True)
            return result
        with patch('lab.qa_evidence.answer', side_effect=changes):
            with self.assertRaises(ValueError):
                self.service.ask(self.request())
        self.ws.store.archive(self.item['id'], False)
        item = self.ws.store.get(self.item['id'])
        request = dict(self.request(), versions={item['id']: item['revision']})
        t = self.confirm(self.service.ask(request)['thread'])
        self.ws.store.archive(item['id'], True)
        reviews = self.service.get({})['reviews']
        self.assertEqual(reviews[0]['changes'][0]['kind'], 'archived')
        self.assertTrue(self.service.get({'id': [t['id']]})['thread']['stale'])

    def test_baseline_before_confirmation(self):
        thread = self.service.ask(self.request())['thread']
        added = self.create('Atlas9 later', 'Atlas9 新内容')
        self.confirm(thread)
        self.assertEqual(self.service.get({})['reviews'][0]['changes'][0]['id'], added['id'])

    def test_non_target_confirmation_does_not_resolve(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        self.create('Atlas9 later', 'Atlas9 新内容')
        review = self.service.get({})['reviews'][0]
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0, 'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in review['changes']]}
        def multiple(ws, data, items, history):
            result = response(ws, data, items, history)
            result['claims'].append(dict(result['claims'][0], text='另一项'))
            return result
        with patch('lab.qa_evidence.answer', side_effect=multiple):
            result = self.service.review(payload)['thread']
        self.confirm(result, index=1)
        self.assertEqual(len(self.service.get({})['reviews']), 1)
        self.assertFalse(result['turns'][0]['reviewResolved'])
        resolved = self.confirm(result, resolve=True, index=0)
        self.assertTrue(resolved['turns'][0]['reviewResolved'])
        original = self.service.get({'id': [thread['id']]})['thread']['turns'][0]['claims'][0]
        self.assertTrue(original['superseded'])
        self.assertEqual(original['text'], thread['turns'][0]['claims'][0]['text'])
        self.assertEqual(self.service.get({})['reviews'], [])
        self.create('Atlas9 newer', 'Atlas9 新记录')
        reviews = self.service.get({})['reviews']
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]['threadId'], result['id'])

    def test_model_does_not_hold_transaction_and_confirmation_survives(self):
        thread = self.service.ask(self.request())['thread']
        started, finish = threading.Event(), threading.Event()
        def slow(ws, data, items, history):
            started.set()
            self.assertTrue(finish.wait(5))
            return response(ws, data, items, history)
        results = []
        def ask():
            try:
                results.append(self.service.ask(dict(self.request(), threadId=thread['id'], parentId=thread['turns'][0]['id'])))
            except Exception as exc:
                results.append(exc)
        with patch('lab.qa_evidence.answer', side_effect=slow):
            worker = threading.Thread(target=ask)
            worker.start()
            self.assertTrue(started.wait(5))
            self.confirm(thread)
            finish.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(results[0], dict)
        self.assertTrue(results[0]['thread']['turns'][0]['claims'][0]['confirmed'])

    def test_generic_terms_do_not_trigger_and_bad_scope(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        self.create('NASA performance analysis', 'performance analysis experiment independent')
        self.assertEqual(self.service.get({})['reviews'], [])
        for bad in ([{}], [123], [], ['x', 'x']):
            with self.assertRaises(ValueError):
                self.service.ask(dict(self.request(), keys=bad))
        for bad in ('wrong', [], [3]):
            with self.assertRaises(ValueError):
                self.service.get({'id': bad})

    def test_numbered_entities_and_overlapping_names(self):
        for name in ('Voyager 2', 'Gemini IV', 'Protocol IX'):
            with self.subTest(name=name):
                self.assertTrue(_terms('Earlier ' + name) & _terms(name + ' later'))
        for left, right in (('Voyager 2', 'Voyager 1'), ('Gemini IV', 'Gemini V'),
                            ('Protocol IX', 'Protocol X'), ('Voyager 2021', 'Voyager 2021')):
            with self.subTest(left=left, right=right):
                self.assertFalse(_terms(left) & _terms(right))
        self.assertTrue(_terms('New Hubble Space Telescope survey') & _terms('Hubble Space Telescope result'))
        self.assertFalse(_terms('Hubble Space Telescope') & _terms('James Webb Space Telescope'))

    def test_long_text_has_bounded_windows_and_terms(self):
        long_names = ' '.join('Name' + chr(97 + i // 26 % 26) + chr(97 + i % 26) for i in range(80_000))
        terms = _terms(long_names)
        self.assertTrue(any(term.startswith('name:') for term in terms))
        self.assertLessEqual(len(terms), 8192)
        self.assertTrue(all(len(term[5:].split()) <= 5 for term in terms if term.startswith('name:')))
        chinese = ''.join(chr(0x4e00 + (i * 997 % 20000)) for i in range(300_000))
        self.assertLessEqual(len(_terms(chinese)), 8192)

    def test_empty_reviews_skip_snapshot_and_candidates_are_cached(self):
        self.service.ask(self.request())
        with patch.object(self.ws.store, 'stream_snapshot', side_effect=AssertionError('unexpected full read')):
            self.assertEqual(self.service.get({})['reviews'], [])
        first = self.service.ask(self.request())['thread']
        second = self.service.ask(self.request())['thread']
        self.confirm(first)
        self.confirm(second)
        self.create('Atlas9 update', 'Atlas9 新实验')
        with patch('lab.qa_service._terms', wraps=_terms) as extract:
            reviews = self.service.get({})['reviews']
        self.assertEqual(len(reviews), 2)
        self.assertEqual(sum(call.args[0] == 'Atlas9 update Atlas9 新实验' for call in extract.call_args_list), 1)

    def test_numbered_entity_and_doi_trigger_reviews(self):
        item = self.ws.store.create(kind='note', title='Voyager 2 report',
                                    pages=[(1, 'Voyager 2 observations')], tags=[],
                                    url='https://doi.org/10.1234/example.7')
        request = dict(self.request(), keys=[item['id']], versions={item['id']: 1}, query='Voyager 2')
        thread = self.confirm(self.service.ask(request)['thread'])
        other = self.create('Voyager 1 observations', 'Voyager 1 unrelated')
        self.assertEqual(self.service.get({})['reviews'], [])
        match = self.create('Voyager 2 new data', 'Voyager 2 results')
        same = self.ws.store.create(kind='note', title='Independent title',
                                    pages=[(1, 'Different report text')], tags=[],
                                    url='https://doi.org/10.1234/EXAMPLE.7')
        review = self.service.get({})['reviews'][0]
        self.assertEqual({c['id'] for c in review['changes']}, {match['id'], same['id']})
        self.assertNotIn(other['id'], {c['id'] for c in review['changes']})
        self.assertIn('同一来源标识', review['reason'])

    def test_concurrent_parent(self):
        t = self.service.ask(self.request())['thread']
        data = dict(self.request(), threadId=t['id'], parentId=t['turns'][0]['id'])
        results = []
        def run():
            try:
                self.service.ask(data)
                results.append('ok')
            except ValueError:
                results.append('conflict')
        workers = [threading.Thread(target=run) for _ in range(2)]
        for worker in workers: worker.start()
        for worker in workers: worker.join()
        self.assertCountEqual(results, ['ok', 'conflict'])


if __name__ == '__main__':
    unittest.main()
