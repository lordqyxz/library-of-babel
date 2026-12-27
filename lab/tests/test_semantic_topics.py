"""Semantic orchestration tests: synthetic data, temporary databases, no model requests."""
import tempfile
import unittest
import json
import lab
from pathlib import Path
from unittest.mock import Mock, patch

from lab.chat import ChatBackend, ChatError
from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.workspace import Workspace


class SemanticTopicsTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder / 'initialized').touch()
        client = Mock(spec=Ollama, port=11434)
        client.models.return_value = (None, [])
        self.workspace = Workspace(self.folder, Library(client), Newsroom(self.folder, client))
        self.enterContext(patch('lab.topics.today', return_value='2026-10-20'))
        self.enterContext(patch('lab.newsroom.fetch_feeds', side_effect=AssertionError('network')))
        self.local = ChatBackend('synthetic', False, 'http://127.0.0.1:1/v1')
        self.cloud = ChatBackend('synthetic', True, _key='fake-test-key', _provider='openai')
        self.enterContext(patch('lab.semantic_topics.backends', return_value={'local': self.local, 'cloud': self.cloud}))
        self.old = self.create('old', 'old observation was 24 units.', '2024-01-01')
        self.new = self.create('new', 'new observation was 26 units.', '2024-06-01')
        self.source = {'id': self.old['id'], 'revision': 1}
        self.target = {'id': self.new['id'], 'revision': 1}
        self.base = {'id': 'embodied', 'revision': 1, 'generator': 'local', 'cloudConfirmed': False}

    def create(self, title, text, published):
        return self.workspace.store.create(kind='note', title=title, pages=[(1, text)],
                                           tags=['具身智能'], published=published)

    def evidence(self, item):
        return self.workspace.memories._snapshot(item, {}, 'observation')

    def post(self, **fields):
        return self.workspace.post('/api/knowledge/topic/semantic', {**self.base, **fields})

    def baseline(self):
        with patch('lab.semantic_review.propose', return_value={'statement': 'old observation',
                                                                'evidence': [self.evidence(self.old)]}) as model:
            result = self.post(mode='baseline', source=self.source)['baseline']
        self.assertEqual(model.call_count, 1)
        return result

    def test_two_stages_are_read_only_and_validate_sources(self):
        prior = self.baseline()
        result = {'impact': 'limit', 'statement': 'new wording', 'reason': 'compare conditions',
                  'evidence': [self.evidence(self.new)]}
        with patch('lab.semantic_review.revise', return_value=result) as model:
            response = self.post(mode='review', token=prior['token'], materials=[self.target])
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.args[1]['statement'], 'old observation')
        self.assertEqual(response['suggestion'], result)
        view = self.workspace.get('/api/knowledge/topic', {'id': ['embodied']})
        self.assertFalse(view['memories'])
        self.assertEqual(len(self.workspace.catalog()['items']), 2)

    def test_cloud_requires_explicit_confirmation_and_unknown_generator_fails(self):
        with patch('lab.semantic_review.propose') as model:
            with self.assertRaises(ValueError):
                self.post(mode='baseline', source=self.source, generator='cloud')
            with self.assertRaises(ValueError):
                self.post(mode='baseline', source=self.source, generator='missing')
            model.assert_not_called()

    def test_memory_baseline_does_not_call_model_and_version_is_rechecked(self):
        saved = self.workspace.post('/api/knowledge/topic/memory', {
            'id': 'embodied', 'revision': 1, 'statement': 'manual observation', 'reason': '',
            'impact': 'initial', 'evidence': [self.source]})['memory']
        with patch('lab.semantic_review.propose') as model:
            baseline = self.post(mode='baseline', memory={'id': saved['id'], 'revision': 1})['baseline']
            model.assert_not_called()
        self.assertEqual(baseline['memoryId'], saved['id'])
        self.workspace.post('/api/knowledge/topic/memory', {
            'id': 'embodied', 'revision': 1, 'memoryId': saved['id'], 'memoryRevision': 1,
            'statement': 'revised manual observation', 'reason': 'reviewed', 'impact': 'support',
            'evidence': [self.source]})
        with patch('lab.semantic_review.revise') as model, self.assertRaises(ValueError):
            self.post(mode='review', token=baseline['token'], materials=[self.target])
        model.assert_not_called()

    def test_wrong_dates_expiry_scope_and_versions_fail_before_model(self):
        baseline = self.baseline()
        with patch('lab.semantic_review.revise') as model:
            for changes in ({'materials': [self.source]}, {'materials': [self.target] * 2},
                            {'materials': [self.target], 'generator': 'cloud', 'cloudConfirmed': True},
                            {'materials': [self.target], 'id': 'physical'}):
                with self.assertRaises(ValueError):
                    self.post(mode='review', token=baseline['token'], **changes)
            self.workspace.store.update(self.old['id'], title='old', tags=['具身智能'],
                                        space='默认空间', revision=1, text='changed original')
            with self.assertRaises(ValueError):
                self.post(mode='review', token=baseline['token'], materials=[self.target])
            model.assert_not_called()
        self.workspace.semantic_topics.tokens.clear()
        with self.assertRaises(ValueError):
            self.post(mode='review', token=baseline['token'], materials=[self.target])

    def test_changes_during_generation_and_fabricated_evidence_are_rejected(self):
        baseline = self.baseline()
        fake = {**self.evidence(self.new), 'excerpt': 'fabricated'}
        with patch('lab.semantic_review.revise', return_value={'impact': 'support', 'statement': 'x',
                                                               'reason': '', 'evidence': [fake]}):
            with self.assertRaises(ValueError):
                self.post(mode='review', token=baseline['token'], materials=[self.target])
        def change(*args):
            self.workspace.store.update(self.new['id'], title='new', tags=['具身智能'],
                                        space='默认空间', revision=1, text='changed newer')
            return {'impact': 'insufficient', 'statement': 'old observation', 'reason': '', 'evidence': []}
        with patch('lab.semantic_review.revise', side_effect=change), self.assertRaises(ValueError):
            self.post(mode='review', token=baseline['token'], materials=[self.target])

    def test_model_errors_are_redacted_and_insufficient_cannot_rewrite(self):
        baseline = self.baseline()
        with patch('lab.semantic_review.revise', side_effect=RuntimeError('secret synthetic payload')):
            with self.assertRaises(ValueError) as caught:
                self.post(mode='review', token=baseline['token'], materials=[self.target])
            self.assertNotIn('secret', str(caught.exception))
        with patch('lab.semantic_review.revise', return_value={'impact': 'insufficient', 'statement': 'rewritten',
                                                               'reason': '', 'evidence': []}):
            with self.assertRaises(ValueError):
                self.post(mode='review', token=baseline['token'], materials=[self.target])

    def test_real_semantic_functions_with_fake_model_and_ephemeral_secrets(self):
        responses = [
            json.dumps({'statement': '旧记录为24单位。', 'references': [{'source': 1, 'sentence': 1}]}),
            json.dumps({'impact': 'limit', 'statement': '新记录需要核查条件。',
                        'reason': '新记录与旧记录的条件需要核查。',
                        'references': [{'source': 1, 'sentence': 1}]}),
        ]
        with patch('lab.chat.ChatBackend.complete', side_effect=responses) as model:
            baseline = self.post(mode='baseline', source=self.source, generator='cloud',
                                 cloudConfirmed=True)['baseline']
            self.assertNotIn('fake-test-key', repr(self.workspace.semantic_topics.tokens))
            result = self.post(mode='review', token=baseline['token'], materials=[self.target],
                               generator='cloud', cloudConfirmed=True)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(result['suggestion']['evidence'][0]['excerpt'], self.new['pages'][0]['text'])
        self.assertNotIn('fake-test-key', repr(result))

    def test_token_expiry_eviction_and_generator_removal(self):
        with patch('lab.semantic_topics.monotonic', return_value=100):
            baseline = self.baseline()
        with patch('lab.semantic_topics.monotonic', return_value=1900):
            with self.assertRaisesRegex(ValueError, '失效'):
                self.post(mode='review', token=baseline['token'], materials=[self.target])
        with patch('lab.semantic_topics.monotonic', return_value=100):
            baseline = self.baseline()
            with patch('lab.semantic_topics.backends', return_value={}):
                with self.assertRaisesRegex(ValueError, '不可用'):
                    self.post(mode='review', token=baseline['token'], materials=[self.target])

    def test_token_limit_and_missing_date(self):
        from lab.semantic_topics import MAX_TOKENS
        cache = self.workspace.semantic_topics
        with patch('lab.semantic_topics.monotonic', return_value=100):
            first = cache._put({'value': 0})
            for i in range(MAX_TOKENS):
                cache._put({'value': i})
            self.assertEqual(len(cache.tokens), MAX_TOKENS)
            with self.assertRaises(ValueError):
                cache._get(first)
        unknown = self.create('undated', 'another observation.', '')
        baseline = self.baseline()
        with patch('lab.semantic_review.revise') as model, self.assertRaises(ValueError):
            self.post(mode='review', token=baseline['token'],
                      materials=[{'id': unknown['id'], 'revision': 1}])
        model.assert_not_called()

    def test_model_status_is_safe_and_distinct_from_format_errors(self):
        with patch('lab.chat.ChatBackend.complete', side_effect=ChatError(
                '生成模型请求失败（HTTP 401），请检查模型和服务配置。')):
            with self.assertRaisesRegex(ValueError, 'HTTP 401'):
                self.post(mode='baseline', source=self.source)
        with patch('lab.chat.ChatBackend.complete', return_value='bad response'):
            with self.assertRaisesRegex(ValueError, '格式或引用无效'):
                self.post(mode='baseline', source=self.source)

    def test_baseline_source_changed_while_model_runs_is_rejected(self):
        def change(*args):
            self.workspace.store.update(self.old['id'], title='old', tags=['具身智能'],
                                        space='默认空间', revision=1, text='new text')
            return {'statement': 'old observation', 'evidence': [self.evidence(self.old)]}
        with patch('lab.semantic_review.propose', side_effect=change), self.assertRaises(ValueError):
            self.post(mode='baseline', source=self.source)
        self.assertFalse(self.workspace.semantic_topics.tokens)

    def test_insufficient_addition_requires_verified_new_evidence_and_preserves_history(self):
        saved = self.workspace.post('/api/knowledge/topic/memory', {
            'id': 'embodied', 'revision': 1, 'statement': '旧记录需要核查。', 'reason': '',
            'impact': 'initial', 'evidence': [self.source]})['memory']
        baseline = self.post(mode='baseline', memory={'id': saved['id'], 'revision': 1})['baseline']
        value = {'impact': 'insufficient', 'statement': '旧记录需要核查。', 'reason': '保留原判断。',
                 'evidence': [self.evidence(self.new)], 'addition': '新记录补充了观察条件。'}
        with patch('lab.semantic_review.revise', return_value=value):
            result = self.post(mode='review', token=baseline['token'], materials=[self.target])['suggestion']
        self.assertEqual(result['addition'], value['addition'])
        self.assertEqual(result['statement'], value['statement'])
        current = self.workspace.get('/api/knowledge/topic', {'id': ['embodied']})['memories'][0]
        self.assertEqual((current['revision'], current['history'][0]['statement']), (1, '旧记录需要核查。'))
        self.assertEqual(len(current['history']), 1)

        bad = [
            {**value, 'impact': 'limit'},
            {**value, 'evidence': []},
            {**value, 'evidence': [{**self.evidence(self.new), 'excerpt': 'fabricated'}]},
            {**value, 'addition': 'x' * 601},
            {**value, 'addition': 'English only'},
            {**value, 'addition': '中文\x00坏字符'},
            {**value, 'statement': '不同判断'},
        ]
        for candidate in bad:
            with self.subTest(candidate=candidate), patch('lab.semantic_review.revise', return_value=candidate):
                with self.assertRaises(ValueError):
                    self.post(mode='review', token=baseline['token'], materials=[self.target])
        with patch('lab.semantic_review.revise', return_value={**value, 'addition': '  '}):
            self.assertNotIn('addition', self.post(mode='review', token=baseline['token'],
                                                  materials=[self.target])['suggestion'])

    def test_study_source_binds_mode_and_passes_all_prior_fields(self):
        engine = Mock()
        engine.propose.return_value = {'statement': '预期结果将可复现。', 'observation': '旧实验得到初步结果。',
                                       'falsifier': '若测试结果未复现则推翻。',
                                       'evidence': [self.evidence(self.old)]}
        engine.revise.return_value = {'impact': 'limit', 'statement': '预测仍需限制条件。',
                                      'reason': '新实验补充了条件。', 'evidence': [self.evidence(self.new)]}
        with patch.object(lab, 'paper_review', engine, create=True):
            with patch('lab.semantic_topics.monotonic', return_value=100):
                baseline = self.post(mode='baseline', source=self.source, study=True)['baseline']
                self.assertEqual(baseline['observation'], engine.propose.return_value['observation'])
                self.assertEqual(baseline['falsifier'], engine.propose.return_value['falsifier'])
                with self.assertRaises(ValueError):
                    self.post(mode='review', token=baseline['token'], materials=[self.target])
                engine.revise.assert_not_called()
                result = self.post(mode='review', token=baseline['token'], materials=[self.target], study=True)
                self.assertEqual(result['suggestion'], engine.revise.return_value)
                context = engine.revise.call_args.args[1]
                self.assertEqual(set(context), {'statement', 'evidence', 'observation', 'falsifier'})
                self.assertEqual(context['falsifier'], baseline['falsifier'])
            with patch('lab.semantic_topics.monotonic', return_value=1900), self.assertRaises(ValueError):
                self.post(mode='review', token=baseline['token'], materials=[self.target], study=True)
        self.assertEqual(engine.propose.call_count, 1)
        self.assertEqual(engine.revise.call_count, 1)
        self.assertFalse(self.workspace.get('/api/knowledge/topic', {'id': ['embodied']})['memories'])

    def test_study_memory_and_invalid_modes_do_not_invent_fields_or_call_model(self):
        memory = self.workspace.post('/api/knowledge/topic/memory', {
            'id': 'embodied', 'revision': 1, 'statement': '人工判断', 'reason': '',
            'impact': 'initial', 'evidence': [self.source]})['memory']
        engine = Mock()
        engine.revise.return_value = {'impact': 'insufficient', 'statement': '人工判断',
                                      'reason': '依据不足', 'evidence': []}
        with patch.object(lab, 'paper_review', engine, create=True):
            with self.assertRaises(ValueError):
                self.post(mode='baseline', source=self.source, study='true')
            with self.assertRaises(ValueError):
                self.post(mode='baseline', source=self.source, study=True, generator='cloud')
            baseline = self.post(mode='baseline', memory={'id': memory['id'], 'revision': 1},
                                 study=True)['baseline']
            self.assertNotIn('observation', baseline)
            self.assertNotIn('falsifier', baseline)
            engine.propose.assert_not_called()
            self.post(mode='review', token=baseline['token'], materials=[self.target], study=True)
            self.assertEqual(set(engine.revise.call_args.args[1]), {'statement', 'evidence'})
            engine.revise.return_value['addition'] = '不得混入补充。'
            with self.assertRaises(ValueError):
                self.post(mode='review', token=baseline['token'], materials=[self.target], study=True)
        current = self.workspace.get('/api/knowledge/topic', {'id': ['embodied']})['memories'][0]
        self.assertEqual((current['revision'], current['history'][0]['statement']), (1, '人工判断'))

    def test_study_rejects_incomplete_prediction_and_changed_sources(self):
        engine = Mock()
        engine.propose.return_value = {'statement': '预测有效。', 'observation': '旧实验。',
                                       'falsifier': '', 'evidence': [self.evidence(self.old)]}
        with patch.object(lab, 'paper_review', engine, create=True):
            with self.assertRaises(ValueError):
                self.post(mode='baseline', source=self.source, study=True)
            engine.propose.return_value['falsifier'] = '如果条件不满足则推翻。'
            baseline = self.post(mode='baseline', source=self.source, study=True)['baseline']
            self.workspace.store.update(self.old['id'], title='old', tags=['具身智能'],
                                        space='默认空间', revision=1, text='changed original')
            with self.assertRaises(ValueError):
                self.post(mode='review', token=baseline['token'], materials=[self.target], study=True)
            engine.revise.assert_not_called()

    def test_study_real_paper_review_with_fake_model(self):
        responses = [
            json.dumps({'statement': '在相同条件下，预测旧观察相比对照更稳定。',
                        'observation': '旧实验记录了观察结果。',
                        'falsifier': '复测若未见差异则预测不成立。',
                        'references': [{'source': 1, 'sentence': 1}]}),
            json.dumps({'impact': 'insufficient', 'reason': '新材料不足以验证预测，保留原预测。',
                        'references': []}),
        ]
        with patch('lab.chat.ChatBackend.complete', side_effect=responses) as model:
            prior = self.post(mode='baseline', source=self.source, study=True)['baseline']
            result = self.post(mode='review', token=prior['token'], materials=[self.target], study=True)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(result['suggestion']['impact'], 'insufficient')
        self.assertEqual(result['suggestion']['statement'], prior['statement'])
        self.assertNotIn('addition', result['suggestion'])

    def test_study_requires_matching_mode_and_rechecks_file_date_revision(self):
        ordinary = self.baseline()
        engine = Mock()
        with patch.object(lab, 'paper_review', engine, create=True):
            with self.assertRaises(ValueError):
                self.post(mode='review', token=ordinary['token'], materials=[self.target], study=True)
            engine.revise.assert_not_called()
            item = self.workspace.store.create(kind='file', title='study.pdf', tags=['具身智能'],
                                               pages=[(1, 'A synthetic paper observation.')])
            item = self.workspace.store.update(item['id'], title=item['title'], tags=item['tags'],
                                               space=item['space'], revision=1, published='2024-01-01')
            engine.propose.return_value = {'statement': '预测将保持稳定。', 'observation': '旧实验记录了观察。',
                                           'falsifier': '如果测试失败则不成立。',
                                           'evidence': [self.evidence(item)]}
            baseline = self.post(mode='baseline', study=True,
                                 source={'id': item['id'], 'revision': item['revision']})['baseline']
            self.workspace.store.update(item['id'], title=item['title'], tags=item['tags'],
                                        space=item['space'], revision=2, published='2024-02-01')
            with self.assertRaises(ValueError):
                self.post(mode='review', study=True, token=baseline['token'], materials=[self.target])
            engine.revise.assert_not_called()


if __name__ == '__main__':
    unittest.main()
