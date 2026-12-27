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


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {'id': 'a', 'revision': 2, 'title': 'Early', 'published': '2021-03-01',
             'pages': [{'page': 1, 'text': 'Adults in setting A had a positive result.'}]},
            {'id': 'b', 'revision': 1, 'title': 'Later', 'published': '2023-05-01',
             'pages': [{'page': 1, 'text': 'Children in setting B had a negative result.'}]},
        ]
        self.rows = [
            {'text': 'Adults in setting A had a positive result.', 'kind': 'fact',
             'evidence': [{'ref': 1, 'excerpt': self.items[0]['pages'][0]['text']}]},
            {'text': 'Children in setting B had a negative result.', 'kind': 'fact',
             'evidence': [{'ref': 2, 'excerpt': self.items[1]['pages'][0]['text']}]},
        ]

    def run_case(self, proposal_label, review_label, status='answered', supported=(True, True)):
        ws = Workspace([{'status': status, 'assessment': proposal_label, 'claims': self.rows},
                        {'verdicts': [{'index': i + 1, 'supported': v} for i, v in enumerate(supported)],
                         'conflict': review_label == 'conflict', 'assessment': review_label}], sources=False)
        result = answer(ws, {'query': 'What did the studies find?', 'generator': 'model'}, self.items, [])
        return result, ws

    def test_agreed_relations_and_metadata(self):
        for label in ('conditional', 'updated', 'conflict'):
            with self.subTest(label=label):
                result, ws = self.run_case(label, label)
                self.assertEqual(result['assessment'], label)
                self.assertEqual(result['status'], 'conflict' if label == 'conflict' else 'answered')
                self.assertEqual(ws.backend.calls[0][1]['sources'][0]['published'], '2021-03-01')
                self.assertEqual(result['claims'][1]['evidence'][0]['published'], '2023-05-01')
                self.assertIn('仅凭发表日期', ws.backend.calls[0][0])
                self.assertIn('发表日期先后本身不能证明', ws.backend.calls[1][0])

    def test_inconsistent_label_is_not_exposed_and_claims_survive(self):
        result, _ = self.run_case('conflict', 'conditional')
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['assessment'], '')
        self.assertEqual(result['claims'], [])

    def test_rejected_evidence_cannot_confirm_relation(self):
        result, _ = self.run_case('updated', 'updated', supported=(True, False))
        self.assertEqual(result['assessment'], '')
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(len(result['claims']), 1)
        self.assertTrue(result['warnings'])

    def test_reverse_date_order_does_not_drive_classification(self):
        self.items[0]['published'], self.items[1]['published'] = (
            self.items[1]['published'], self.items[0]['published'])
        result, ws = self.run_case('updated', 'conditional')
        self.assertEqual(result['assessment'], '')
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(ws.backend.calls[1][1]['sources'][0]['published'], '2023-05-01')

    def test_duplicate_evidence_cannot_establish_relationship(self):
        self.rows[1] = dict(self.rows[0])
        result, _ = self.run_case('conflict', 'conflict')
        self.assertEqual(result['assessment'], '')
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['claims'], [])

    def test_same_source_cannot_establish_conflict(self):
        self.items[0]['url'] = self.items[1]['url'] = 'https://example.org/same'
        result, _ = self.run_case('conflict', 'conflict')
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['assessment'], '')
        result, _ = self.run_case('conditional', 'conditional')
        self.assertEqual(result['assessment'], 'conditional')
        result, _ = self.run_case('updated', 'updated')
        self.assertEqual(result['assessment'], 'updated')

    def test_publication_datetime_is_normalized_and_invalid_dates_omitted(self):
        from lab.qa_evidence import _publication_date
        for value in ('2021-03-01T12:34:56Z', '2021-03-01 12:34:56+08:00'):
            self.assertEqual(_publication_date(value), '2021-03-01')
        for value in ('2021-02-29', '2021-13-01T12:34:56', '2021-03-01garbage', None):
            self.assertEqual(_publication_date(value), '')
        self.items[0]['published'] = '2021-03-01T12:34:56Z'
        self.items[1]['published'] = '2021-02-29'
        result, ws = self.run_case('', '')
        sources = ws.backend.calls[0][1]['sources']
        self.assertEqual(sources[0]['published'], '2021-03-01')
        self.assertEqual(sources[1]['published'], '')
        self.assertEqual(result['claims'][0]['evidence'][0]['published'], '2021-03-01')
        self.assertIn('不把问题中的日期当成事件日期', ws.backend.calls[0][0])
        self.assertIn('不能将问题中的日期当成事件日期', ws.backend.calls[1][0])

    def test_single_sided_possible_conflict_cannot_be_confirmed(self):
        result, _ = self.run_case('conflict', '', supported=(True, False))
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['claims'], [])
        result, _ = self.run_case('', 'conflict', supported=(True, False))
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['claims'], [])

    def test_wrong_refusal_keeps_reviewed_claims(self):
        result, ws = self.run_case('', '', status='insufficient')
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(len(result['claims']), 2)
        self.assertIn('仅部分', result['message'])
        self.assertEqual(len(ws.backend.calls), 2)

    def test_metadata_date_cannot_support_invented_numeric_fact(self):
        from lab.qa_evidence import _claims
        source = dict(self.items[0], page=1, text=self.items[0]['pages'][0]['text'])
        row = {'claims': [{'text': 'There were 2021 adults.', 'kind': 'fact',
                           'evidence': [{'ref': 1, 'excerpt': source['text']}]}]}
        self.assertEqual(_claims(row, [source]), [])
        row['claims'][0]['text'] = '发表于2021-03-01。'
        self.assertEqual(len(_claims(row, [source])), 1)
        row['claims'][0]['text'] = '发表于2021-03-01，共2021人。'
        self.assertEqual(_claims(row, [source]), [])


