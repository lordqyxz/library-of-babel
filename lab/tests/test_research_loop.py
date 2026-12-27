"""Replay research through installed SDKs with local model and discovery fixtures."""

import json
import unittest
from unittest.mock import Mock, patch

from lab import agent_loop, dsh_bridge, kernel, pi_bridge, research_loop


class ResearchLoopTests(unittest.TestCase):
    def setUp(self):
        self.old = [
            {
                'key': 'O1',
                'id': 'original',
                'url': 'https://doi.org/10.1234/early',
                'title': 'First source',
                'text': 'Earlier work measured performance on a test rig.',
                'authors': ['First Author'],
                'institutions': ['First Lab'],
                'published': '2024-02-01',
            }
        ]
        self.new = {
            'url': 'https://doi.org/10.1234/later',
            'title': 'New source',
            'text': 'Later measurements used a different test rig and cannot settle the earlier question.',
            'authors': ['Second Author'],
            'institutions': ['Second Lab'],
            'published': '2025-01-01',
            'provider': 'mock',
        }
        self.queries = ['test rig evaluation', 'performance limitations']
        self.summary = {
            'status': 'uncertain',
            'summary': '测量条件不同，尚不能直接比较。',
            'evidence': [{'key': 'N1', 'quote': 'a different test rig'}],
            'changes': [],
            'caveat': '需要核对测量条件。',
        }
        self.backend = Mock()
        self.backend.complete.side_effect = [
            json.dumps(value, ensure_ascii=False)
            for value in (self.queries, self.summary, {'summary': True, 'caveat': True, 'changes': []})
        ]
        self.search = self.enterContext(
            patch(
                'lab.research_search.discover',
                return_value=(
                    [dict(self.new, url='https://example.org/unsupported'), self.new],
                    ['部分来源超时'],
                ),
            )
        )
        self.enterContext(patch('lab.research_sources.lookup_metadata', return_value={}))
        self.enterContext(patch.object(pi_bridge, 'complete', side_effect=AssertionError('nested Pi')))
        self.enterContext(patch.object(dsh_bridge, 'complete', side_effect=AssertionError('nested DSH')))

    def investigate(self, studies=None):
        return research_loop.investigate(
            self.backend,
            '新测量能否复现？',
            ['需要复核原有结论'],
            self.old,
            studies or [],
            True,
            {'versions': {'original': 1}},
        )

    def replay(self, engine):
        if engine != 'native' and not agent_loop._SDKS[engine].available():
            self.skipTest(f'Local {engine} SDK unavailable')
        with patch.object(agent_loop, 'run', wraps=agent_loop.run) as drive, kernel.execution(engine) as parent:
            result, old, new, queries, warnings = self.investigate()
            self.assertEqual(kernel.current_kernel(), engine)
            self.assertEqual(parent['calls'], 3)  # planning, synthesis, verification
            self.assertEqual(drive.call_count, 1)
            self.assertEqual(drive.call_args.args[:3], (engine, '新测量能否复现？', ['search']))
            self.assertEqual(drive.call_args.kwargs['max_turns'], 2)
        self.search.assert_called_once_with(self.queries)
        self.assertEqual(queries, self.queries)
        self.assertEqual(result, self.summary)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]['url'], self.new['url'])
        self.assertEqual(new[0]['key'], 'N1')
        self.assertNotEqual(old[0]['group'], new[0]['group'])
        self.assertTrue(new[0]['independent'])
        self.assertEqual(warnings[0], '部分来源超时')
        self.assertIn('最多五份原始材料', warnings[1])
        payloads = [json.loads(call.args[1]) for call in self.backend.complete.call_args_list]
        self.assertNotIn('discovered', payloads[0])
        self.assertEqual(payloads[1]['discovered'][0]['text'], self.new['text'])
        self.assertEqual(payloads[2]['draft'], self.summary)

    def test_native(self):
        self.replay('native')

    def test_real_pi_sdk(self):
        self.replay('pi')

    def test_real_dsh_sdk(self):
        self.replay('dsh')

    def test_no_new_documents_skips_assessment_but_keeps_plan_count(self):
        studies = [{'sources': [{'url': self.new['url'].upper()}]}]
        with kernel.execution('native') as state, self.assertRaisesRegex(ValueError, '去重后'):
            self.investigate(studies)
        self.assertEqual(state['calls'], 1)
        self.assertEqual(self.backend.complete.call_count, 1)

    def test_empty_discovery_skips_assessment(self):
        self.search.return_value = [], []
        with self.assertRaisesRegex(ValueError, '公开文献检索'):
            self.investigate()
        self.assertEqual(self.backend.complete.call_count, 1)

    def test_overlapping_source_warning_preserved(self):
        self.old.append(dict(self.old[0], key='O2', id='previous', title='Earlier follow-up'))
        _, _, _, _, warnings = self.investigate([{'sources': []}])
        self.assertIn('复查署名时发现来源重叠，不作为独立验证：Earlier follow-up', warnings)

    def test_nested_transport_restores_parent_on_model_failure(self):
        self.backend.complete.side_effect = OSError('offline')
        with kernel.execution('dsh') as parent:
            with self.assertRaises(OSError), kernel.direct_model_calls():
                self.assertEqual(kernel.current_kernel(), 'native')
                kernel.complete('system', 'text', self.backend.complete)
            self.assertEqual(kernel.current_kernel(), 'dsh')
            self.assertEqual(parent['calls'], 1)


if __name__ == '__main__':
    unittest.main()
