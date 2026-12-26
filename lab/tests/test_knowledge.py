"""知识库持久化、校验、关联与并发验收，全部使用临时数据库。"""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier

from lab.knowledge import KnowledgeStore


class KnowledgeTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "local" / "knowledge.sqlite3"
        self.store = KnowledgeStore(self.path)

    def create(self, **fields) -> dict:
        defaults = dict(kind="note", title="训练记录", pages=[(1, "正文")], tags=[])
        return self.store.create(**(defaults | fields))

    def edit(self, item: dict, **fields) -> dict:
        defaults = {k: item[k] for k in ("title", "tags", "space", "revision")}
        return self.store.update(item["id"], **(defaults | fields))

    def test_shapes_dates_pages_and_restart(self) -> None:
        item = self.create(
            kind="file", title=" 论文 ", tags=[" AI ", "ai", "模型"], source="arXiv",
            url="https://example.org/paper?q=1", published="2025-03-31T22:30:00Z",
            pages=[(2, "  一段\n原始  文本"), (5, "第二段")],
        )
        self.assertEqual(item["revision"], 1)
        self.assertEqual(item["created"], item["updated"])
        self.assertEqual(datetime.fromisoformat(item["created"]).utcoffset(), timedelta(hours=8))
        self.assertEqual(item["published"], "2025-04-01T06:30:00+08:00")
        self.assertEqual(item["space"], "默认空间")
        self.assertEqual(item["tags"], ["AI", "模型"])
        self.assertIs(item["archived"], False)
        self.assertEqual(item["pageCount"], 2)
        self.assertEqual(item["excerpt"], "一段 原始 文本 第二段")
        self.assertEqual(item["pages"][0], {"page": 2, "text": "  一段\n原始  文本"})
        self.assertEqual(item["pages"][1]["page"], 5)
        reopened = KnowledgeStore(self.path)
        self.assertEqual(reopened.get(item["id"]), item)
        self.assertEqual(reopened.history(item["id"]), [item])
        summary, = reopened.list_items()
        self.assertNotIn("pages", summary)
        self.assertEqual(summary, {k: v for k, v in item.items() if k != "pages"})

    def test_revision_history_order_and_conflicts(self) -> None:
        initial = self.create()
        other = self.create(title="后收录")
        second = self.edit(initial, text="正文修订", title="新标题", tags=["VLA"])
        third = self.edit(second, space="机器人")
        self.assertEqual(third["revision"], 3)
        self.assertEqual(third["pages"], second["pages"])
        self.assertEqual(third["created"], initial["created"])
        self.assertEqual([row["id"] for row in self.store.list_items()], [initial["id"], other["id"]])
        with self.assertRaisesRegex(ValueError, "版本冲突"):
            self.edit(initial, text="不能覆盖")
        self.assertEqual(self.store.history(initial["id"]), [third, second, initial])

    def test_kind_specific_body_edit(self) -> None:
        for kind in ("news", "file"):
            item = self.create(kind=kind)
            with self.assertRaisesRegex(ValueError, "笔记"):
                self.edit(item, text="覆盖")
            changed = self.edit(item, title="编辑标题", tags=["重要"])
            self.assertEqual(changed["pages"], item["pages"])
            self.assertEqual(changed["revision"], 2)

    def test_deduplication_and_archive(self) -> None:
        a = self.create(kind="file", pages=[(1, "同一\r\n正文")])
        self.create(kind="file", pages=[(1, "不同正文")])
        self.create(kind="note", pages=[(1, "同一\n正文")])
        self.store.archive(a["id"], True)
        with self.assertRaisesRegex(ValueError, "相同内容"):
            self.create(kind="file", title="改名", pages=[(4, "同一\n正文")])
        b = self.create(kind="news", origin="news-1")
        self.store.archive(b["id"], True)
        with self.assertRaisesRegex(ValueError, "同一来源"):
            self.create(kind="news", title="更名", origin="news-1")
        self.assertEqual(len(self.store.list_items()), 2)
        self.assertEqual(len(self.store.list_items(archived=True)), 2)

    def test_batch_reads_and_archive_restore(self) -> None:
        a, b = self.create(), self.create()
        left, right = a["id"], b["id"]
        self.assertEqual(self.store.get_many([]), [])
        self.assertEqual(self.store.get_many([right, left, right]), [b, a, b])
        archived = self.store.archive(left, True)
        self.assertIs(archived["archived"], True)
        self.assertEqual(self.store.archive(left, True), archived)
        self.assertEqual(self.store.get(left), archived)
        with self.assertRaises(ValueError):
            self.edit(archived)
        for keys in ([right, left], [right, "missing"], [None], [left] * 101, right):
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                self.store.get_many(keys)
        restored = self.store.archive(left, False)
        self.assertEqual(self.store.history(left), [restored, archived, a])
        self.assertEqual(self.store.get_many([left]), [restored])

    def test_links_undirected_idempotent_and_persistent(self) -> None:
        a, b = self.create()["id"], self.create()["id"]
        self.store.link(a, b)
        self.store.link(b, a)
        expected = [tuple(sorted((a, b)))]
        self.assertEqual(KnowledgeStore(self.path).links(), expected)
        self.store.archive(a, True)
        self.assertEqual(self.store.links(), [])
        with self.assertRaises(ValueError):
            self.store.link(b, a)
        self.store.archive(a, False)
        self.assertEqual(self.store.links(), expected)
        self.store.link(b, a, remove=True)
        self.store.link(a, b, remove=True)
        self.assertEqual(self.store.links(), [])
        for invalid in (a, "unknown"):
            with self.assertRaises(ValueError):
                self.store.link(a, invalid)

    def test_bad_metadata_and_content_are_atomic(self) -> None:
        changes = [
            {"kind": "other"}, {"title": ""}, {"title": "a" * 401},
            {"tags": None}, {"tags": "标签"}, {"tags": [""]}, {"tags": ["a" * 33]},
            {"tags": ["a"] * 21}, {"space": " "}, {"space": "s" * 65},
            {"origin": "a" * 1025}, {"source": "\n注入"}, {"source": "s" * 301},
            {"pages": []}, {"pages": [(1, " ")]}, {"pages": [(0, "a")]},
            {"pages": [(True, "a")]}, {"pages": [("1", "a")]}, {"pages": [(1, None)]},
            {"pages": [(1, "a\x00b")]}, {"pages": [(1, "a" * 50_001)]},
            {"kind": "file", "pages": [(1, "a" * 100_000), (2, "b" * 50_001)]},
            {"kind": "file", "pages": [(2, "一"), (2, "二")]},
            {"kind": "file", "pages": [(i, "a") for i in range(1, 102)]},
            {"published": "2025-02-29"}, {"published": "2025-01-01T24:00:00Z"},
            {"url": "file://host"}, {"url": "javascript:alert(0)"},
            {"url": "http://example.org:65536"}, {"url": "http://[bad"},
            {"url": "https://user:secret@example.org"}, {"url": "https://host/a b"},
        ]
        for fields in changes:
            with self.subTest(key=next(iter(fields))), self.assertRaises(ValueError):
                self.create(**fields)
        self.assertEqual(self.store.list_items(), [])

    def test_permitted_limits_and_missing_keys(self) -> None:
        note = self.create(
            title="题" * 400, space="区" * 64, tags=[str(i).zfill(32) for i in range(20)],
            published="2026-01-01", pages=[(1, "字" * 50_000)],
        )
        self.assertEqual(len(note["excerpt"]), 180)
        self.assertEqual(note["published"], "2026-01-01T00:00:00+08:00")
        item = self.create(kind="file", pages=[(i, "字" * 1500) for i in range(1, 101)])
        self.assertEqual(item["pageCount"], 100)
        for operation in (self.store.history, self.store.get):
            with self.assertRaises(ValueError):
                operation("missing")
        for fields in ({"revision": True}, {"revision": -1}, {"text": ""}):
            with self.assertRaises(ValueError):
                self.edit(note, **fields)
        with self.assertRaises(ValueError):
            self.store.archive(note["id"], 1)

    def test_concurrent_first_use_of_a_new_database(self) -> None:
        path = self.path.with_name("concurrent.sqlite3")
        start = Barrier(6)

        def open_and_write(index: int) -> str:
            start.wait(timeout=5)
            db = KnowledgeStore(path)
            row = db.create(kind="note", title=str(index), pages=[(1, "记录")], tags=[])
            return row["id"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            ids = set(pool.map(open_and_write, range(6)))
        self.assertEqual(ids, {row["id"] for row in KnowledgeStore(path).list_items()})
        self.assertEqual(len(ids), 6)

    def test_concurrent_create_deduplicates_across_connections(self) -> None:
        start = Barrier(6)

        def create_once(index: int) -> bool:
            start.wait(timeout=5)
            try:
                self.create(kind="news", origin="shared", title=f"消息 {index}")
            except ValueError as exc:
                self.assertIn("同一来源", str(exc))
                return False
            return True

        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(create_once, range(6))), 1)
        self.assertEqual(len(self.store.list_items()), 1)

    def test_concurrent_updates_have_one_winner(self) -> None:
        item = self.create()
        start = Barrier(6)

        def edit_once(index: int) -> dict | None:
            start.wait(timeout=5)
            try:
                return self.edit(item, text=f"正文 {index}")
            except ValueError as exc:
                self.assertIn("版本冲突", str(exc))
                return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            winner, = [res for res in pool.map(edit_once, range(6)) if res]
        self.assertEqual(self.store.history(item["id"]), [winner, item])
