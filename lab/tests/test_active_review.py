"""Compact review integration uses only synthetic material and temporary databases."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from lab.active_review import MAX_CONTEXT, MAX_EVIDENCE, MAX_MATERIALS, _later, build
from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.review import assess as real_assess, extract_claim as real_extract_claim
from lab.workspace import Workspace


def claim(item):
    page = item['pages'][0]
    return {'statement': page['text'], 'excerpt': page['text'], 'page': page['page'], 'reason': '可核对的原文。'}


def assess(statement, evidence, item):
    text = item['pages'][0]['text']
    if 'middle' not in text or not any('old' in e['excerpt'] for e in evidence):
        return None
    return {'excerpt': text, 'page': item['pages'][0]['page'], 'match': '需要核对实验条件。',
            'signal': 'limit', 'priority': 75}


class ActiveReviewTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder / 'initialized').touch()
        self.engine = Mock(spec=Ollama, port=11434)
        self.workspace = Workspace(self.folder, Library(self.engine), Newsroom(self.folder, self.engine))
        self.enterContext(patch('lab.topics.today', return_value='2026-10-20'))
        self.enterContext(patch('lab.review.extract_claim', side_effect=claim))
        self.enterContext(patch('lab.review.assess', side_effect=assess))
        self.enterContext(patch('lab.newsroom.fetch_feeds', side_effect=AssertionError('network forbidden')))

    def create(self, title, text, published=''):
        return self.workspace.store.create(kind='note', title=title, pages=[(1, text)],
                                           tags=['具身智能'], published=published)

    def compact(self):
        return self.workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})

    def memory(self, items):
        return self.workspace.post('/api/knowledge/topic/memory', {
            'id': 'embodied', 'revision': 1, 'statement': '旧判断', 'reason': '', 'impact': 'initial',
            'evidence': [{'id': i['id'], 'revision': i['revision']} for i in items],
        })['memory']

    def test_read_only_proposals_and_unrelated_later_evidence(self):
        old = self.create('old', 'old task observation', '2024-01-01')
        mid = self.create('mid', 'middle task observation', '2024-06-01')
        late = self.create('late', 'unrelated late observation', '2025-01-01')
        unknown = self.create('unknown', 'unknown task observation')
        before = self.workspace.catalog()
        first = self.compact()
        self.assertEqual(first['reviewScope']['scanned'], 4)
        by_id = {p['evidence']['id']: p for p in first['proposals']}
        self.assertEqual(set(by_id), {old['id'], mid['id'], late['id'], unknown['id']})
        self.assertEqual(by_id[old['id']]['statement'], old['pages'][0]['text'])
        self.assertEqual(by_id[old['id']]['pending'][0]['id'], mid['id'])
        self.assertEqual(by_id[unknown['id']]['pending'], [])
        self.assertEqual(self.workspace.catalog(), before)
        self.assertEqual(first['memories'], [])
        saved = self.memory([old, late])
        after = self.compact()
        self.assertNotIn(old['id'], {p['evidence']['id'] for p in after['proposals']})
        self.assertNotIn(late['id'], {p['evidence']['id'] for p in after['proposals']})
        entry = next(m for m in after['memories'] if m['id'] == saved['id'])
        self.assertEqual([p['id'] for p in entry['pending']], [mid['id']])
        self.assertEqual((entry['pending'][0]['signal'], entry['pending'][0]['priority']), ('limit', 75))
        self.assertIn(entry['pending'][0]['excerpt'], mid['pages'][0]['text'])
        self.assertNotIn('proposals', self.workspace.get('/api/knowledge/topic', {'id':['embodied']}))
        self.engine.models.assert_not_called()

    def test_revision_change_does_not_require_fabricated_time(self):
        item = self.create('old', 'old task observation')
        memory = self.memory([item])
        updated = self.workspace.store.update(item['id'], title='old', tags=['具身智能'],
                                              space='默认空间', revision=1, text='new version text')
        result = self.compact()
        entry = next(m for m in result['memories'] if m['id'] == memory['id'])
        pending, = entry['pending']
        self.assertEqual((pending['id'], pending['revision'], pending['signal']),
                         (updated['id'], 2, 'insufficient'))
        self.assertIn(pending['excerpt'], updated['pages'][0]['text'])
        self.assertTrue(entry['history'][0]['evidence'][0]['stale'])
        self.assertNotIn(item['id'], {p['evidence']['id'] for p in result['proposals']})

    def test_untrusted_helper_output_is_not_used(self):
        self.create('old', 'old task observation', '2024-01-01')
        self.create('mid', 'middle task observation', '2024-06-01')
        with patch('lab.review.assess', return_value={'page': 1, 'excerpt': 'fabricated', 'match': 'x',
                                                     'priority': 99, 'signal': 'conflict'}):
            result = self.compact()
        self.assertTrue(all(not p['pending'] for p in result['proposals']))
        with patch('lab.review.extract_claim', return_value={'statement': 'fabricated', 'excerpt': 'fabricated',
                                                             'page': 1, 'reason': 'x'}):
            self.assertEqual(self.compact()['proposals'], [])

    def test_scope_is_bounded_and_all_scanned_candidates_remain(self):
        for i in range(MAX_MATERIALS + 3):
            day = (datetime(2024, 1, 1) + timedelta(days=i)).date().isoformat()
            self.create(str(i), f'observation {i}', day)
        result = self.compact()
        self.assertEqual(result['reviewScope']['total'], MAX_MATERIALS + 3)
        self.assertEqual(result['reviewScope']['scanned'], MAX_MATERIALS)
        self.assertEqual(len(result['proposals']), MAX_MATERIALS)

    def test_real_review_functions_through_compact_endpoint(self):
        old_text = "\u6e29\u5ba4\u756a\u8304\u5728\u6a21\u62df\u6761\u4ef6\u4e0b\u6d4b\u5f97\u53f6\u7247\u6e29\u5ea6\u4e3a 24\u2103\u3002"
        new_text = "\u6e29\u5ba4\u756a\u8304\u5728\u5b9e\u5730\u6761\u4ef6\u4e0b\u6d4b\u5f97\u53f6\u7247\u6e29\u5ea6\u4e3a 26\u2103\u3002"
        old = self.create('old observation', old_text, '2024-01-01')
        new = self.create('new observation', new_text, '2024-06-01')
        with patch('lab.review.extract_claim', real_extract_claim), patch('lab.review.assess', real_assess):
            result = self.compact()
        proposal = next(p for p in result['proposals'] if p['evidence']['id'] == old['id'])
        pending = next(p for p in proposal['pending'] if p['id'] == new['id'])
        self.assertEqual(proposal['statement'], old_text)
        self.assertEqual((pending['signal'], pending['page']), ('limit', 1))
        self.assertGreaterEqual(pending['priority'], 60)
        self.assertIn(pending['excerpt'], new_text)
        self.engine.models.assert_not_called()

    def test_strict_temporal_comparisons(self):
        self.assertFalse(_later({'published': ''}, {'published':'2024-01-01T00:00:00+08:00'}))
        self.assertFalse(_later({'published':'2024-01-01T12:00:00+08:00'}, {'published':'2024-01-01T00:00:00+08:00'}))
        self.assertTrue(_later({'published':'2024-01-01T12:00:00+08:00'}, {'published':'2024-01-01T09:00:00+08:00'}))
        self.assertTrue(_later({'published':'2024-01-02T00:00:00+08:00'}, {'published':'2024-01-01T00:00:00+08:00'}))

    def test_context_is_ephemeral_and_never_uses_a_new_revision(self):
        old = self.create('old', 'old task observation ' + 'x' * 5000, '2024-01-01')
        self.create('mid', 'middle task observation', '2024-06-01')
        self.memory([old])
        seen = []
        def inspect(statement, evidence, item):
            seen.append(evidence[0].copy())
            return assess(statement, evidence, item)
        with patch('lab.review.assess', side_effect=inspect):
            result = self.compact()
        self.assertTrue(any(len(e.get('context', '')) == MAX_CONTEXT for e in seen))
        self.assertNotIn('context', str(result))
        self.workspace.store.update(old['id'], title='old', tags=['具身智能'],
                                    space='默认空间', revision=1, text='new version text')
        seen.clear()
        with patch('lab.review.assess', side_effect=inspect):
            self.compact()
        stale = [e for e in seen if e['id'] == old['id'] and e['revision'] == 1]
        self.assertTrue(stale)
        self.assertTrue(all('context' not in e for e in stale))

    def test_current_evidence_bounds_assessments_and_history_is_deduplicated(self):
        old = self.create('old', 'old task observation', '2024-01-01')
        new = self.create('mid', 'middle task observation', '2024-06-01')
        saved = self.memory([old])
        self.workspace.post('/api/knowledge/topic/memory', {
            'id': 'embodied', 'revision': 1, 'memoryId': saved['id'], 'memoryRevision': 1,
            'statement': '旧判断', 'reason': '复核', 'impact': 'support',
            'evidence': [{'id': old['id'], 'revision': old['revision']}],
        })
        with patch('lab.review.assess', side_effect=assess) as called:
            result = self.compact()
        relevant = [call for call in called.call_args_list
                    if call.args[1][0]['id'] == old['id'] and call.args[2]['id'] == new['id']]
        self.assertEqual(len(relevant), 1)
        self.assertEqual(len(result['memories'][0]['history']), 2)
        self.assertEqual(result['memories'][0]['pending'][0]['id'], new['id'])
        self.assertEqual(MAX_EVIDENCE, 20)

    def test_archived_evidence_has_no_context(self):
        old = self.create('old', 'old task observation', '2024-01-01')
        self.create('mid', 'middle task observation', '2024-06-01')
        self.memory([old])
        self.workspace.store.archive(old['id'], True)
        seen = []
        def inspect(statement, evidence, item):
            seen.append(evidence[0].copy())
            return assess(statement, evidence, item)
        with patch('lab.review.assess', side_effect=inspect):
            self.compact()
        archived = [e for e in seen if e['id'] == old['id']]
        self.assertTrue(archived)
        self.assertTrue(all('context' not in e for e in archived))

    def test_comparisons_are_limited_to_twenty_current_evidence_snapshots(self):
        old = [self.create('old ' + str(i), 'old task observation ' + str(i), '2024-01-01')
               for i in range(MAX_EVIDENCE + 2)]
        new = self.create('mid', 'middle task observation', '2024-06-01')
        snapshots = [self.workspace.memories._snapshot(item, {}, 'old') for item in old]
        memories = [{'history': [{'statement': 'old', 'evidence': snapshots}], 'pending': []}]
        materials = [{'item': new}]
        with patch('lab.review.assess', side_effect=assess) as called:
            _, scope = build(materials, memories, self.workspace.store, '2026-10-20',
                             self.workspace.memories._snapshot)
        self.assertEqual(called.call_count, MAX_EVIDENCE)
        self.assertEqual(scope['scanned'], 1)

    def test_ties_sort_by_explainable_metadata_not_random_ids(self):
        self.create('zeta', 'same task observation', '2024-01-01')
        self.create('alpha', 'same task observation', '2024-01-01')
        proposals = self.compact()['proposals']
        self.assertEqual([p['evidence']['title'] for p in proposals], ['alpha', 'zeta'])


if __name__ == '__main__':
    unittest.main()
