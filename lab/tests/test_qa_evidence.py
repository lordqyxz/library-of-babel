import json
import unittest

from lab.qa_evidence import answer


ITEM = {'id': 'a', 'revision': 2, 'title': 'Study', 'pages': [
    {'page': 3, 'text': 'The trial included 42 participants. No benefit was found.'}]}


class Backend:
    cloud = False

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, json.loads(user)))
        return json.dumps(self.replies.pop(0))


class Workspace:
    def __init__(self, replies=(), relevant=True, sources=True):
        self.backend = Backend(replies)
        self.semantic_topics = self
        self.relevant = relevant
        self.sources = sources
        self.requests = []

    def _backend(self, data):
        return data['generator'], self.backend

    def _retrieve(self, data):
        self.requests.append(data)
        return {'method': 'bm25', 'warnings': [],
                'evidenceStatus': 'sufficient' if self.relevant else 'insufficient',
                'evidenceOrder': ['0'] if self.sources else [],
                'sources': {'0': {'id': 'a', 'page': 3, 'text': 'Study\n' + ITEM['pages'][0]['text']}}}


def proposal(text='The trial included 42 participants.', quote='The trial included 42 participants.'):
    return {'status': 'answered', 'claims': [{'text': text, 'kind': 'fact',
            'evidence': [{'ref': 1, 'excerpt': quote}]}]}


