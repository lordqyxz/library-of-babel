"""File publication-date revision tests on isolated SQLite databases."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from lab.knowledge import KnowledgeStore
from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.workspace import Workspace


class FilePublicationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder / 'initialized').touch()
        client = Mock(spec=Ollama, port=11434)
        self.workspace = Workspace(self.folder, Library(client), Newsroom(self.folder, client))
        self.store = self.workspace.store
        self.item = self.store.create(kind='file', title='synthetic.pdf', tags=[], pages=[(1, 'synthetic text')])

    def edit(self, item, **changes):
        return self.workspace.post('/api/knowledge/update', {'id': item['id'], 'revision': item['revision'],
            'title': item['title'], 'tags': item['tags'], 'space': item['space'], **changes})['item']

    def test_set_edit_clear_archive_restore_preserves_history(self):
        a = self.edit(self.item, published='2024-02-29')
        self.assertTrue(a['published'].startswith('2024-02-29T'))
        b = self.edit(a, title='renamed.pdf')
        self.assertEqual(b['published'], a['published'])
        c = self.edit(b, published='2025-01-02')
        d = self.edit(c, published='')
        self.assertEqual(d['published'], '')
        archived = self.store.archive(d['id'], True)
        restored = self.store.archive(d['id'], False)
        self.assertEqual((archived['published'], restored['published']), ('', ''))
        history = self.store.history(d['id'])
        self.assertEqual([v['published'][:10] for v in history], ['', '', '', '2025-01-02',
                                                                   '2024-02-29', '2024-02-29', ''])
        self.assertEqual(self.store.list_items()[0]['published'], '')

    def test_rejects_invalid_values_and_other_kinds_without_writes(self):
        for value in (None, 3, '2024-02-30', '2024-01-01T00:00:00', ' 2024-01-01', ' '):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.edit(self.item, published=value)
        for kind in ('note', 'news'):
            other = self.store.create(kind=kind, title=kind, tags=[], pages=[(1, 'another text')])
            with self.assertRaises(ValueError):
                self.edit(other, published='2024-01-01')
            self.assertEqual(self.store.get(other['id'])['revision'], 1)
        self.assertEqual(self.store.get(self.item['id'])['revision'], 1)

    def test_concurrent_same_revision_allows_one_date(self):
        def change(value):
            try:
                return self.edit(self.item, published=value)
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(change, ('2024-01-01', '2025-01-01')))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(self.store.get(self.item['id'])['revision'], 2)
        self.assertEqual(len(self.store.history(self.item['id'])), 2)

    def test_existing_database_without_date_table_upgrades_without_rewriting_old_versions(self):
        path = self.folder / 'legacy.sqlite3'
        old_store = KnowledgeStore(path)
        item = old_store.create(kind='file', title='legacy.txt', tags=[], pages=[(1, 'old text')],
                                published='2020-03-04')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('DROP TABLE kb_publication_dates')
        migrated = KnowledgeStore(path)
        self.assertEqual(migrated.get(item['id'])['published'][:10], '2020-03-04')
        updated = migrated.update(item['id'], title=item['title'], tags=[], space=item['space'],
                                  revision=1, published='2021-04-05')
        self.assertEqual(updated['published'][:10], '2021-04-05')
        self.assertEqual([v['published'][:10] for v in migrated.history(item['id'])],
                         ['2021-04-05', '2020-03-04'])
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT published FROM kb_items WHERE id=?', (item['id'],)).fetchone()[0][:10],
                             '2020-03-04')


if __name__ == '__main__':
    unittest.main()
