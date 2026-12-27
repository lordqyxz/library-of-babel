import json
import unittest
from unittest.mock import patch
from lab.trace_inference import analyze


def item(ident, text):
    return {'id': ident, 'revision': 1, 'title': ident, 'kind': 'paper', 'published': '2024', 'pages': [{'page': 1, 'text': text}]}


class TraceInferenceTests(unittest.TestCase):
    def call(self, rows, items=None, prior=None):
        with patch('lab.trace_inference.semantic_transport.complete', return_value=json.dumps(rows, ensure_ascii=False)):
            return analyze(object(), items or [item('a', '甲句。'), item('b', '乙句。')], prior)

    def test_initial_and_partial_invalid(self):
        rows = {'edges': [{'from': 'D1', 'to': 'D2', 'kind': 'related', 'reason': '相关', 'refs': ['N1.1', 'N2.1']}, {'from': 'D1', 'to': 'D2', 'kind': 'supports', 'reason': '无依据', 'refs': ['N1.1']}], 'claims': [{'id': 'c', 'statement': '可以检验', 'test': '观察结果', 'refs': ['N1.1']}], 'updates': []}
        result = self.call(rows)
        self.assertEqual(result['edges'][0]['evidence'][1]['excerpt'], '乙句。')
        self.assertEqual(result['stats']['discarded']['edges'], 1)
        self.assertEqual(len(result['claims']), 1)

    def test_bad_format(self):
        with patch('lab.trace_inference.semantic_transport.complete', return_value='bad'):
            with self.assertRaises(ValueError):
                analyze(object(), [item('a', '甲。')])

    def test_update(self):
        prior = {'claims': [{'id': 'c', 'statement': '旧判断', 'test': '检验', 'evidence': [{'id': 'old', 'revision': 1, 'page': 1, 'excerpt': '旧句。'}]}], 'edges': []}
        rows = {'edges': [{'from': 'D1', 'to': 'D2', 'kind': 'related', 'reason': '相关', 'refs': ['N1.1', 'O1']}], 'claims': [{'id': 'x', 'statement': '改写', 'test': '测试', 'refs': ['N1.1']}], 'updates': [{'claimId': 'c', 'impact': 'insufficient', 'statement': '尚不足', 'reason': '条件不同', 'refs': ['N1.1']}, {'claimId': 'missing', 'impact': 'support', 'statement': '无效', 'reason': '无效', 'refs': ['N1.1']}]}
        result = self.call(rows, [item('new', '新句。')], prior)
        self.assertEqual(len(result['edges']), 1)
        self.assertEqual(result['updates'][0]['impact'], 'insufficient')
        self.assertEqual(result['claims'], [])
        self.assertEqual(result['stats']['discarded']['updates'], 1)

    def test_multiline_and_references(self):
        from lab.trace_inference import _sentences
        source = item('p', 'First method spans\ntwo lines. Next result is clear.\nReferences\n[1] Unwanted reference.')
        selected = _sentences(source)
        self.assertEqual(selected[0][1], 'First method spans\ntwo lines.')
        self.assertFalse(any('Unwanted' in text for _, text in selected))

    def test_updates_reject_old_and_edges_reject_third_party(self):
        prior = {'claims': [{'id': 'c', 'statement': '旧判断', 'test': '检验',
                            'evidence': [{'id': 'old', 'revision': 1, 'page': 1, 'excerpt': '旧句。'}]}],
                 'edges': [], 'sources': [{'id': 'old', 'title': '旧标题', 'published': '2020', 'kind': 'paper'}]}
        rows = {'edges': [{'from': 'D1', 'to': 'D2', 'kind': 'related', 'reason': '相关',
                           'refs': ['N1.1', 'N2.1', 'O1']}], 'claims': [],
                'updates': [{'claimId': 'c', 'impact': 'support', 'statement': '支持',
                             'reason': '证据', 'refs': ['N1.1', 'O1']}]}
        result = self.call(rows, [item('new1', '新句。'), item('new2', '另一句。')], prior)
        self.assertEqual(result['edges'], [])
        self.assertEqual(result['updates'], [])
        rows['edges'][0]['refs'] = ['N1.1', 'N2.1']
        rows['updates'][0]['refs'] = ['N1.1']
        result = self.call(rows, [item('new1', '新句。'), item('new2', '另一句。')], prior)
        self.assertEqual(len(result['edges']), 1)
        self.assertEqual(result['edges'][0]['from'], 'new1')


if __name__ == '__main__':
    unittest.main()