class EvidenceTests(unittest.TestCase):
    def run_answer(self, workspace, query='How many participants?', generator='model', history=()):
        return answer(workspace, {'query': query, 'method': 'bm25', 'limit': 3,
                                  'generator': generator}, [ITEM], list(history))

    def test_model_checks_quote_and_independent_review(self):
        ws = Workspace([proposal(), {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False}])
        result = self.run_answer(ws)
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(result['claims'][0]['evidence'][0]['page'], 3)
        self.assertEqual(result['claims'][0]['evidence'][0]['revision'], 2)
        self.assertEqual(len(ws.backend.calls), 2)
        self.assertEqual(ws.requests[0]['generator'], '')

    def test_fake_quote_and_wrong_number_are_discarded(self):
        for row in (proposal(quote='The trial included 99 participants.'),
                    proposal(text='The trial included 99 participants.')):
            ws = Workspace([row])
            self.assertEqual(self.run_answer(ws)['status'], 'insufficient')
            self.assertEqual(len(ws.backend.calls), 1)

    def test_reviewer_rejects_incorrect_negation(self):
        ws = Workspace([proposal('The trial found a benefit.', 'No benefit was found.'),
                        {'verdicts': [{'index': 1, 'supported': False}], 'conflict': False}])
        result = self.run_answer(ws)
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['claims'], [])

    def test_duplicate_verdict_fails_closed(self):
        ws = Workspace([proposal(), {'verdicts': [{'index': 1, 'supported': True},
                                                   {'index': 1, 'supported': False}], 'conflict': False}])
        self.assertEqual(self.run_answer(ws)['status'], 'insufficient')

    def test_cross_language_candidates_do_not_require_lexical_relevance(self):
        ws = Workspace([proposal(), {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False}],
                       relevant=False, sources=False)
        self.assertEqual(self.run_answer(ws, '参与者有多少人？')['status'], 'answered')
        self.assertEqual(ws.backend.calls[0][1]['sources'][0]['page'], 3)

    def test_offline_only_excerpts_and_respects_relevance(self):
        result = self.run_answer(Workspace(), generator='')
        self.assertEqual(result['claims'][0]['kind'], 'excerpt')
        self.assertNotIn('Study\n', result['claims'][0]['text'])
        self.assertEqual(self.run_answer(Workspace(relevant=False), generator='')['status'], 'insufficient')

    def test_followup_uses_prior_question_not_prior_claims(self):
        ws = Workspace()
        history = [{'query': 'What was the trial?', 'claims': [{'text': 'invented secret'}]}]
        self.run_answer(ws, 'What about it?', generator='', history=history)
        self.assertIn('What was the trial?', ws.requests[0]['query'])
        self.assertNotIn('invented secret', ws.requests[0]['query'])
        self.run_answer(ws, 'Who participated?', generator='', history=history)
        self.assertEqual(ws.requests[-1]['query'], 'Who participated?')
        self.assertEqual(self.run_answer(ws, '它呢？', generator='')['status'], 'clarify')

    def test_cloud_confirmation_is_required(self):
        ws = Workspace()
        ws.backend.cloud = True
        with self.assertRaises(ValueError):
            self.run_answer(ws)
        self.assertEqual(ws.requests, [])

    def test_numeric_tokens_preserve_sign_decimals_and_percent(self):
        from lab.qa_evidence import _numbers
        for claimed, evidence in [('5', '15'), ('5%', '5'), ('5', '5%'),
                                  ('-5', '5'), ('1.5', '1.50'), ('+5', '-5')]:
            with self.subTest(claimed=claimed, evidence=evidence):
                self.assertFalse(_numbers(claimed) <= _numbers(evidence))
        self.assertEqual(_numbers('−5.2 ％'), {'-5.2%'})
        self.assertEqual(_numbers('Published in 2005, revised ,2006; value 5.'),
                         {'2005', '2006', '5'})
        self.assertEqual(_numbers('（2005） 5. Next'), {'2005', '5'})
        self.assertFalse(_numbers('2006') <= _numbers('Published in 2005, and reviewed.'))

    def test_punctuation_cannot_hide_unsupported_date(self):
        row = proposal(text='The trial was in 2005.', quote='The trial included 42 participants.')
        ws = Workspace([row])
        self.assertEqual(self.run_answer(ws)['status'], 'insufficient')
        self.assertEqual(len(ws.backend.calls), 1)

    def test_malformed_verdicts_reject_all(self):
        for verdicts in ([{'index': 1, 'supported': 'true'}],
                         [{'index': 1, 'supported': True}, {'index': 9, 'supported': True}],
                         [{'index': True, 'supported': True}]):
            ws = Workspace([proposal(), {'verdicts': verdicts, 'conflict': False}])
            self.assertEqual(self.run_answer(ws)['status'], 'insufficient')

    def test_reviewer_conflict_or_malformed_conflict_never_confirms(self):
        for conflict in (True, 'false', None):
            ws = Workspace([proposal(), {'verdicts': [{'index': 1, 'supported': True}],
                                         'conflict': conflict}])
            result = self.run_answer(ws)
            self.assertEqual(result['status'], 'insufficient')
            self.assertEqual(result['claims'], [])

    def test_reviewer_receives_context_and_other_candidates_without_ids(self):
        item2 = {'id': 'private-uuid', 'revision': 1, 'title': 'Other', 'pages': [
            {'page': 1, 'text': 'The trial had no participants.'}]}
        ws = Workspace([proposal(text='The trial found a benefit.', quote='benefit was found.'),
                        {'verdicts': [{'index': 1, 'supported': False}], 'conflict': True}])
        result = answer(ws, {'query': 'Was there a benefit?', 'generator': 'model',
                             'method': 'bm25', 'limit': 3}, [ITEM, item2], [])
        self.assertEqual(result['status'], 'insufficient')
        review = ws.backend.calls[1][1]
        self.assertIn('No benefit was found.', review['sources'][0]['text'])
        self.assertTrue(any('no participants' in s['text'] for s in review['sources']))
        self.assertNotIn('private-uuid', json.dumps(review))
        self.assertEqual(review['claims'][0]['evidence'][0]['ref'], 1)

    def test_multiturn_ellipsis_and_explicit_initial_subject(self):
        ws = Workspace()
        self.run_answer(ws, '这项研究有什么结果？', generator='')
        self.assertEqual(ws.requests[-1]['query'], '这项研究有什么结果？')
        history = [{'query': '关于火星任务的计划是什么？'}, {'query': '它的预算呢？'},
                   {'query': '什么时候？'}]
        self.run_answer(ws, '在哪里？', generator='', history=history)
        self.assertIn('关于火星任务', ws.requests[-1]['query'])
        self.assertIn('什么时候？', ws.requests[-1]['query'])
        self.assertEqual(self.run_answer(ws, '什么时候？', generator='')['status'], 'clarify')
        self.run_answer(ws, '这个公司何时成立？', generator='', history=history)
        self.assertEqual(ws.requests[-1]['query'], '这个公司何时成立？')

    def test_long_document_does_not_fill_all_candidates(self):
        first = dict(ITEM, pages=[{'page': 1, 'text': 'abcdefghij ' * 1000}])
        second = {'id': 'b', 'revision': 1, 'title': 'Other', 'pages': [
            {'page': 2, 'text': 'A different study is discussed here.'}]}
        from lab.qa_evidence import _candidates
        rows = _candidates({'sources': {}, 'evidenceOrder': []}, [first, second], True)
        self.assertTrue(any(row['id'] == 'b' for row in rows))
        self.assertLessEqual(len(rows), 12)

    def test_source_groups_and_followup_prompt_do_not_expose_identity(self):
        first = dict(ITEM, url='https://doi.org/10.1234/example', origin='')
        second = {'id': 'secret-id-2', 'revision': 1, 'title': 'Second study',
                  'url': 'https://example.org/article', 'origin': 'https://doi.org/10.1234/example',
                  'pages': [{'page': 1, 'text': 'Another version of the study.'}]}
        third = {'id': 'secret-id-3', 'revision': 1, 'title': 'Third study',
                 'url': 'https://example.org/article', 'origin': '',
                 'pages': [{'page': 1, 'text': 'A further report of the study.'}]}
        ws = Workspace([proposal(), {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False}])
        history = [{'query': '这项研究的结果是什么？', 'claims': [{'text': 'private old answer'}]}]
        answer(ws, {'query': '那参与人数呢？', 'generator': 'model', 'method': 'bm25', 'limit': 3},
               [first, second, third], history)
        request = ws.backend.calls[0][1]
        self.assertEqual(request['question'], '那参与人数呢？')
        self.assertEqual(request['context_questions'], ['这项研究的结果是什么？'])
        self.assertEqual({s['group'] for s in request['sources']}, {1})
        serialized = json.dumps(request)
        for private in ('secret-id', 'https://', 'private old answer'):
            self.assertNotIn(private, serialized)
        self.assertIn('同一 group', ws.backend.calls[0][0])
        self.assertIn('同一 group', ws.backend.calls[1][0])

    def test_small_scope_covers_end_and_preserves_table_rows(self):
        from lab.qa_evidence import _candidates
        rows = [('row %03d: values values values\n' % i) for i in range(220)]
        body = ''.join(rows) + 'Last sentence is here.'
        item = dict(ITEM, pages=[{'page': 1, 'text': body}])
        chunks = _candidates({'sources': {}, 'evidenceOrder': []}, [item], True)
        self.assertEqual(''.join(c['text'] for c in chunks), body)
        self.assertIn('Last sentence', chunks[-1]['text'])
        self.assertTrue(all(len(c['text']) <= 1800 for c in chunks))

    def test_month_requires_date_context_and_exact_quote(self):
        from lab.qa_evidence import _date_months, _claims
        self.assertEqual(_date_months('May 4, 2020'), {'5'})
        self.assertEqual(_date_months('May we march forward?'), set())
        source = {'id': 'a', 'revision': 1, 'title': 'T', 'page': 1,
                  'text': 'Published May 4, 2020.'}
        row = {'claims': [{'text': '发表于2020年5月4日。', 'kind': 'fact',
                           'evidence': [{'ref': 1, 'excerpt': source['text']}]}]}
        self.assertEqual(len(_claims(row, [source])), 1)

    def test_followup_with_trailing_instruction_and_partial_rejection(self):
        ws = Workspace()
        self.run_answer(ws, '那参与人数呢？沿用刚才的标准。', generator='',
                        history=[{'query': '这项研究是什么？'}])
        self.assertIn('这项研究是什么？', ws.requests[0]['query'])
        row = proposal()
        row['claims'].append({'text': '共有99人。', 'kind': 'fact',
                              'evidence': [{'ref': 1, 'excerpt': 'The trial included 42 participants.'}]})
        ws = Workspace([row, {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False}])
        result = self.run_answer(ws)
        self.assertEqual(result['status'], 'answered')
        self.assertIn('仅部分', result['message'])

    def test_large_multidocument_candidates_use_correct_page_text(self):
        from lab.qa_evidence import _candidates
        first = dict(ITEM, pages=[{'page': 1, 'text': ('Alpha unique passage. ' * 500)}])
        second = {'id': 'b', 'revision': 1, 'title': 'Other',
                  'pages': [{'page': 2, 'text': ('Beta unique passage. ' * 500)}]}
        rows = _candidates({'sources': {}, 'evidenceOrder': []}, [first, second], True)
        self.assertEqual({row['id'] for row in rows}, {'a', 'b'})
        for row in rows:
            page = first['pages'][0] if row['id'] == 'a' else second['pages'][0]
            self.assertIn(row['text'], page['text'])

    def test_spaced_month_is_accepted_only_as_month_end_to_end(self):
        body = 'The target is September 2031 for the mission.'
        item = dict(ITEM, pages=[{'page': 3, 'text': body}])
        def run(text):
            row = {'status': 'answered', 'claims': [{'text': text, 'kind': 'fact',
                   'evidence': [{'ref': 1, 'excerpt': body}]}]}
            ws = Workspace([row, {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False}],
                           sources=False)
            return answer(ws, {'query': '计划时间？', 'generator': 'model', 'method': 'bm25',
                               'limit': 3}, [item], [])
        self.assertEqual(run('目标是 2031 年 9 月。')['status'], 'answered')
        for text in ('目标是 2031 年 9 月，共 9 次。', '目标是 -9 月。', '目标是 9% 月。'):
            with self.subTest(text=text):
                self.assertEqual(run(text)['status'], 'insufficient')


if __name__ == '__main__':
    unittest.main()
