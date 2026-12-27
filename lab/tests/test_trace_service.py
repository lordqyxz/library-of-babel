import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab.trace_service import TraceService


class Store:
    def __init__(self):
        self.items = {key: {'id': key, 'revision': 1, 'title': key, 'kind': 'paper',
                            'published': day, 'archived': False, 'pages': []}
                      for key, day in [('a', '2020-01-01'), ('b', '2021-01-01')]}

    def get(self, key):
        return self.items[key].copy()


class Topics:
    def __init__(self):
        self.off = []
        self.allowed = ['a', 'b']

    def unfollowed(self):
        return [{'id': key} for key in self.off]

    def view(self, focus, with_baselines=False):
        return {'materials': [{'item': {'id': key}} for key in self.allowed]}


class Models:
    def _backend(self, data):
        return data['generator'], object()

    def _model_error(self, error):
        raise ValueError('模型调用失败') from None


class Workspace:
    def __init__(self):
        self.store, self.topics, self.semantic_topics = Store(), Topics(), Models()


class TraceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Workspace()
        self.service = TraceService(self.workspace, Path(self.temp.name))
        self.data = {'focus': 'f', 'items': [{'id': 'a', 'revision': 1}],
                     'cutoff': '2020-12-31', 'generator': 'mock', 'cloudConfirmed': True}

    def test_frozen_baseline_reused_after_restart(self):
        baseline = {'edges': [], 'claims': [], 'updates': [], 'stats': {}}
        later = {'edges': [], 'claims': [], 'updates': [], 'stats': {}}
        with patch('lab.trace_service.trace_inference.analyze', side_effect=[baseline, later]) as call:
            first = self.service.run(self.data)
            self.data['items'].append({'id': 'b', 'revision': 1})
            service = TraceService(self.workspace, Path(self.temp.name))
            second = service.run(self.data)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(first['baselineHash'], second['baselineHash'])
        self.assertEqual(call.call_args.kwargs['prior'], second['baseline'])
        self.assertEqual(service.get('f')['trace'], second)

    def test_failed_later_preserves_latest_and_baseline(self):
        baseline = {'edges': [], 'claims': [], 'updates': [], 'stats': {}}
        with patch('lab.trace_service.trace_inference.analyze', return_value=baseline):
            first = self.service.run(self.data)
        self.data['items'].append({'id': 'b', 'revision': 1})
        with patch('lab.trace_service.trace_inference.analyze', side_effect=RuntimeError('private')):
            with self.assertRaisesRegex(ValueError, '模型调用失败'):
                self.service.run(self.data)
        self.assertEqual(self.service.get('f')['trace'], first)
        with patch('lab.trace_service.trace_inference.analyze', return_value=baseline) as call:
            self.service.run(self.data)
            self.assertEqual(call.call_count, 1)

    def test_range_versions_dates_and_stale_get(self):
        baseline = {'edges': [], 'claims': [], 'updates': [], 'stats': {}}
        with patch('lab.trace_service.trace_inference.analyze', return_value=baseline):
            self.service.run(self.data)
        self.workspace.store.items['a']['revision'] = 2
        self.assertIsNone(self.service.get('f')['trace'])
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.workspace.store.items['a']['revision'] = 1
        self.workspace.topics.allowed = []
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.workspace.topics.allowed = ['a']
        self.workspace.topics.off = ['f']
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.workspace.topics.off = []
        self.data['cutoff'] = '2020-02-30'
        with self.assertRaises(ValueError):
            self.service.run(self.data)

    def test_concurrent_edit_detected_after_generation(self):
        def change(*args, **kwargs):
            self.workspace.store.items['a']['revision'] = 2
            return {'edges': [], 'claims': [], 'updates': [], 'stats': {}}
        with patch('lab.trace_service.trace_inference.analyze', side_effect=change):
            with self.assertRaises(ValueError):
                self.service.run(self.data)
        self.assertIsNone(self.service.get('f')['trace'])


if __name__ == '__main__':
    unittest.main()
