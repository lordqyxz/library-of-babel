"""Offline integration of active research with isolated workspace databases."""
import copy
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lab.workspace import Workspace


class ActiveResearchIntegration(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ws = Workspace(self.folder, Mock(), Mock())
        self.old = self.ws.store.create(kind='note', title='Historical study', tags=[],
            pages=[(1, 'The earlier observation described a limited effect in the sample.')],
            url='https://doi.org/10.1234/old')
        self.answer = self.enterContext(patch('lab.qa_evidence.answer', side_effect=self._answer))
        self.enterContext(patch.object(self.ws.semantic_topics, '_backend', return_value=('mock', object())))
        self.plan = self.enterContext(patch('lab.research_reasoning.plan', return_value=['core concept', 'contrary findings']))
        self.synth = self.enterContext(patch('lab.research_reasoning.synthesize', side_effect=self._synthesize))
        self.metadata = self.enterContext(patch('lab.research_sources.lookup_metadata', return_value={
            '10.1234/old': {'authors': ['Original Author'], 'institutions': ['Original University']}}))
        self.discovery = self.enterContext(patch('lab.research_search.discover', side_effect=self._discover))
        self.rows = [self.row(1), self.row(2)]
        self.thread = self.ws.post('/api/knowledge/qa/ask', {'query': 'What is supported?',
            'keys': [self.old['id']], 'versions': {self.old['id']: 1}, 'method': 'bm25', 'generator': ''})['thread']
        self.original_turn = copy.deepcopy(self.thread['turns'][0])
        self.request = {'threadId': self.thread['id'], 'turnId': self.original_turn['id'],
                        'expectedVersion': 0, 'cloudConfirmed': True, 'generator': ''}

    @staticmethod
    def row(n):
        return {'url': f'https://doi.org/10.1234/new{n}', 'title': f'New study {n}',
                'text': f'The later observation {n} described a different effect under specified conditions. ' * 2,
                'published': '2025-01-01', 'authors': [f'New Author {n}'],
                'institutions': [f'New University {n}'], 'provider': 'mock'}

    @staticmethod
    def _answer(ws, data, items, history):
        i = items[0]
        return {'status': 'answered', 'message': '', 'method': 'bm25', 'warnings': [],
                'claims': [{'kind': 'fact', 'text': 'The original observation was limited.',
                            'evidence': [{'id': i['id'], 'revision': i['revision'], 'title': i['title'],
                                          'page': 1, 'excerpt': i['pages'][0]['text']}]}]}

    def _discover(self, queries):
        return copy.deepcopy(self.rows), []

    @staticmethod
    def _synthesize(backend, question, baseline, old, new):
        older = {'key': old[0]['key'], 'quote': old[0]['text']}
        newer = {'key': new[0]['key'], 'quote': new[0]['text']}
        return {'status': 'revised', 'summary': '新观察提示需要修正。', 'evidence': [newer],
                'changes': [{'kind': 'counter', 'text': '新旧观察不同。', 'evidence': [older, newer]}],
                'caveat': '条件可能不同。'}

    def run_research(self, **overrides):
        return self.ws.post('/api/knowledge/qa/research', dict(self.request, **overrides))

    def history(self):
        return self.ws.research_memory.history(self.thread['id'], self.original_turn['id'])

    def test_authorization_plugin_and_persistent_history(self):
        with self.assertRaises(ValueError):
            self.run_research(cloudConfirmed=False)
        self.plan.assert_not_called()
        self.ws.runtime.enable('active_research', False)
        with self.assertRaises(ValueError):
            self.run_research()
        self.plan.assert_not_called()
        self.ws.runtime.enable('active_research', True)
        result = self.run_research()['thread']
        study, = result['turns'][0]['studies']
        self.assertEqual((study['status'], study['version'], study['added']), ('revised', 1, 1))
        self.assertEqual(len(self.ws.store.list_items()), 2)
        self.assertEqual({s['url'] for s in study['sources']}, {self.old['url'], self.rows[0]['url']})
        self.assertEqual({k: v for k, v in result['turns'][0].items() if k != 'studies'}, self.original_turn)
        self.ws.runtime.enable('active_research', False)
        reread = self.ws.get('/api/knowledge/qa', {'id': [self.thread['id']]})['thread']
        self.assertEqual(reread['turns'][0]['studies'], [study])
        self.assertEqual(self.ws.qa.get({})['reviews'], [])

    def test_repeated_version_and_second_research(self):
        self.run_research()
        with self.assertRaises(ValueError):
            self.run_research()
        result = self.run_research(expectedVersion=1)['thread']
        studies = result['turns'][0]['studies']
        self.assertEqual([s['version'] for s in studies], [1, 2])
        self.assertEqual(studies[0]['summary'], self.history()[0]['summary'])
        self.assertEqual(len(self.ws.store.list_items()), 3)

    def test_concurrent_run_rejected(self):
        started, release = threading.Event(), threading.Event()
        def blocked(*args):
            started.set()
            self.assertTrue(release.wait(5))
            return self._discover(*args)
        self.discovery.side_effect = blocked
        errors = []
        def run():
            try:
                self.run_research()
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(started.wait(5))
            with self.assertRaises(ValueError):
                self.run_research()
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(self.history()), 1)

    def test_archived_original_prevents_research(self):
        self.ws.store.archive(self.old['id'], True)
        with self.assertRaises(ValueError):
            self.run_research()
        self.assertEqual(self.history(), [])

    def test_archived_cited_research_source_blocks_next_version(self):
        self.run_research()
        source = next(s for s in self.history()[0]['sources'] if s['url'] == self.rows[0]['url'])
        self.ws.store.archive(source['id'], True)
        self.assertTrue(self.history()[0]['stale'])
        with self.assertRaises(ValueError):
            self.run_research(expectedVersion=1)
        self.assertEqual(len(self.history()), 1)

    def test_scope_changes_during_synthesis_are_not_committed(self):
        def mutate(*args):
            result = self._synthesize(*args)
            self.ws.store.archive(self.old['id'], True)
            return result
        self.synth.side_effect = mutate
        with self.assertRaises(ValueError):
            self.run_research()
        self.assertEqual(self.history(), [])
        self.assertEqual(self.ws.store.list_items(), [])

    def test_forged_quote_does_not_write(self):
        def forged(*args):
            result = self._synthesize(*args)
            result['evidence'][0]['quote'] = 'fabricated quote never in document'
            return result
        self.synth.side_effect = forged
        with self.assertRaises(ValueError):
            self.run_research()
        self.assertEqual(self.history(), [])
        self.assertEqual(len(self.ws.store.list_items()), 1)

    def test_missing_independence_cannot_revise(self):
        self.rows[0]['authors'] = []
        result = self.run_research()['thread']['turns'][0]['studies'][0]
        self.assertNotEqual(result['status'], 'revised')

    def test_transaction_rolls_back_all_cited_documents(self):
        def both(backend, question, baseline, old, new):
            result = self._synthesize(backend, question, baseline, old, new)
            result['changes'][0]['evidence'].append({'key': new[1]['key'], 'quote': new[1]['text']})
            return result
        self.synth.side_effect = both
        ingest = self.ws.research_memory._ingest
        calls = []
        def fail_second(db, doc):
            calls.append(doc['key'])
            if len(calls) == 2:
                raise ValueError('simulated write failure')
            return ingest(db, doc)
        with patch.object(self.ws.research_memory, '_ingest', side_effect=fail_second):
            with self.assertRaises(ValueError):
                self.run_research()
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.history(), [])
        self.assertEqual(len(self.ws.store.list_items()), 1)


if __name__ == '__main__':
    unittest.main()
