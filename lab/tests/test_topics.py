"""专题接口只使用临时数据库和模拟订阅，不访问外部服务。"""
import unittest
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import Mock, patch

from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.server import Server
from lab.workspace import Workspace


class TopicTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("lab.topics.today", return_value="2026-10-20"))
        self.enterContext(patch("lab.newsroom.today", return_value="2026-10-20"))
        self.engine = Mock(spec=Ollama, port=11434)
        self.news = Newsroom(self.folder, self.engine)
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)

    def add(self, title, *, day="2026-10-20", feed="qbitai", summary="实验验证机械臂抓取积木。", topic=""):
        from uuid import uuid4
        url = "https://example.org/" + uuid4().hex
        self.news.ledger.ingest([{"title": title, "summary": summary, "source": "模拟来源", "lang": "zh",
                                 "url": url, "feed": feed, "published": day, "topic": topic}])
        return next(row for row in self.news.ledger.articles() if row["url"] == url)

    def view(self, key="embodied"):
        return self.workspace.get("/api/knowledge/topic", {"id": [key]})

    def action(self, article, action, key="embodied", revision=1):
        return self.workspace.post("/api/knowledge/topic/action", {"id": key, "revision": revision,
                                     "article": article, "action": action})

    def test_local_candidates_ignore_restore_and_reopen(self):
        story = self.add("具身智能：机械臂抓取积木的实验验证")
        self.add("人工智能产业动态", summary="人工智能的行业动态。")
        self.add("机械臂抓取节日视频")
        self.add("机械臂抓取期货股价")
        self.add("机械臂抓取未来实验", day="2026-10-21")
        self.add("机械臂抓取旧实验", day="2026-09-19")
        result = self.view()
        self.assertEqual([x["id"] for x in result["candidates"]], [story["id"]])
        self.assertGreaterEqual(len(result["candidates"][0]["reasons"]), 2)
        self.action(story["id"], "dismiss")
        self.assertEqual(self.view()["candidates"], [])
        self.assertEqual(self.view()["dismissed"][0]["id"], story["id"])
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)
        self.assertEqual(self.view()["dismissed"][0]["id"], story["id"])
        self.action(story["id"], "restore")
        self.assertEqual(self.view()["candidates"][0]["id"], story["id"])
        self.engine.models.assert_not_called()

    def test_settings_revision_and_no_implicit_refresh(self):
        story = self.add("机械臂抓取积木实验")
        old = self.view()["topic"]
        data = {"id": "embodied", "revision": old["revision"], "question": "抓取研究？",
                "keywords": ["灵巧操作", "dexterous manipulation"], "feeds": ["qbitai"]}
        updated = self.workspace.post("/api/knowledge/topic/settings", data)
        self.assertEqual(updated["topic"]["revision"], 2)
        self.assertEqual(updated["candidates"], [])
        self.assertEqual(updated["topic"]["lastRefresh"], "")
        with self.assertRaisesRegex(ValueError, "专题设置已更新"):
            self.action(story["id"], "save")
        with self.assertRaises(ValueError):
            self.workspace.post("/api/knowledge/topic/settings", data)
        self.assertEqual(self.workspace.catalog()["items"], [])

    def test_refresh_partial_failure_and_persisted_status(self):
        article = {"title": "机械臂抓取研究", "summary": "机械臂抓取积木实验", "source": "模拟",
                   "lang": "zh", "url": "https://example.org/new", "feed": "qbitai",
                   "published": "2026-10-20T10:00:00+08:00"}
        response = {"articles": [article], "counts": {"qbitai": 1, "openai": 0},
                    "errors": [{"id": "openai", "error": "连接超时"}]}
        with patch("lab.newsroom.fetch_feeds", return_value=response):
            result = self.workspace.post("/api/knowledge/topic/refresh", {"id": "embodied", "revision": 1})
        self.assertEqual((result["added"], result["addedCandidates"]), (1, 1))
        self.assertEqual(result["errors"][0]["id"], "openai")
        self.assertEqual(result["topic"]["refreshErrors"], result["errors"])
        self.assertTrue(result["topic"]["lastRefresh"])
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)
        self.assertEqual(self.view()["topic"]["refreshErrors"], result["errors"])
        topic = self.view()["topic"]
        result2 = self.workspace.post("/api/knowledge/topic/settings", {"id": "embodied", "revision": 1,
            "question": "新的跟踪问题", "keywords": topic["keywords"], "feeds": topic["feeds"]})
        self.assertEqual(result2["topic"]["lastRefresh"], result["topic"]["lastRefresh"])
        self.assertEqual(result2["topic"]["refreshErrors"], result["errors"])

    def test_save_reuse_cross_topic_archive_and_plugin(self):
        story = self.add("具身智能与物理智能：机械臂抓取积木实验")
        first = self.action(story["id"], "save")
        item = first["item"]
        self.assertEqual(item["origin"], "news:" + story["id"])
        self.assertEqual(len(self.workspace.catalog()["items"]), 1)
        reused = self.action(story["id"], "save", key="physical")
        self.assertEqual(reused["item"]["id"], item["id"])
        self.assertEqual(len(self.workspace.catalog()["items"]), 1)
        self.workspace.store.archive(item["id"], True)
        with self.assertRaises(ValueError):
            self.action(story["id"], "save", key="physical")
        second = self.add("机械臂抓取物体的实验")
        self.workspace.runtime.enable("capture", False)
        with self.assertRaises(ValueError):
            self.action(second["id"], "save")
        self.assertEqual(len(self.workspace.catalog()["items"]), 0)

    def test_materials_and_older_relevant_baselines(self):
        def note(title, body, published):
            return self.workspace.store.create(kind="note", title=title, tags=[],
                pages=[(1, body)], published=published)
        old = note("具身智能机械臂抓取积木", "机械臂抓取积木，校准夹爪。", "2026-10-01")
        new = note("具身智能机械臂抓取积木复测", "机械臂抓取积木，校准夹爪。", "2026-10-19")
        unrelated = note("具身智能双足行走", "双足机器人行走与步态控制。", "2026-10-02")
        future = note("具身智能机械臂抓取积木未来研究", "机械臂抓取积木。", "2026-12-01")
        materials = {row["item"]["id"]: row for row in self.view()["materials"]}
        baselines = materials[new["id"]]["baselines"]
        self.assertIn(old["id"], {x["id"] for x in baselines})
        self.assertNotIn(unrelated["id"], {x["id"] for x in baselines})
        self.assertNotIn(future["id"], {x["id"] for x in baselines})
        self.assertIn("共同术语", baselines[0]["reason"])
        self.assertNotIn(new["id"], {x["id"] for x in baselines})

    def test_simultaneous_save_deduplicates(self):
        story = self.add("具身智能与物理智能：机械臂抓取积木实验")
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.action, story["id"], "save", topic)
                       for topic in ("embodied", "physical")]
            ids = [f.result()["item"]["id"] for f in futures]
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(len(self.workspace.catalog()["items"]), 1)

    def test_inflected_keywords_and_configured_recall(self):
        world = self.add("Motion World Models for Robot Control", summary="paper and experiments")
        simulator = self.add("RUA-R1: Heterogeneous Simulators", summary="research benchmark")
        vla = self.add("VLAs and Humanoids for dexterous manipulation", summary="paper")
        physical = {x["id"] for x in self.view("physical")["candidates"]}
        embodied = {x["id"] for x in self.view()["candidates"]}
        self.assertTrue({world["id"], simulator["id"]} <= physical)
        self.assertIn(vla["id"], embodied)
        topic = self.view("physical")["topic"]
        self.workspace.post("/api/knowledge/topic/settings", {"id": "physical", "revision": topic["revision"],
            "question": "仅看触觉", "keywords": ["触觉"], "feeds": ["qbitai"]})
        self.assertEqual(self.view("physical")["candidates"], [])

    def test_technical_titles_rank_above_generic_publicity(self):
        publicity = self.add("具身智能品牌发布产品", summary="欢迎体验全新产品")
        show = self.add("人形机器人舞蹈演出预告", summary="训练过程与控制系统")
        paper = self.add("机械臂操作论文与实验评测", day="2026-10-18", summary="论文包含数据集及真实实验验证")
        result = self.view()["candidates"]
        self.assertLess([x["id"] for x in result].index(paper["id"]),
                        [x["id"] for x in result].index(publicity["id"]))
        self.assertLess([x["id"] for x in result].index(paper["id"]),
                        [x["id"] for x in result].index(show["id"]))

    def test_plugin_disable_and_http_guard(self):
        self.workspace.runtime.enable("feeds", False)
        with patch("lab.newsroom.fetch_feeds", side_effect=AssertionError("unexpected network")):
            with self.assertRaises(ValueError):
                self.workspace.post("/api/knowledge/topic/refresh", {"id": "physical", "revision": 1})
        self.assertEqual(self.view("physical")["topic"]["lastRefresh"], "")
        server = Server(0, Library(self.engine), folder=self.folder / "http")
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("GET", "/api/knowledge/topics", headers={"X-Lab": "1"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                import json
                self.assertEqual(len(json.load(response)["topics"]), 2)
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("GET", "/api/knowledge/topic?id=physical")
                self.assertEqual(conn.getresponse().status, 404)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()

    def test_baselines_do_not_use_stopwords_or_generic_subject(self):
        def note(title, text, day):
            return self.workspace.store.create(kind="note", title=title, tags=["具身智能"],
                      pages=[(1, text)], published=day)
        old = note("MoRA research", "Their language research works through systems.", "2026-10-01")
        new = note("人形机器人节日演出", "A language performance moves through stages.", "2026-10-19")
        materials = {row["item"]["id"]: row for row in self.view()["materials"]}
        self.assertNotIn(old["id"], {row["id"] for row in materials[new["id"]]["baselines"]})

    def test_baseline_uses_complete_phrases_even_at_end_of_long_files(self):
        def file(title, body, day):
            return self.workspace.store.create(kind="file", title=title, tags=["具身智能"],
                      pages=[(1, body)], published=day)
        old = file("实验资料甲", "普通资料。" * 15000 + "研究抓取积木。", "2026-10-01")
        new = file("实验资料乙", "其他资料。" * 15000 + "完成机械臂抓取积木。", "2026-10-19")
        material = next(row for row in self.view()["materials"] if row["item"]["id"] == new["id"])
        baseline = next(row for row in material["baselines"] if row["id"] == old["id"])
        self.assertIn("抓取积木", baseline["reason"])
        self.assertNotIn("取积木", baseline["reason"].replace("抓取积木", ""))
        self.assertIn("建议", baseline["reason"])

    def test_cross_language_features_and_no_generic_english(self):
        def note(title, text, day):
            return self.workspace.store.create(kind="note", title=title, tags=["具身智能"],
                      pages=[(1, text)], published=day)
        old = note("之前的记录", "该机械臂灵巧操作有真机证据。", "2026-10-01")
        new = note("新的记录", "We evaluate dexterous manipulation on hardware.", "2026-10-19")
        material = next(row for row in self.view()["materials"] if row["item"]["id"] == new["id"])
        baseline = next(row for row in material["baselines"] if row["id"] == old["id"])
        self.assertIn("灵巧操作", baseline["reason"])

    def test_keywords_reject_single_character_duplicates_and_separators(self):
        story = self.add("机械臂抓取积木实验")
        original = self.view()
        for words in (["机械臂", "a"], ["world-model", "world models"], ["---"], ["   "], ["机械臂", "机械臂"]):
            with self.subTest(words=words), self.assertRaises(ValueError):
                self.workspace.post("/api/knowledge/topic/settings", {"id": "embodied", "revision": 1,
                    "question": "研究问题", "keywords": words, "feeds": ["qbitai"]})
            self.assertEqual(self.view()["topic"]["revision"], 1)
            self.assertEqual([c["id"] for c in self.view()["candidates"]], [story["id"]])
        self.assertEqual(original["topic"]["revision"], 1)
        self.assertIn("world models", self.view("physical")["topic"]["question"])
        self.assertIn("manipulation", self.view()["topic"]["question"])

    def test_legacy_invalid_keywords_do_not_match_everything(self):
        self.add("机械臂抓取积木实验")
        with closing(sqlite3.connect(self.folder / "topics.sqlite3")) as db, db:
            db.execute("UPDATE topics SET keywords=? WHERE id=?", ('["---", "a", " "]', "embodied"))
        self.assertEqual(self.view()["candidates"], [])

    def test_rumour_showcase_not_top_three_when_technical_papers_exist(self):
        show = self.add("消息称人形机器人将在展会跳舞", summary="训练 控制 实验 研究")
        for i in range(3):
            self.add(f"具身智能 VLA 论文实测 {i}", day="2026-10-15",
                     summary="训练 数据集 实验 评测")
        result = self.view()["candidates"]
        self.assertNotIn(show["id"], [x["id"] for x in result[:3]])
        self.assertIn("参考", result[0]["reasons"][-1] if len(result[0]["reasons"]) == 1 else " ".join(result[0]["reasons"]))

    def test_refresh_does_not_hold_write_lock_and_rechecks_version(self):
        started, release = Event(), Event()
        def fetch(_):
            started.set()
            if not release.wait(3):
                raise AssertionError("刷新未释放")
            return {"articles": [], "counts": {}, "errors": []}
        with patch("lab.newsroom.fetch_feeds", side_effect=fetch), ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(self.workspace.post, "/api/knowledge/topic/refresh", {"id": "embodied", "revision": 1})
            self.assertTrue(started.wait(2))
            topic = self.view()["topic"]
            try:
                updated = self.workspace.post("/api/knowledge/topic/settings", {"id": "embodied", "revision": 1,
                    "question": "新问题", "keywords": topic["keywords"], "feeds": topic["feeds"]})
                self.assertEqual(updated["topic"]["revision"], 2)
            finally:
                release.set()
            with self.assertRaisesRegex(ValueError, "专题设置已更新"):
                future.result(timeout=5)
        self.assertEqual(self.view()["topic"]["lastRefresh"], "")


if __name__ == "__main__":
    unittest.main()
