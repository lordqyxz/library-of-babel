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
    return {'status': 'answered', 'message': '回答', 'method': 'bm25', 'warnings': [], 'claims': [{'text': 'Atlas9 控制性能', 'kind': 'fact', 'evidence': [{'id': i['id'], 'title': i['title'], 'revision': i['revision'], 'page': i['pages'][0]['page'], 'excerpt': i['pages'][0]['text']} for i in items]}]}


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

    def test_automatic_tracking_aggregates_and_resolves(self):
        def multiple(ws, data, items, history):
            result = response(ws, data, items, history)
            second = dict(result['claims'][0], kind='inference', text='A second conclusion')
            result['claims'].append(second)
            return result
        with patch('lab.qa_evidence.answer', side_effect=multiple):
            thread = self.service.ask(self.request())['thread']
            self.assertTrue(all(not c['confirmed'] for c in thread['turns'][0]['claims']))
            added = self.create('Atlas9 update', 'Atlas9 newer evidence')
            reminders = self.service.get({})['reviews']
            self.assertEqual(len(reminders), 1)
            reminder = reminders[0]
            self.assertEqual(reminder['indexes'], [0, 1])
            changes = [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]
            draft = self.service.review(dict(threadId=thread['id'], turnId=reminder['turnId'], index=reminder['index'], changes=changes, autoReview=True))['thread']
            self.assertTrue(draft['turns'][0]['reviewResolved'])
            self.assertTrue(all(not c['confirmed'] for c in draft['turns'][0]['claims']))
            self.assertEqual(self.service.get({})['reviews'], [])
            self.assertTrue(all(c['superseded'] for c in self.service.get({'id': [thread['id']]})['thread']['turns'][0]['claims']))
            self.assertIn(added['id'], draft['keys'])

    def test_auto_review_conflict_does_not_resolve(self):
        thread = self.service.ask(self.request())['thread']
        self.create('Atlas9 update', 'Atlas9 newer evidence')
        reminder = self.service.get({})['reviews'][0]
        changes = [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]
        def conflict(ws, data, items, history):
            result = response(ws, data, items, history)
            result['assessment'] = 'conflict'
            return result
        with patch('lab.qa_evidence.answer', side_effect=conflict):
            draft = self.service.review(dict(threadId=thread['id'], turnId=reminder['turnId'], index=reminder['index'], changes=changes, autoReview=True))['thread']
        self.assertFalse(draft['turns'][0]['reviewResolved'])
        self.assertEqual(len(self.service.get({})['reviews']), 1)

    def test_research_import_does_not_create_new_reminder(self):
        self.service.ask(self.request())
        self.ws.store.create(kind='note', title='Atlas9 update', pages=[(1, 'Atlas9 additional observation')], tags=['robot'], origin='research:example')
        self.assertEqual(self.service.get({})['reviews'], [])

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

    def test_legacy_draft_without_published_is_resumable_but_scope_is_strict(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        added = self.create('Atlas9 later', 'Atlas9 新内容')
        reminder = self.service.get({})['reviews'][0]
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0,
                   'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]}
        draft = self.service.review(payload)['thread']

        def edit_draft(mutate):
            with self.service._db(write=True) as db:
                stored = self.service._load(db, draft['id'])
                mutate(stored['turns'][0]['_review']['changes'][0])
                self.service._save(db, stored)

        edit_draft(lambda c: c.pop('published'))
        self.assertEqual(self.service.get({})['reviews'][0]['draftId'], draft['id'])
        edit_draft(lambda c: c.update(extra='unexpected'))
        self.assertNotIn('draftId', self.service.get({})['reviews'][0])
        with self.assertRaisesRegex(ValueError, '复核范围已变化'):
            self.confirm(draft, resolve=True)
        edit_draft(lambda c: c.pop('extra'))
        edit_draft(lambda c: c.update(title='不同标题'))
        self.assertNotIn('draftId', self.service.get({})['reviews'][0])
        edit_draft(lambda c: c.update(title=added['title']))
        self.assertTrue(self.confirm(draft, resolve=True)['turns'][0]['reviewResolved'])

    def test_legacy_draft_rejects_changed_revision(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        added = self.create('Atlas9 later', 'Atlas9 新内容')
        reminder = self.service.get({})['reviews'][0]
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0,
                   'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]}
        draft = self.service.review(payload)['thread']
        with self.service._db(write=True) as db:
            stored = self.service._load(db, draft['id'])
            stored['turns'][0]['_review']['changes'][0].pop('published')
            self.service._save(db, stored)
        self.ws.store.update(added['id'], title=added['title'], tags=added['tags'],
                             space=added['space'], revision=added['revision'], text='Atlas9 已修订')
        self.assertNotIn('draftId', self.service.get({})['reviews'][0])
        with self.assertRaises(ValueError):
            self.confirm(draft, resolve=True)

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
        for sep in ('.', ','):
            self.assertFalse(_terms('Speed 3' + sep + '5') & _terms('Speed 3' + sep + '8'))

    def test_identifier_reason_prefers_complete_alphanumeric_name(self):
        item = self.create('Zeta9 Speed 3', 'Zeta9 Speed 3 结果')
        request = dict(self.request(), keys=[item['id']], versions={item['id']: 1})
        self.confirm(self.service.ask(request)['thread'])
        self.create('Zeta9 Speed 3 followup', 'Zeta9 Speed 3 数据')
        self.assertIn('共同标识：zeta9', self.service.get({})['reviews'][0]['reason'])

    def test_keep_original_legacy_draft_is_idempotent_and_future_changes_remind(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        added = self.create('Atlas9 old', 'Atlas9 早期资料')
        reminder = self.service.get({})['reviews'][0]
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0,
                   'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]}
        draft = self.service.review(payload)['thread']
        with self.service._db(write=True) as db:
            stored = self.service._load(db, draft['id'])
            stored['turns'][0]['_review']['changes'][0].pop('published')
            self.service._save(db, stored)
        draft = self.service.get({'id': [draft['id']]})['thread']
        self.assertTrue(draft['turns'][0]['canKeepOriginal'])
        keep = {'threadId': draft['id'], 'turnId': draft['turns'][0]['id'], 'keepOriginal': True}
        for invalid in (dict(keep, index=0), dict(keep, resolveReview=True)):
            with self.assertRaises(ValueError):
                self.service.confirm(invalid)
        results = []
        def keep_once():
            try:
                results.append(self.service.confirm(keep)['thread'])
            except Exception as exc:
                results.append(exc)
        workers = [threading.Thread(target=keep_once) for _ in range(2)]
        for worker in workers: worker.start()
        for worker in workers: worker.join()
        self.assertTrue(all(isinstance(result, dict) for result in results), results)
        kept = results[0]
        self.assertEqual(results[1], kept)
        self.assertTrue(kept['turns'][0]['keptOriginal'])
        self.assertTrue(kept['turns'][0]['reviewResolved'])
        self.assertFalse(kept['turns'][0]['claims'][0]['confirmed'])
        self.assertEqual(self.service.confirm(keep)['thread'], kept)
        self.assertEqual(self.service.get({})['reviews'], [])
        self.assertTrue(self.service.get({'id': [thread['id']]})['thread']['turns'][0]['claims'][0]['confirmed'])
        later = self.create('Atlas9 later', 'Atlas9 更新资料')
        self.assertEqual(self.service.get({})['reviews'][0]['changes'][0]['id'], later['id'])

    def test_keep_original_rejects_stale_and_conflicting_review(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        self.create('Atlas9 earlier', 'Atlas9 历史资料')
        reminder = self.service.get({})['reviews'][0]
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0,
                   'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]}
        def conflict(ws, data, items, history):
            result = response(ws, data, items, history)
            result['assessment'] = 'conflict'
            return result
        with patch('lab.qa_evidence.answer', side_effect=conflict):
            draft = self.service.review(payload)['thread']
        self.assertFalse(draft['turns'][0]['canKeepOriginal'])
        keep = {'threadId': draft['id'], 'turnId': draft['turns'][0]['id'], 'keepOriginal': True}
        with self.assertRaises(ValueError):
            self.service.confirm(keep)
        draft = self.service.review(payload)['thread']
        self.create('Atlas9 latest', 'Atlas9 后续资料')
        with self.assertRaises(ValueError):
            self.service.confirm({'threadId': draft['id'], 'turnId': draft['turns'][0]['id'], 'keepOriginal': True})

    def test_kept_candidate_revision_reminds_even_after_matching_text_removed(self):
        thread = self.confirm(self.service.ask(self.request())['thread'])
        item = self.create('Atlas9 earlier', 'Atlas9 早期资料')
        reminder = self.service.get({})['reviews'][0]
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0,
                   'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]}
        draft = self.service.review(payload)['thread']
        self.service.confirm({'threadId': draft['id'], 'turnId': draft['turns'][0]['id'], 'keepOriginal': True})
        self.ws.store.update(item['id'], title='修订后的标题', tags=[], space=item['space'],
                             revision=item['revision'], text='修订内容')
        reminder = self.service.get({})['reviews'][0]
        self.assertEqual(reminder['changes'][0]['revision'], 2)
        self.assertIn('已复核资料已更新', reminder['reason'])
        payload['changes'] = [{k: c[k] for k in ('id', 'revision', 'kind')} for c in reminder['changes']]
        draft = self.service.review(payload)['thread']
        self.assertFalse(draft['turns'][0]['canKeepOriginal'])

    def test_long_text_has_bounded_windows_and_terms(self):
        long_names = ' '.join('Name' + chr(97 + i // 26 % 26) + chr(97 + i % 26) for i in range(80_000))
        terms = _terms(long_names)
        self.assertTrue(any(term.startswith('name:') for term in terms))
        self.assertLessEqual(len(terms), 8192)
        self.assertTrue(all(len(term[5:].split()) <= 5 for term in terms if term.startswith('name:')))
        chinese = ''.join(chr(0x4e00 + (i * 997 % 20000)) for i in range(300_000))
        self.assertLessEqual(len(_terms(chinese)), 8192)

    def test_empty_reviews_skip_snapshot_and_candidates_are_cached(self):
        def insufficient(ws, data, items, history):
            return {'status': 'insufficient', 'message': '', 'method': 'bm25', 'warnings': [], 'claims': []}
        with patch('lab.qa_evidence.answer', side_effect=insufficient):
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

    def test_assessment_and_review_requires_changed_evidence(self):
        def assessed(ws, data, items, history):
            result = response(ws, data, items, history)
            result['assessment'] = 'conditional'
            return result
        with patch('lab.qa_evidence.answer', side_effect=assessed):
            thread = self.confirm(self.service.ask(self.request())['thread'])
        self.assertEqual(thread['turns'][0]['assessment'], 'conditional')
        added = self.ws.store.create(kind='note', title='Atlas9 old report', pages=[(1, 'Atlas9 旧实验')], tags=[], published='2001-02-03')
        review = self.service.get({})['reviews'][0]
        self.assertTrue(review['changes'][0]['published'].startswith('2001-02-03'))
        payload = {'threadId': thread['id'], 'turnId': thread['turns'][0]['id'], 'index': 0, 'changes': [{k: c[k] for k in ('id', 'revision', 'kind')} for c in review['changes']]}
        def old_only(ws, data, items, history):
            return response(ws, data, items[:1], history)
        with patch('lab.qa_evidence.answer', side_effect=old_only):
            draft = self.service.review(payload)['thread']
        self.assertFalse(draft['turns'][0]['claims'][0]['canResolveReview'])
        with self.assertRaisesRegex(ValueError, '变动'):
            self.confirm(draft, resolve=True)
        draft = self.service.review(payload)['thread']
        self.assertTrue(draft['turns'][0]['claims'][0]['canResolveReview'])
        self.confirm(draft, resolve=True)
        self.assertEqual(self.service.get({})['reviews'], [])

    def test_named_titles_and_generic_chinese(self):
        item = self.create('《星海探测计划》阶段报告', '测试结果')
        request = dict(self.request(), keys=[item['id']], versions={item['id']: 1})
        self.confirm(self.service.ask(request)['thread'])
        self.create('独立报告', '阶段报告显示测试结果具有重要意义')
        self.assertEqual(self.service.get({})['reviews'], [])
        matching = self.create('《星海探测计划》后续报告', '另一份实验')
        self.assertEqual(self.service.get({})['reviews'][0]['changes'][0]['id'], matching['id'])

    def test_assessment_requires_evidence_and_old_turn_defaults(self):
        def no_evidence(ws, data, items, history):
            return {'status': 'insufficient', 'message': '资料不足', 'method': 'bm25',
                    'warnings': [], 'claims': [], 'assessment': 'updated'}
        with patch('lab.qa_evidence.answer', side_effect=no_evidence):
            result = self.service.ask(self.request())['thread']
        self.assertEqual(result['turns'][0]['assessment'], '')
        with self.service._db(write=True) as db:
            thread = self.service._load(db, result['id'])
            del thread['turns'][0]['assessment']
            self.service._save(db, thread)
        self.assertEqual(self.service.get({'id': [result['id']]})['thread']['turns'][0]['assessment'], '')

    def test_evidence_preserves_publication_date_of_its_revision(self):
        item = self.ws.store.create(kind='file', title='Atlas9 report', pages=[(1, 'Atlas9 测试')], tags=[], published='2001-02-03')
        request = dict(self.request(), keys=[item['id']], versions={item['id']: 1})
        thread = self.service.ask(request)['thread']
        evidence = thread['turns'][0]['claims'][0]['evidence'][0]
        self.assertTrue(evidence['published'].startswith('2001-02-03'))
        self.ws.store.update(item['id'], title=item['title'], tags=[], space=item['space'], revision=1, published='2005-06-07')
        self.assertEqual(self.service.get({'id': [thread['id']]})['thread']['turns'][0]['claims'][0]['evidence'][0]['published'], evidence['published'])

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