class NumericEquivalenceTests(unittest.TestCase):
    def check(self, claim, quote, published=''):
        from lab.qa_evidence import _claims
        source = {'id': 'a', 'revision': 1, 'title': 'T', 'page': 1,
                  'text': quote, 'published': published}
        proposal = {'claims': [{'text': claim, 'kind': 'fact',
                               'evidence': [{'ref': 1, 'excerpt': quote}]}]}
        return bool(_claims(proposal, [source]))

    def test_abbreviated_month_requires_date_and_does_not_allow_count(self):
        self.assertTrue(self.check('日期是2020年10月4日。', 'It happened Oct. 4, 2020.'))
        self.assertTrue(self.check('日期是2020年9月。', 'It happened Sept. 2020.'))
        self.assertFalse(self.check('共10次。', 'It happened Oct. 4, 2020.'))
        self.assertFalse(self.check('2020年10月。', 'Octopus 2020 study.'))

    def test_small_numbers_and_chinese_quantity(self):
        self.assertTrue(self.check('共有3人。', 'There were three participants.'))
        self.assertTrue(self.check('共有三人。', 'There were 3 participants.'))
        self.assertFalse(self.check('共有四人。', 'There were three participants.'))
        self.assertFalse(self.check('共有13人。', 'There were three participants.'))
        self.assertTrue(self.check('共有十二人。', 'There were 12 participants.'))
        self.assertFalse(self.check('There were four participants.', 'There were three participants.'))

    def test_exact_thousands_and_ten_thousand(self):
        self.assertTrue(self.check('数量为2万人。', 'The count was 20,000 people.'))
        self.assertTrue(self.check('数量为20000人。', 'The count was 2万人。'))
        self.assertTrue(self.check('数量为25000人。', '数量为2.5万人。'))
        self.assertFalse(self.check('数量为2万人。', 'The count was 20,001 people.'))
        self.assertFalse(self.check('数量为2万人。', 'The count was 20,00 people.'))
        self.assertFalse(self.check('数量为2万人。', 'The rate was 20,000%.'))

    def test_indefinite_words_do_not_create_or_require_counts(self):
        for claim in ('一项研究发现有变化。', '一篇报道提到有变化。', '一组数据显示有变化。',
                      '同一个模型有变化。', '第一轮有变化。'):
            with self.subTest(claim=claim):
                self.assertTrue(self.check(claim, 'A study reports a change.'))
        for quote in ('One of the reports mentions a change.', 'One day the result changed.'):
            with self.subTest(quote=quote):
                self.assertFalse(self.check('共有1个告警。', quote))
        self.assertFalse(self.check('共有一项。', 'A study reports a change.'))
        self.assertTrue(self.check('共有一项。', 'There was 1 item.'))

    def test_scale_invalid_numbers_and_signs_do_not_bypass_check(self):
        self.assertFalse(self.check('共有3人。', '资料报告3万人。'))
        self.assertTrue(self.check('共有30000人。', '资料报告3万人。'))
        self.assertFalse(self.check('共有3万人。', '资料报告3人。'))
        self.assertFalse(self.check('共有20,00人。', '资料报告20,00人。'))
        self.assertFalse(self.check('变化为+3。', '资料报告变化为3。'))
        self.assertFalse(self.check('变化为3。', '资料报告变化为+3。'))
        self.assertFalse(self.check('变化为3%。', '资料报告变化为3。'))

    def test_differences_are_not_freely_derived(self):
        self.assertFalse(self.check('差值是3米。', '甲为8米，乙为5米。'))
        self.assertFalse(self.check('差值是3米。', '长度为8米，重量为5千克。'))
        self.assertTrue(self.check('差值是3米。', '长度差值为3米。'))

    def test_publication_metadata_is_not_event_date(self):
        self.assertTrue(self.check('报道于2020年10月。', 'The report describes a test.', '2020-10-04'))
        self.assertTrue(self.check('2020年发生了试验。', 'The test occurred this year.', '2020-10-04'))
        self.assertFalse(self.check('2020年发生了试验。', 'The test occurred earlier.', '2020-10-04'))
        self.assertFalse(self.check('发生于2020年10月。', 'The test occurred earlier.', '2020-10-04'))
        self.assertFalse(self.check('报道于2020年10月，共2020次。', 'The report describes a test.', '2020-10-04'))

    def test_identity_is_not_a_count(self):
        quote = 'The report describes the same equipment.'
        for classifier in ('台', '组', '套', '次', '年', '个'):
            with self.subTest(classifier=classifier):
                self.assertTrue(self.check('同一' + classifier + '设备发生变化。', quote))
        for claim in ('仅一台设备。', '共有一台设备。', '一台设备。'):
            with self.subTest(claim=claim):
                self.assertFalse(self.check(claim, quote))
        self.assertTrue(self.check('一台设备。', 'There was 1 unit.'))

    def test_report_subject_publication_month_and_period(self):
        quote = 'The report describes a test.'
        for claim in ('该报道于2020年十月上旬发布。', '通报在2020年10月上旬公布。',
                      '公告于2020年十月发布。'):
            with self.subTest(claim=claim):
                self.assertTrue(self.check(claim, quote, '2020-10-04'))
        for claim in ('该报道于2021年十月上旬发布。', '该报道于2020年十一月上旬发布。',
                      '该报道于2020年十月中旬发布。', '试验于2020年十月上旬发生。',
                      '该报道于2020年十月上旬发布，共2020台。'):
            with self.subTest(claim=claim):
                self.assertFalse(self.check(claim, quote, '2020-10-04'))
        self.assertTrue(self.check('通报于2020年10月中旬发布。', quote, '2020-10-11'))
        self.assertTrue(self.check('公告于2020年10月下旬发布。', quote, '2020-10-21'))
        from lab.qa_evidence import _claims
        sources = [dict(id='a', revision=1, title='A', page=1, text=quote, published='2020-10-04'),
                   dict(id='b', revision=1, title='B', page=1, text='Another report describes a test.', published='2021-01-01')]
        row = {'claims': [{'text': '该报道于2020年十月上旬发布。', 'kind': 'fact',
                           'evidence': [{'ref': 1, 'excerpt': quote},
                                        {'ref': 2, 'excerpt': sources[1]['text']}]}]}
        self.assertEqual(_claims(row, sources), [])

    def test_report_time_without_year_is_narrow(self):
        quote = 'The report describes a test.'
        for claim in ('九月中旬报道时，结果已公布。', '在9月中旬的通报中提及结果。',
                      '九月中旬通报时提及结果。', '九月中旬的报道中提及结果。'):
            with self.subTest(claim=claim):
                self.assertTrue(self.check(claim, quote, '2020-09-15'))
        for claim in ('九月上旬报道时提及结果。', '十月中旬报道时提及结果。',
                      '2021年九月中旬报道时提及结果。', '二〇二一年九月中旬报道时提及结果。',
                      '十九月中旬报道时提及结果。', '九月中旬发生试验。',
                      '九月中旬报道时共有九台。'):
            with self.subTest(claim=claim):
                self.assertFalse(self.check(claim, quote, '2020-09-15'))
        from lab.qa_evidence import _claims
        sources = [dict(id='a', revision=1, title='A', page=1, text=quote, published='2020-09-15'),
                   dict(id='b', revision=1, title='B', page=1, text='Another report.', published='2020-10-15')]
        proposal = {'claims': [{'text': '九月中旬报道时提及结果。', 'kind': 'fact',
                                'evidence': [{'ref': 1, 'excerpt': quote},
                                             {'ref': 2, 'excerpt': 'Another report.'}]}]}
        self.assertEqual(_claims(proposal, sources), [])

    def test_all_number_verb_is_explicit_count(self):
        self.assertTrue(self.check('共有三台。', 'All three are instruments.'))
        self.assertTrue(self.check('共有五台。', 'All five have sensors.'))
        self.assertTrue(self.check('All three are instruments.', 'There were 3 units.'))
        self.assertFalse(self.check('共有四台。', 'All three are instruments.'))
        self.assertFalse(self.check('共有三台。', 'Three instruments were considered.'))
        self.assertFalse(self.check('共有三台。', 'All three may be instruments.'))

    def test_version_names_require_complete_cited_passage(self):
        for name in ('WidgetNet-5', 'VLA8', 'Dataset-10k'):
            self.assertTrue(self.check(name + '发布。', 'The ' + name + ' system was released.'))
            self.assertFalse(self.check(name + '有5台。', 'The ' + name + ' system was released.'))
        for claim, quote in (('WidgetNet-5发布。', 'The WidgetNet-50 system was released.'),
                             ('WidgetNet-5发布。', 'The XWidgetNet-5 system was released.'),
                             ('WidgetNet-5发布。', 'The WidgetNet-5X system was released.'),
                             ('m5发布。', 'The m5 system was released.'),
                             ('WidgetNet-5发布。', 'The WidgetNet-5+2 system was released.')):
            self.assertFalse(self.check(claim, quote))
        self.assertFalse(self.check('结果为-5。', 'The WidgetNet-5 system was released.'))
        from lab.qa_evidence import _claims
        sources = [dict(id='a', revision=1, title='WidgetNet-5', page=1,
                        text='A report describes the system. WidgetNet-5 was released.', published=''),
                   dict(id='b', revision=1, title='Other', page=1,
                        text='WidgetNet-5 was released.', published='')]
        def proposal(refs):
            return {'claims': [{'text': 'WidgetNet-5发布。', 'kind': 'fact', 'evidence': refs}]}
        excerpt = {'ref': 1, 'excerpt': 'A report describes the system.'}
        result = _claims(proposal([excerpt]), sources)
        self.assertEqual(result[0]['evidence'][0]['excerpt'], 'A report describes the system. WidgetNet-5')
        sources[0]['text'] = 'A report describes the system.'
        self.assertEqual(_claims(proposal([excerpt]), sources), [])
        sources[0]['text'] += ' ' * 401 + 'WidgetNet-5'
        self.assertEqual(_claims(proposal([excerpt]), sources), [])
        sources[0]['text'] = 'A report describes the system. WidgetNet-5.7'
        self.assertEqual(_claims(proposal([excerpt]), sources), [])
        sources[0]['text'] = 'A report describes the system. 98 units for WidgetNet-5.'
        claim = proposal([excerpt])
        claim['claims'][0]['text'] = 'WidgetNet-5 发布了98台。'
        self.assertEqual(_claims(claim, sources), [])
        self.assertTrue(self.check('T8发布。', 'The T8 system was released.'))
        self.assertFalse(self.check('T8有8台。', 'The T8 system was released.'))

    def test_full_publication_date_requires_matching_context(self):
        quote = 'A statement describes a test.'
        self.assertTrue(self.check('4月8日发表的声明提及试验。', quote, '2020-04-08'))
        self.assertTrue(self.check('2020年4月8日发布的通告提及试验。', quote, '2020-04-08'))
        for claim in ('2021年4月8日发表的声明。', '5月8日发表的声明。',
                      '4月9日发表的声明。', '4月8日发生试验。',
                      '4月8日发表的声明提到8台。'):
            self.assertFalse(self.check(claim, quote, '2020-04-08'))

    def test_referenced_source_group_count_and_retry(self):
        from lab.qa_evidence import _claims
        sources = [dict(id='a', revision=1, title='A', page=1, text='First statement.', published=''),
                   dict(id='b', revision=1, title='B', page=1, text='Second statement.', published='')]
        refs = [{'ref': 1, 'excerpt': sources[0]['text']}, {'ref': 2, 'excerpt': sources[1]['text']}]
        def check(claim, evidence=refs):
            return _claims({'claims': [{'text': claim, 'kind': 'fact', 'evidence': evidence}]}, sources)
        self.assertTrue(check('两份声明均提及结果。'))
        self.assertTrue(check('两份声明均提及结果。'))
        self.assertTrue(check('两篇文章都提及结果。'))
        self.assertFalse(check('三份声明均提及结果。'))
        self.assertFalse(check('两台设备均有变化。'))
        self.assertFalse(check('两份声明均提及结果。', [refs[0], refs[0]]))
        self.assertFalse(_claims({'claims': [{'text': '两份声明均提及结果。', 'kind': 'fact',
                                               'evidence': refs}]}, sources, {'a': 1, 'b': 1}))
        sources[0]['url'] = sources[1]['url'] = 'https://example.org/shared'
        self.assertFalse(check('两份声明均提及结果。'))

    def test_prompt_scopes_conflicts_and_preserves_atomic_claims(self):
        ws = Workspace([proposal(), {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False}])
        answer(ws, {'query': 'How many participants?', 'generator': 'model'}, [ITEM], [])
        generation, review = ws.backend.calls
        self.assertIn('按分句分别输出', generation[0])
        self.assertIn('模型版本也必须有原文引用', generation[0])
        self.assertIn('其他研究的不同结论本身不否定这一转述', review[0])
        self.assertIn('其他情形仍须严格检查冲突', review[0])
        self.assertEqual(len(ws.backend.calls), 2)


class AssessmentRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from lab import qa_evidence
        cls.module = qa_evidence

    def test_uncertainty_units_and_signed_bounds(self):
        self.assertTrue(self.check_claim('误差为±2分钟。', 'Error of plus or minus 2 minutes.'))
        self.assertTrue(self.check_claim('误差为±2秒。', 'Error of ±2 seconds.'))
        self.assertFalse(self.check_claim('误差为±2秒。', 'Error of plus or minus 2 minutes.'))
        self.assertFalse(self.check_claim('误差为±2分钟。', 'Duration was 2 minutes.'))
        self.assertFalse(self.check_claim('误差为±2%。', 'Duration was plus or minus 2 minutes.'))

    def test_claim_budget_has_room_for_a_comparison(self):
        row = proposal()['claims'][0]
        candidate = dict(ITEM, text=ITEM['pages'][0]['text'], page=1)
        self.assertEqual(len(self.module._claims({'claims': [row] * 9}, [candidate])), 9)
        with self.assertRaises(ValueError):
            self.module._claims({'claims': [row] * 13}, [candidate])

    def check_claim(self, text, quote, published=''):
        candidate = {'id': 'a', 'revision': 1, 'title': 'T', 'page': 1,
                     'text': quote, 'published': published}
        proposal = {'claims': [{'text': text, 'kind': 'fact',
                                'evidence': [{'ref': 1, 'excerpt': quote}]}]}
        return bool(self.module._claims(proposal, [candidate]))

    def test_only_enum_with_colon_explanation_recovers(self):
        for raw, expected in [('conditional：条件不一样', 'conditional'),
                              ('updated: later observation', 'updated'),
                              ('conflict: opposite evidence', 'conflict')]:
            self.assertEqual(self.module._assessment(raw), expected)
        for raw in ('conditional maybe', 'conditionalish: text', 'not conflict: text',
                    'CONFLICT: text', 'conflict:', 'conflict；text', 'unknown: conflict', None):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.module._assessment(raw)

    def test_long_label_recovers_but_review_is_still_strict(self):
        row = proposal()
        row['assessment'] = 'conditional：私密解释不能显示'
        review = {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False,
                  'assessment': 'conditional: private explanation'}
        ws = Workspace([row, review])
        result = self.module.answer(ws, {'query': 'How many participants?', 'generator': 'model'}, [ITEM], [])
        self.assertEqual(result['status'], 'answered')
        self.assertNotIn('解释', json.dumps(result, ensure_ascii=False))
        self.assertNotIn('explanation', json.dumps(result))
        review['verdicts'][0]['supported'] = 'true'
        ws = Workspace([row, review])
        self.assertEqual(self.module.answer(ws, {'query': 'How many participants?', 'generator': 'model'},
                                            [ITEM], [])['status'], 'insufficient')

    def test_recovered_relation_still_requires_consistency_and_sources(self):
        row = proposal()
        row['claims'].append({'text': 'No benefit was found.', 'kind': 'fact',
                              'evidence': [{'ref': 1, 'excerpt': 'No benefit was found.'}]})
        row['assessment'] = 'conditional: explanation'
        review = {'verdicts': [{'index': 1, 'supported': True}, {'index': 2, 'supported': True}],
                  'conflict': False, 'assessment': 'conditional：另一段说明'}
        ws = Workspace([row, review])
        result = self.module.answer(ws, {'query': 'What did the trial find?', 'generator': 'model'}, [ITEM], [])
        self.assertEqual(result['assessment'], 'conditional')
        self.assertNotIn('explanation', json.dumps(result))
        row['status'], row['assessment'] = 'conflict', 'conflict: claimed disagreement'
        review.update(conflict=True, assessment='conflict：说明')
        ws = Workspace([row, review])
        result = self.module.answer(ws, {'query': 'What did the trial find?', 'generator': 'model'}, [ITEM], [])
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['claims'], [])

    def test_explained_conflict_cannot_become_ordinary_answer(self):
        row = proposal()
        row['assessment'] = 'conflict: potential conflict'
        review = {'verdicts': [{'index': 1, 'supported': True}], 'conflict': False,
                  'assessment': 'conditional: different context'}
        ws = Workspace([row, review])
        result = self.module.answer(ws, {'query': 'How many participants?', 'generator': 'model'}, [ITEM], [])
        self.assertEqual(result['status'], 'insufficient')
        self.assertEqual(result['claims'], [])

    def test_explicit_report_month_and_month_end_only(self):
        quote = 'The announcement described an observation.'
        self.assertTrue(self.check_claim('2024 年 3 月的报道介绍了观察。', quote, '2024-03-31'))
        self.assertTrue(self.check_claim('3 月底的公告介绍了观察。', quote, '2024-03-31'))
        self.assertFalse(self.check_claim('3 月底的公告介绍了观察。', quote, '2024-03-20'))
        self.assertFalse(self.check_claim('2023 年 3 月的报道介绍了观察。', quote, '2024-03-31'))
        self.assertFalse(self.check_claim('2024 年 3 月发生了观察。', quote, '2024-03-31'))
        self.assertFalse(self.check_claim('3 月底发生了观察。', quote, '2024-03-31'))
        self.assertFalse(self.check_claim('2024 年 3 月的报道有 3 次观察。', quote, '2024-03-31'))

    def test_plus_minus_one_requires_same_explicit_unit(self):
        self.assertTrue(self.check_claim('误差为±1分钟。', 'The error is plus or minus one minute.'))
        self.assertTrue(self.check_claim('误差为±1秒。', 'The error is plus or minus one second.'))
        self.assertFalse(self.check_claim('误差为±1小时。', 'The error is plus or minus one minute.'))
        self.assertFalse(self.check_claim('误差为±1%。', 'The error is plus or minus one minute.'))
        self.assertFalse(self.check_claim('误差为1分钟。', 'The error is plus or minus one minute.'))
        self.assertFalse(self.check_claim('误差为±1分钟。', 'One of the reports mentioned a minute.'))
        self.assertFalse(self.check_claim('误差为±1分钟。', 'The error is one minute.'))


if __name__ == '__main__':
    unittest.main()
