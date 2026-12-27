import unittest
import tempfile
import json
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread
from pathlib import Path
from unittest.mock import patch
from lab.knowledge import KnowledgeStore
import lab.knowledge as knowledge
from lab.topics import Topics
from lab.topic_memory import TopicMemory
from lab.workspace import Workspace
from lab.server import Server
from lab.library import Library
from lab.ollama import Ollama
from unittest.mock import Mock
from lab.stream import _identities, _identifiers, _nvidia_key, _timestamp, build


class StreamTest(unittest.TestCase):
    def test_identity_rejects_survey_multiple_citations_and_generic_titles(self):
        keys = _identities({'title': 'Robots', 'summary': 'See arXiv:2401.12345 and arXiv:2402.12345'})
        self.assertFalse(any(k[0] in ('arxiv', 'title') for k in keys))
        self.assertIn(('arxiv', '2401.12345', 'arXiv 文号相同（版本可能不同）'),
                      _identities({'title': 'paper', 'url': 'https://arxiv.org/pdf/2401.12345v2.pdf'}))

    def test_authoritative_identifier_does_not_bridge_body_reference(self):
        row = {'title': 'A paper', 'url': 'https://arxiv.org/abs/2401.12345',
               'pages': [{'text': 'We build on arXiv:2402.12345.'}]}
        keys = _identities(row, True)
        self.assertIn(('arxiv', '2401.12345', 'arXiv 文号相同（版本可能不同）'), keys)
        self.assertFalse(any(k[1] == '2402.12345' for k in keys))

    def test_unqualified_numbers_and_cited_doi_are_not_identities(self):
        row = {'title': 'Results 2026.1234', 'summary': 'The value is 2026.1234 and 10.1234/example'}
        self.assertFalse(any(k[0] in ('arxiv', 'doi') for k in _identities(row)))
        paper = {'title': 'A paper', 'pages': [{'text': 'Cites https://doi.org/10.1234/other'}]}
        self.assertFalse(any(k[0] == 'doi' for k in _identities(paper, True)))

    def test_time_sort_normalizes_offsets(self):
        self.assertGreater(_timestamp({'published': '2024-01-01T01:00:00+00:00'}),
                           _timestamp({'published': '2024-01-01T08:00:00+08:00'}))
        self.assertEqual(_timestamp({'published': '2024-01-01'}),
                         _timestamp({'published': '2023-12-31T16:00:00Z'}))

    def test_conflicting_paper_ids_cannot_merge_through_same_title(self):
        title = 'A sufficiently long identical paper title for matching'
        items = [
            {'id': 'a', 'kind': 'file', 'title': title, 'url': 'https://arxiv.org/abs/2401.12345', 'pages': []},
            {'id': 'b', 'kind': 'file', 'title': title, 'url': 'https://arxiv.org/abs/2402.12345', 'pages': []},
            {'id': 'c', 'kind': 'file', 'title': title, 'url': '', 'pages': []},
        ]
        store = Mock()
        store.stream_snapshot.return_value = {"active": items, "archived": [], "details": {i["id"]: i for i in items}, "edges": []}
        topics = Mock()
        topics.unfollowed.return_value = []
        topics.all.return_value = {'topics': []}
        topics.news.ledger.articles.return_value = []
        result = build(Mock(store=store, topics=topics))
        self.assertEqual(len(result['groups']), 2)
        self.assertFalse(any({'a', 'b'} <= {m['id'] for m in group['members']} for group in result['groups']))

    def test_nvidia_language_urls_require_matching_article_slug_date_and_clean_query(self):
        en = {'url': 'https://blogs.nvidia.com/blog/a-long-specific-announcement/', 'published': '2025-04-01'}
        cn = {'url': 'https://blogs.nvidia.cn/blog/a-long-specific-announcement/', 'published': '2025-04-01'}
        self.assertEqual(_nvidia_key(en), _nvidia_key(cn))
        self.assertIsNone(_nvidia_key({**cn, 'url': cn['url'] + '?id=other'}))
        self.assertIsNone(_nvidia_key({**cn, 'url': 'https://blogs.nvidia.cn/blog/company-news/'}))
        self.assertNotEqual(_nvidia_key(en), _nvidia_key({**cn, 'published': '2025-04-02'}))
        self.assertIsNone(_nvidia_key({**cn, 'url': 'https://example.com/blog/a-long-specific-announcement/'}))

    def test_paper_metadata_and_saved_news_summary(self):
        stamp = 'arXiv:2401.12345v2 [cs.RO] 15 Oct 2024'
        paper = {'kind': 'file', 'title': 'Paper', 'pages': [{'text': stamp + '\nTitle'}]}
        self.assertEqual(_identifiers(paper, True)['arxiv'], {'2401.12345'})
        paper['pages'][0]['text'] = 'A' * 700 + stamp + 'B' * 700
        self.assertFalse(_identifiers(paper, True)['arxiv'])
        news = {'kind': 'news', 'title': 'Report', 'pages': [{'text': 'Paper arXiv:2402.12345'}]}
        self.assertFalse(_identifiers(news, True)['arxiv'])

    def test_news_reference_does_not_identify_its_subject(self):
        article = {'title': 'A wide ranging survey citing arXiv:2401.12345',
                   'summary': 'The survey mentions arXiv:2401.12345.', 'url': 'https://example.org/survey'}
        saved = {'kind': 'news', **article, 'pages': [{'text': article['summary']}]}
        for row, material in ((article, False), (saved, True)):
            self.assertFalse(any(kind == 'arxiv' for kind, _, _ in _identities(row, material)))

    def test_snapshot_remains_consistent_during_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / 'kb.sqlite3')
            item = store.create(kind='file', title='Paper', tags=[], pages=[(1, 'Full paper')])
            unpack = knowledge._unpack
            changed = False
            def archive_during_read(row):
                nonlocal changed
                value = unpack(row)
                if not changed:
                    changed = True
                    store.archive(item['id'], True)
                return value
            with patch.object(knowledge, '_unpack', side_effect=archive_during_read):
                snapshot = store.stream_snapshot()
            self.assertEqual(snapshot['active'][0]['revision'], 1)
            self.assertEqual(snapshot['details'][item['id']]['revision'], 1)
            self.assertEqual(snapshot['archived'], [])
            self.assertTrue(store.get(item['id'])['archived'])

    def test_memories_use_snapshot_revision_and_archive_status(self):
        with tempfile.TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / 'kb.sqlite3')
            item = store.create(kind='file', title='Paper', tags=[], pages=[(1, 'Evidence')])
            store.archive(item['id'], True)
            snapshot = store.stream_snapshot()
            topics = Topics(Path(folder) / 'topics.sqlite3', store, Mock())
            memory = TopicMemory(topics)
            evidence = [{'id': item['id'], 'revision': 1, 'published': '',
                         'title': item['title'], 'excerpt': 'Evidence', 'page': 1, 'url': ''}]
            with closing(topics._connect()) as db, db:
                db.execute("INSERT INTO topic_memories VALUES ('m', 'physical', 1)")
                db.execute("INSERT INTO topic_memory_entries VALUES ('m', 1, 'Claim', '', 'initial', '', ?)",
                           (json.dumps(evidence),))
            states = {row['id']: row for row in snapshot['active'] + snapshot['archived']}
            with patch.object(store, 'list_items', side_effect=AssertionError('unexpected catalog read')):
                result = memory.list('physical', [], '2024-01-01', compute_pending=False, states=states)
            saved = result[0]['history'][0]['evidence'][0]
            self.assertTrue(saved['archived'])
            self.assertTrue(saved['stale'])
            self.assertEqual(saved['revision'], 1)

    def test_follow_api_stop_restore_conflicts_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            store = KnowledgeStore(path / 'kb.sqlite3')
            news = Mock()
            news.ledger.articles.return_value = []
            topics = Topics(path / 'topics.sqlite3', store, news)
            memories = TopicMemory(topics)
            workspace = Mock(store=store, topics=topics, memories=memories)
            item = store.create(kind='note', title='保留资料', tags=[], pages=[(1, '正文')])
            topics.associate('physical', item['id'])
            created = topics.create({'name': '新关注'})
            self.assertFalse(any(row['id'] == created for row in topics.unfollowed()))
            with closing(topics._connect()) as db, db:
                db.execute("INSERT INTO topic_memories VALUES ('saved', 'physical', 1)")
                db.execute("INSERT INTO topic_memory_entries VALUES ('saved', 1, '保留判断', '', 'initial', '', '[]')")
            initial = topics.settings('physical')
            payload = {'id': 'physical', 'revision': initial['revision'], 'following': False}
            self.assertEqual(Workspace.post(workspace, '/api/knowledge/topic/follow', payload), {'ok': True})
            with self.assertRaises(ValueError):
                Workspace.post(workspace, '/api/knowledge/topic/follow', payload)
            for bad in (None, 0, 'false'):
                with self.assertRaises(ValueError):
                    Workspace.post(workspace, '/api/knowledge/topic/follow', {**payload, 'following': bad})
            with self.assertRaises(ValueError):
                Workspace.post(workspace, '/api/knowledge/topic/follow', {**payload, 'id': 'invalid'})
            with self.assertRaises(ValueError):
                Workspace.post(workspace, '/api/knowledge/topic/follow', {**payload, 'revision': True})
            restarted = Topics(path / 'topics.sqlite3', store, news)
            workspace.topics = restarted
            workspace.memories = TopicMemory(restarted)
            view = build(workspace)
            stopped = next(row for row in view['unfollowed'] if row['id'] == 'physical')
            self.assertEqual(stopped['revision'], initial['revision'] + 1)
            self.assertFalse(any(row['topic']['id'] == 'physical' for row in view['views']))
            self.assertIn(item['id'], {row['id'] for row in view['catalog']['items']})
            self.assertIn(item['id'], {row['item']['id'] for row in restarted.view('physical')['materials']})
            self.assertEqual(Workspace.post(workspace, '/api/knowledge/topic/follow',
                             {'id': 'physical', 'revision': stopped['revision'], 'following': True}), {'ok': True})
            again = Topics(path / 'topics.sqlite3', store, news)
            self.assertFalse(any(row['id'] == 'physical' for row in again.unfollowed()))
            self.assertEqual(again.settings('physical')['revision'], initial['revision'] + 2)
            self.assertEqual(again.settings('physical')['keywords'], initial['keywords'])
            self.assertEqual(TopicMemory(again).list('physical', [], '2024-01-01', compute_pending=False)[0]['history'][0]['statement'], '保留判断')
            workspace.topics = again
            workspace.memories = TopicMemory(again)
            self.assertTrue(any(row['topic']['id'] == 'physical' for row in build(workspace)['views']))

    def test_follow_over_http_requires_local_header(self):
        with tempfile.TemporaryDirectory() as folder:
            server = Server(0, Library(Mock(spec=Ollama, port=11434)), folder=Path(folder))
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                payload = json.dumps({'id': 'physical', 'revision': 1, 'following': False})
                with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as conn:
                    conn.request('POST', '/api/knowledge/topic/follow', payload, {'Content-Type': 'application/json'})
                    self.assertEqual(conn.getresponse().status, 403)
                with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as conn:
                    conn.request('POST', '/api/knowledge/topic/follow', payload,
                                 {'Content-Type': 'application/json', 'X-Lab': '1'})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.loads(response.read()), {'ok': True})
                with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as conn:
                    conn.request('GET', '/api/knowledge/stream', headers={'X-Lab': '1'})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    data = json.loads(response.read())
                    self.assertIn({'id': 'physical', 'name': '物理 AI', 'revision': 2}, data['unfollowed'])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_aggregation_and_partial_failure(self):
        item = {'id': 'i', 'kind': 'file', 'title': 'Paper', 'published': '2024-01-01',
                'url': 'https://arxiv.org/abs/2401.12345', 'origin': '', 'pages': []}
        archived = {'id': 'archived', 'kind': 'file', 'title': 'Old', 'pages': [], 'url': '', 'origin': ''}
        candidate = {'id': 'a', 'title': 'A report', 'summary': 'arXiv:2401.12345v3',
                     'published': '2024-02-01', 'url': 'https://arxiv.org/abs/2401.12345'}
        store = Mock()
        store.stream_snapshot.return_value = {'active': [item], 'archived': [archived],
                                              'details': {'i': item}, 'edges': []}
        topics = Mock()
        topics.unfollowed.return_value = []
        topics.all.return_value = {'topics': [{'id': 'good', 'name': 'Good'}, {'id': 'bad', 'name': 'Bad'}]}
        topics.news.ledger.articles.return_value = [candidate]
        def view(key, **kwargs):
            if key == 'bad':
                raise ValueError('failed')
            return {'topic': {'id': key, 'asOf': '2024-02-01'}, 'candidates': [candidate],
                    'dismissed': [], 'materials': [{'item': item}]}
        topics.view.side_effect = view
        import sqlite3
        db = sqlite3.connect(':memory:')
        db.execute('create table topic_materials (topic text, item text)')
        db.execute('insert into topic_materials values (?, ?)', ('good', 'i'))
        topics._connect.return_value = db
        workspace = Mock(store=store, topics=topics)
        workspace.memories.list.return_value = []
        result = build(workspace)
        self.assertEqual(result['failed'], [{'id': 'bad', 'name': 'Bad'}])
        self.assertEqual(result['views'][0]['linkedIds'], ['i'])
        self.assertEqual(len(result['groups']), 1)
        self.assertEqual(len(result['groups'][0]['members']), 2)
        self.assertTrue(result['groups'][0]['reasons'])
        store.stream_snapshot.assert_called_once()
        store.get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
