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

from lab import topics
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

    def test_custom_topic_link_memory_query_and_restart(self):
        created = self.workspace.post("/api/knowledge/topic/create", {"name": "古籍保护"})
        key = created["topic"]["id"]
        self.assertRegex(key, r"^user-[0-9a-f]{32}$")
        self.assertEqual(created["topic"]["keywords"], ["古籍保护"])
        self.assertEqual(created["topic"]["feeds"], [])
        self.assertEqual(created["memories"], [])
        item = self.workspace.store.create(kind="note", title="纸张保养", tags=[],
                                           pages=[(1, "检查纸张时先清理灰尘，再记录破损。")])
        payload = {"id": key, "revision": 1, "item": item["id"], "itemRevision": 1}
        for _ in range(2):
            view = self.workspace.post("/api/knowledge/topic/link", payload)
            self.assertEqual([m["item"]["id"] for m in view["materials"]], [item["id"]])
        self.workspace.post("/api/knowledge/topic/link", {**payload, "id": "physical"})
        self.assertEqual(len(self.workspace.catalog()["items"]), 1)
        memory = self.workspace.post("/api/knowledge/topic/memory", {"id": key, "revision": 1,
            "statement": "检查前先清理灰尘", "reason": "", "impact": "initial",
            "evidence": [{"id": item["id"], "revision": 1}]})["memory"]
        self.engine.models.return_value = ("", [])
        answer = self.workspace.post("/api/query", {"keys": [item["id"]], "versions": {item["id"]: 1},
                    "query": "检查纸张时先做什么？", "method": "bm25", "generator": ""})
        self.assertEqual(answer["method"], "bm25")
        settings = self.workspace.post("/api/knowledge/topic/settings", {"id": key, "revision": 1,
                    "question": "如何保护纸张？", "keywords": ["纸张"], "feeds": ["qbitai"]})
        self.assertEqual(settings["topic"]["revision"], 2)
        story = self.add("纸张保护的新研究", summary="纸张修复实验。")
        self.assertIn(story["id"], [c["id"] for c in self.view(key)["candidates"]])
        self.action(story["id"], "dismiss", key=key, revision=2)
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)
        reopened = self.view(key)
        self.assertEqual(reopened["memories"][0]["id"], memory["id"])
        self.assertEqual(reopened["dismissed"][0]["id"], story["id"])
        self.assertIn(key, [t["id"] for t in self.workspace.get("/api/knowledge/topics", {})["topics"]])

    def test_custom_topic_validation_and_no_invalid_writes(self):
        for data in ({"name": ""}, {"name": "档案", "keywords": ["a"]},
                     {"name": "档案", "feeds": ["not-a-feed"]}):
            with self.assertRaises(ValueError):
                self.workspace.post("/api/knowledge/topic/create", data)
        created = self.workspace.post("/api/knowledge/topic/create", {"name": "档案"})
        key = created["topic"]["id"]
        item = self.workspace.store.create(kind="note", title="条目", tags=[], pages=[(1, "原文")])
        payload = {"id": key, "revision": 1, "item": item["id"], "itemRevision": 1}
        for changes in ({"id": "user-" + "0" * 32}, {"id": "../physical"},
                        {"revision": 2}, {"itemRevision": 2}, {"item": "missing"}):
            with self.assertRaises(ValueError):
                self.workspace.post("/api/knowledge/topic/link", {**payload, **changes})
        with self.assertRaises(ValueError):
            self.view("user-" + "0" * 32)
        self.assertEqual(self.view(key)["materials"], [])
        self.workspace.store.archive(item["id"], True)
        with self.assertRaises(ValueError):
            self.workspace.post("/api/knowledge/topic/link", {**payload, "itemRevision": 2})
        with closing(sqlite3.connect(self.folder / "topics.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM topic_materials").fetchone()[0], 0)

    def test_custom_explicit_keyword_is_not_a_default_profile(self):
        created = self.workspace.post("/api/knowledge/topic/create", {"name": "机器人", "feeds": ["qbitai"]})
        story = self.add("机器人文化展览", summary="展览信息。")
        self.assertEqual(created["topic"]["keywords"], ["机器人"])
        self.assertIn(story["id"], [c["id"] for c in self.view(created["topic"]["id"])["candidates"]])

    def test_topic_name_duplicates_are_rejected_atomically(self):
        def create(name):
            try:
                return self.workspace.post("/api/knowledge/topic/create", {"name": name})
            except ValueError as exc:
                return str(exc)
        for name in (" 物理 AI ", "物理 ai"):
            self.assertIn("已有同名专题", create(name))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, (" Archives ", "archives")))
        self.assertEqual(sum(isinstance(result, dict) for result in results), 1)
        self.assertEqual(sum(isinstance(result, str) and "已有同名专题" in result for result in results), 1)
        self.assertEqual(len(self.workspace.get("/api/knowledge/topics", {})["topics"]), 3)
        self.assertEqual(len(create("档" * 64)["topic"]["name"]), 64)
        self.assertIn("64", create("档" * 65))

    def test_empty_sources_refresh_does_not_start_runtime_or_network(self):
        topic = self.workspace.post("/api/knowledge/topic/create", {"name": "城市档案"})["topic"]
        with patch.object(self.workspace.runtime, "run") as run, patch("lab.newsroom.fetch_feeds") as fetch:
            with self.assertRaisesRegex(ValueError, "专题设置.*订阅来源"):
                self.workspace.post("/api/knowledge/topic/refresh", {"id": topic["id"], "revision": 1})
            run.assert_not_called()
            fetch.assert_not_called()
        self.assertEqual(self.view(topic["id"])["topic"]["lastRefresh"], "")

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

    def test_index_and_compact_skip_scans_and_preserve_visible_data(self):
        old = self.workspace.store.create(kind="note", title="具身智能抓取积木旧实验", tags=[],
                pages=[(1, "机械臂抓取积木并校准夹爪。")], published="2026-10-01")
        new = self.workspace.store.create(kind="note", title="具身智能抓取积木新实验", tags=[],
                pages=[(1, "机械臂抓取积木并校准夹爪。")], published="2026-10-19")
        self.add("机械臂抓取积木实验")
        self.workspace.post("/api/knowledge/topic/memory", {"id": "embodied", "revision": 1,
            "statement": "抓取积木需要校准夹爪", "reason": "", "impact": "initial",
            "evidence": [{"id": old["id"], "revision": old["revision"]}]})
        regular_index = self.workspace.get("/api/knowledge/topics", {})
        with patch.object(self.workspace.topics, "view", side_effect=AssertionError("unexpected view")), \
             patch.object(self.workspace.store, "list_items", side_effect=AssertionError("unexpected scan")), \
             patch.object(self.news.ledger, "articles", side_effect=AssertionError("unexpected scan")):
            index = self.workspace.get("/api/knowledge/topics", {"index": ["1"]})
        self.assertEqual(index["feeds"], regular_index["feeds"])
        for compact, full in zip(index["topics"], regular_index["topics"]):
            self.assertEqual(compact, {k: v for k, v in full.items() if k not in ("asOf", "pending", "saved")})
        full = self.view()
        self.assertTrue(next(m for m in full["materials"] if m["item"]["id"] == new["id"])["baselines"])
        with patch("lab.topics._material_words", side_effect=AssertionError("unexpected baseline extraction")), \
             patch.object(self.workspace.store, "links", side_effect=AssertionError("unexpected baseline links")):
            compact = self.workspace.get("/api/knowledge/topic", {"id": ["embodied"], "compact": ["1"]})
        for field in ("topic", "candidates", "dismissed"):
            self.assertEqual(compact[field], full[field])
        self.assertEqual(len(compact["memories"]), len(full["memories"]))
        for compact_memory, full_memory in zip(compact["memories"], full["memories"]):
            self.assertEqual({k: v for k, v in compact_memory.items() if k != "pending"},
                             {k: v for k, v in full_memory.items() if k != "pending"})
            self.assertEqual([entry["id"] for entry in full_memory["pending"]], [new["id"]])
            self.assertEqual(compact_memory["pending"], [])
        self.assertEqual(compact["reviewScope"]["total"], len(compact["materials"]))
        self.assertIn("proposals", compact)
        self.assertEqual([{**m, "baselines": []} for m in full["materials"]], compact["materials"])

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

    def test_research_aliases_context_and_custom_settings_survive_restart(self):
        quantum = self.add("Quantum simulation improves error correction", summary="Quantum computing simulator benchmark")
        world = self.add("World action models for robot decisions", summary="Controlled experiments with learned policies")
        motion = self.add("Quadruped stair policies", summary="Simulated robot locomotion experiments")
        dexterous = self.add("Dexterous trajectories from reinforcement learning", summary="Robot feedback for contact alignment")
        contact = self.add("Contact-rich manipulation", summary="One-shot robot object manipulation")
        self.add("服务机器人接受度调查", summary="使用意愿与信任")
        physical = self.view("physical")["candidates"]
        embodied = self.view()["candidates"]
        self.assertNotIn(quantum["id"], {c["id"] for c in physical})
        self.assertTrue({world["id"], motion["id"]} <= {c["id"] for c in physical})
        self.assertTrue({dexterous["id"], contact["id"]} <= {c["id"] for c in embodied})
        contact_hit = next(c for c in embodied if c["id"] == contact["id"])
        self.assertEqual(sum("匹配 contact rich manipulation" in r for r in contact_hit["reasons"]), 1)
        world_hit = next(c for c in physical if c["id"] == world["id"])
        self.assertTrue(any("world action model" in reason for reason in world_hit["reasons"]))
        self.assertEqual(world_hit["feed"], "qbitai")
        data = {"id": "physical", "revision": 1, "question": "量子研究", "keywords": ["simulation"], "feeds": ["qbitai"]}
        self.workspace.post("/api/knowledge/topic/settings", data)
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)
        self.assertEqual(self.view("physical")["topic"]["question"], "量子研究")
        self.assertIn(quantum["id"], {c["id"] for c in self.view("physical")["candidates"]})

    def test_default_context_not_enabled_for_custom_keyword_subset(self):
        story = self.add("Quadruped balance policies", summary="Robot balance policy tested in simulated environments")
        original = self.view("physical")["topic"]
        self.assertIn(story["id"], {c["id"] for c in self.view("physical")["candidates"]})
        terms = [w for w in original["keywords"] if w not in ("simulation", "simulator")]
        self.workspace.post("/api/knowledge/topic/settings", {"id": "physical", "revision": 1,
           "question": original["question"], "keywords": terms, "feeds": original["feeds"]})
        self.assertNotIn(story["id"], {c["id"] for c in self.view("physical")["candidates"]})

    def test_chinese_research_alias_and_social_penalty(self):
        research = self.add("世界动作模型用于物理控制实验", summary="世界动作模型用于机器人决策评测")
        social = self.add("人形机器人用户接受度调查", summary="使用意愿与信任调查")
        self.assertIn(research["id"], {c["id"] for c in self.view("physical")["candidates"]})
        candidates = self.view()["candidates"]
        candidate = next(c for c in candidates if c["id"] == social["id"])
        self.assertTrue(any("接受度" in reason for reason in candidate["reasons"]))

    def test_cross_topic_context_saved_material_and_chinese_ai_spacing(self):
        story = self.add("物理AI进展：具身创业研究跨本体泛化", summary="研究跨本体泛化及机器人操作。")
        a = self.view("physical")
        b = self.view("embodied")
        self.assertIn(story["id"], {c["id"] for c in a["candidates"]})
        self.assertIn(story["id"], {c["id"] for c in b["candidates"]})
        saved = self.action(story["id"], "save", key="physical")["item"]
        b = self.view("embodied")
        self.assertNotIn(story["id"], {c["id"] for c in b["candidates"]})
        material = next(m for m in b["materials"] if m["item"]["id"] == saved["id"])
        self.assertTrue(any("研究语境" in reason for reason in material["reasons"]))

    def test_embodied_context_and_vehicle_sponsorship_demotions(self):
        technical = self.add("具身模型实现跨本体控制", summary="机器人真机控制实验评测")
        vehicle = self.add("新车电池上市，车型开启预售", summary="智能座舱搭载 VLA")
        sponsored = self.add("Embodied AI robot product launch", summary="This article is brought to you by a sponsor. training control research")
        review = self.add("具身智能商业化报告与产业榜单", summary="研究、训练和控制技术")
        rows = self.view()["candidates"]
        ids = [r["id"] for r in rows]
        self.assertIn(technical["id"], ids)
        self.assertNotIn(vehicle["id"], ids)
        self.assertLess(ids.index(technical["id"]), ids.index(sponsored["id"]))
        self.assertLess(ids.index(technical["id"]), ids.index(review["id"]))
        self.assertTrue(any("商业推广" in r for r in next(x for x in rows if x["id"] == sponsored["id"])["reasons"]))

    def test_auto_research_is_not_filtered_and_asof_is_beijing_day(self):
        article = self.add("汽车研究院开源新成果", summary="VLA 机器人机械臂实验，研究世界模型与仿真迁移。")
        consumer = self.add("汽车新车电池上市", summary="智能座舱搭载 VLA")
        for key in ("physical", "embodied"):
            with patch("lab.topics._default_profile", wraps=topics._default_profile) as check:
                result = self.view(key)
            self.assertEqual(check.call_count, 1)
            self.assertEqual(result["topic"]["asOf"], "2026-10-20")
            self.assertIn(article["id"], {c["id"] for c in result["candidates"]})
        self.assertNotIn(consumer["id"], {c["id"] for c in self.view()["candidates"]})
        self.assertTrue(all(t["asOf"] == "2026-10-20" for t in self.workspace.get("/api/knowledge/topics", {})["topics"]))

    def test_custom_keyword_does_not_gain_default_context(self):
        story = self.add("具身创业探索跨本体泛化", summary="机器人操作与控制研究")
        original = self.view()["topic"]
        self.assertIn(story["id"], {c["id"] for c in self.view()["candidates"]})
        self.workspace.post("/api/knowledge/topic/settings", {"id": "embodied", "revision": 1,
            "question": original["question"], "keywords": ["VLA"], "feeds": original["feeds"]})
        self.assertNotIn(story["id"], {c["id"] for c in self.view()["candidates"]})

    def test_explicit_custom_finance_match_keeps_ads_and_unrelated_filtered(self):
        finance = self.add("机器人财报：业务更新", topic="财经")
        unrelated = self.add("其他企业财报", topic="财经", summary="无关的业务更新")
        advert = self.add("机器人财报广告推广", topic="财经")
        for key in ("physical", "embodied"):
            self.assertNotIn(finance["id"], {c["id"] for c in self.view(key)["candidates"]})
        topic = self.view()["topic"]
        self.workspace.post("/api/knowledge/topic/settings", {"id": "embodied", "revision": 1,
            "question": "跟踪机器人财报", "keywords": ["机器人财报"], "feeds": topic["feeds"]})
        ids = {c["id"] for c in self.view()["candidates"]}
        self.assertIn(finance["id"], ids)
        self.assertNotIn(unrelated["id"], ids)
        self.assertNotIn(advert["id"], ids)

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
