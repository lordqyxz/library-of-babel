"""Isolated topic judgment history and evidence snapshot regression."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch

from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.server import Server
from lab.workspace import Workspace


class TopicMemoryTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("lab.topics.today", return_value="2026-10-20"))
        self.engine = Mock(spec=Ollama, port=11434)
        self.news = Newsroom(self.path, self.engine)
        self.workspace = Workspace(self.path, Library(self.engine), self.news)

    def note(self, title, body, *, tags=None, published=""):
        return self.workspace.store.create(kind="note", title=title, tags=tags or ["具身智能"],
                 pages=[(1, body)], published=published)

    def post(self, item, **kwargs):
        payload = {"id": "embodied", "revision": 1, "statement": "夹爪抓取积木需校准",
                   "reason": "", "impact": "initial", "evidence": [{"id": item["id"], "revision": item["revision"]}]}
        return self.workspace.post("/api/knowledge/topic/memory", {**payload, **kwargs})["memory"]

    def view(self, key="embodied"):
        return self.workspace.get("/api/knowledge/topic", {"id": [key]})

    def test_snapshot_revisions_archive_and_restart(self):
        item = self.note("抓取积木", "机械臂抓取积木时先校准夹爪。")
        memory = self.post(item, evidence=[{"id": item["id"], "revision": 1, "page": 1, "excerpt": "抓取积木"}])
        self.assertEqual(memory["history"][0]["evidence"][0]["excerpt"], "抓取积木")
        revised = self.post(item, memoryId=memory["id"], memoryRevision=1, impact="support", reason="复核后保留判断")
        self.assertEqual([h["revision"] for h in revised["history"]], [2, 1])
        updated = self.workspace.store.update(item["id"], title="修改后", tags=["具身智能"],
                      space="默认空间", revision=1, text="新正文。")
        self.workspace.store.archive(updated["id"], True)
        self.workspace = Workspace(self.path, Library(self.engine), self.news)
        old = self.view()["memories"][0]["history"][-1]["evidence"][0]
        self.assertEqual((old["title"], old["excerpt"], old["revision"]), ("抓取积木", "抓取积木", 1))
        self.assertTrue(old["archived"])
        self.assertTrue(old["stale"])

    def test_pending_requires_related_unreviewed_and_not_future(self):
        old = self.note("夹爪旧实验", "机械臂抓取积木并校准夹爪。", published="2026-10-10")
        related = self.note("新实验", "抓取积木并记录夹爪校准。", published="2026-10-19")
        other = self.note("行走", "双足行走和步态研究。")
        future = self.note("未来结果", "抓取积木并校准夹爪。", published="2026-11-01")
        earlier = self.note("更早实验", "抓取积木并校准夹爪。", published="2026-10-01")
        memory = self.post(old)
        pending = memory["pending"]
        self.assertEqual([x["id"] for x in pending], [related["id"]])
        self.assertIn("仅供复核", pending[0]["match"])
        self.assertNotIn(other["id"], {p["id"] for p in pending})
        self.assertNotIn(earlier["id"], {p["id"] for p in pending})
        with self.assertRaises(ValueError):
            self.post(future)

    def test_validation_and_cross_topic_isolation(self):
        item = self.note("资料", "抓取积木原文。")
        unrelated = self.note("其他", "无关。", tags=["物理 AI"])
        for changes in ({"evidence": [{"id": item["id"], "revision": 1, "excerpt": "不存在"}]},
                        {"evidence": [{"id": item["id"], "revision": 1, "page": 2}]},
                        {"evidence": [{"id": item["id"], "revision": 9}]},
                        {"evidence": [{"id": unrelated["id"], "revision": 1}]},
                        {"evidence": [{"id": item["id"], "revision": 1}] * 2}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.post(item, **changes)
        memory = self.post(item)
        with self.assertRaises(ValueError):
            self.post(item, memoryId=memory["id"], memoryRevision=1, impact="support", reason="")
        with self.assertRaises(ValueError):
            self.post(item, id="physical", memoryId=memory["id"], memoryRevision=1, impact="support", reason="复核")
        self.assertEqual(self.view("physical")["memories"], [])

    def test_parallel_revision_only_one_succeeds(self):
        item = self.note("资料", "机械臂抓取积木。")
        memory = self.post(item)
        def revise():
            try:
                return self.post(item, memoryId=memory["id"], memoryRevision=1, impact="support", reason="复核")
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: revise(), range(2)))
        self.assertEqual(sum(x is not None for x in results), 1)
        self.assertEqual(self.view()["memories"][0]["revision"], 2)

    def test_duplicate_initial_is_idempotent_and_edit_needs_review(self):
        item = self.note("抓取积木", "机械臂抓取积木并校准夹爪。", published="2026-10-10T15:00:00+08:00")
        first = self.post(item)
        again = self.post(item)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(len(self.view()["memories"]), 1)
        earlier = self.note("早些时候", "抓取积木并校准夹爪。", published="2026-10-10T08:00:00+08:00")
        later = self.note("晚些时候", "抓取积木并校准夹爪。", published="2026-10-10T18:00:00+08:00")
        pending = self.view()["memories"][0]["pending"]
        self.assertEqual([e["id"] for e in pending], [later["id"]])
        self.assertNotIn(earlier["id"], {e["id"] for e in pending})
        self.workspace.store.update(item["id"], title="更新的实验", tags=["具身智能"],
                                    space="默认空间", revision=1, text="条件发生变化。")
        pending = self.view()["memories"][0]["pending"]
        revised = next(e for e in pending if e["id"] == item["id"])
        self.assertIn("更新至 v2", revised["match"])

    def test_http_topic_memory_and_header_guard(self):
        server = Server(0, Library(self.engine), folder=self.path / "http")
        item = server.workspace.store.create(kind="note", title="机械臂抓取积木", tags=["具身智能"],
                                             pages=[(1, "机械臂抓取积木的真实记录。")])
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        payload = json.dumps({"id": "embodied", "revision": 1, "statement": "抓取积木", "reason": "",
                              "impact": "initial", "evidence": [{"id": item["id"], "revision": 1}]}).encode()
        try:
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("POST", "/api/knowledge/topic/memory", payload)
                self.assertEqual(conn.getresponse().status, 403)
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("POST", "/api/knowledge/topic/memory", payload, {"X-Lab": "1"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response)["memory"]["revision"], 1)
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("GET", "/api/knowledge/topic?id=embodied", headers={"X-Lab": "1"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(len(json.load(response)["memories"]), 1)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


if __name__ == "__main__":
    unittest.main()
