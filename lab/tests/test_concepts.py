"""Local concept timeline contract, with no network or user data."""
import json
import sys
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch

from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.server import Server
from lab.workspace import Workspace


class ConceptsTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("lab.concepts.today", return_value="2026-10-20"))
        self.engine = Mock(spec=Ollama, port=11434)
        self.news = Newsroom(self.folder, self.engine)
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)

    def create(self, title, text, published=""):
        return self.workspace.store.create(kind="note", title=title, tags=[], pages=[(1, text)], published=published)

    def post(self, operation, data):
        return self.workspace.post("/api/knowledge/concept/" + operation, data)

    def test_trace_order_pages_dates_and_literal_boundaries(self):
        early = self.create("早期", "物理AI 用于抓取积木。", "2025-01-01")
        late = self.create("后期", "物理 AI 用于触觉控制。", "2026-01-01")
        undated = self.create("未定", "物理AI 的未知日期记录。")
        self.create("无关", "They said everything.")
        trace = self.post("trace", {"name": "物理 AI", "aliases": ["AI"]})
        self.assertEqual([n["id"] for n in trace["nodes"]], [early["id"], late["id"]])
        self.assertEqual([n["id"] for n in trace["undated"]], [undated["id"]])
        self.assertEqual(trace["nodes"][0]["added"], [])
        self.assertEqual(trace["nodes"][0]["dateBasis"], "published")
        self.assertEqual(trace["nodes"][1]["page"], 1)
        self.assertIn(trace["nodes"][1]["excerpt"], late["pages"][0]["text"])
        self.assertTrue(any("并非概念起源" in w for w in trace["warnings"]))
        self.assertEqual(self.workspace.get("/api/knowledge/concepts", {})["concepts"], [])

    def test_alias_variants_one_node_and_adjacent_difference(self):
        a = self.create("First", "Sim-to-Real uses calibration and physics.", "2024-01-01")
        b = self.create("Second", "SIM TO REAL uses tactile feedback.", "2025-01-01")
        self.create("Unrelated", "Assimulation concerns unrelated material.", "2023-01-01")
        trace = self.post("trace", {"name": "sim-to-real", "aliases": ["Sim2Real"]})
        self.assertEqual([n["id"] for n in trace["nodes"]], [a["id"], b["id"]])
        self.assertIn("tactile", trace["nodes"][1]["added"])
        self.assertIn("calibration", trace["nodes"][1]["removed"])
        self.assertTrue(any("原文线索" in warning for warning in trace["warnings"]))

    def test_published_date_cannot_be_overridden(self):
        item = self.create("原报道", "物理AI用于抓取积木。", "2024-02-05")
        note = {"id": item["id"], "revision": 1, "date": "2020-01-01", "text": "读者解读"}
        with self.assertRaisesRegex(ValueError, "已有发布日期"):
            self.post("save", {"name": "物理AI", "aliases": [], "notes": [note]})
        from lab.concepts import build_trace
        legacy = build_trace("物理AI", [], [item], [note])
        self.assertEqual((legacy["nodes"][0]["date"], legacy["nodes"][0]["dateBasis"]), ("2024-02-05", "published"))
        self.assertTrue(any("未使用旧手动日期" in w for w in legacy["warnings"]))

    def test_chinese_words_and_generic_filler_are_not_fragments(self):
        self.create("原文甲", "物理AI用于抓取积木，这是一个研究。", "2024-01-01")
        self.create("原文乙", "物理AI用于触觉控制，这是一个研究。", "2025-01-01")
        trace = self.post("trace", {"name": "物理AI", "aliases": []})
        self.assertIn("触觉控制", trace["nodes"][1]["added"])
        self.assertIn("抓取积木", trace["nodes"][1]["removed"])
        self.assertNotIn("这是", trace["nodes"][1]["added"])
        self.assertNotIn("一个", trace["nodes"][1]["added"])

    def test_same_day_title_only_and_unknown_do_not_imply_sequence(self):
        a = self.create("第一", "概念X 用于方法甲。", "2024-01-01")
        b = self.create("第二", "概念X 用于方法乙。", "2024-01-01")
        self.create("第三", "概念X 用于方法丙。", "2025-01-01")
        title = self.create("概念X 的目录标题", "正文介绍完全不相关的内容。", "2026-01-01")
        unknown = self.create("未知", "概念X 的无日期资料。")
        trace = self.post("trace", {"name": "概念X", "aliases": []})
        self.assertEqual({n["id"] for n in trace["nodes"][:2]}, {a["id"], b["id"]})
        self.assertTrue(all(not n["added"] and not n["removed"] for n in trace["nodes"]))
        self.assertEqual(trace["undated"][0]["id"], unknown["id"])
        self.assertTrue(any("同日记录" in w and "不代表先后" in w for w in trace["warnings"]))
        self.assertTrue(any(title["id"] in w and "仅标题命中" in w for w in trace["warnings"]))

    def test_same_day_distinct_times_sort_and_compare(self):
        later = self.create("晚", "Concept-X emphasizes contact alignment.", "2025-03-01T23:33:52+08:00")
        earlier = self.create("早", "Concept-X emphasizes pose calibration.", "2025-03-01T19:12:40.123000+08:00")
        trace = self.post("trace", {"name": "Concept-X", "aliases": []})
        self.assertEqual([n["id"] for n in trace["nodes"]], [earlier["id"], later["id"]])
        self.assertEqual([n["time"] for n in trace["nodes"]], ["19:12:40.123000", "23:33:52"])
        self.assertIn("contact", trace["nodes"][1]["added"])
        self.assertIn("calibration", trace["nodes"][1]["removed"])
        self.assertFalse(any("同日记录先后无法确认" in w for w in trace["warnings"]))

    def test_ambiguous_same_day_groups_remain_unordered(self):
        a = self.create("日期补零", "概念甲用于数据分析。", "2025-03-01")
        b = self.create("确切时间", "概念甲用于数据校验。", "2025-03-01T18:00:00+08:00")
        c = self.create("同刻一", "概念甲用于现场测试。", "2025-03-02T12:00:00+08:00")
        d = self.create("同刻二", "概念甲用于设备检查。", "2025-03-02T12:00:00+08:00")
        manual = self.create("手填日期", "概念甲用于人工观察。")
        e = self.create("同日有时间", "概念甲用于日志分析。", "2025-03-03T12:00:00+08:00")
        trace = self.post("trace", {"name": "概念甲", "aliases": [], "notes": [
            {"id": manual["id"], "revision": 1, "date": "2025-03-03", "text": ""}]})
        self.assertEqual({n["id"] for n in trace["nodes"]}, {x["id"] for x in (a, b, c, d, manual, e)})
        self.assertTrue(all("time" not in n and not n["added"] and not n["removed"] for n in trace["nodes"]))
        self.assertTrue(any("不代表先后" in w for w in trace["warnings"]))

    def test_reopen_includes_new_matching_material_and_excludes_archived(self):
        old = self.create("旧资料", "概念X 用于旧实验。", "2024-01-01")
        saved = self.post("save", {"name": "概念X", "aliases": []})
        new = self.create("新资料", "概念X 用于新实验。", "2025-01-01")
        self.workspace.store.archive(old["id"], True)
        reopened = self.post("trace", {"id": saved["id"]})
        self.assertEqual([n["id"] for n in reopened["nodes"]], [new["id"]])
        self.assertEqual(reopened["nodes"][0]["added"], [])

    def test_save_reopen_manual_date_and_stale_note(self):
        item = self.create("研究", "Sim-to-Real uses a simulator.")
        data = {"name": "仿真迁移", "aliases": ["sim to real"], "notes": [
            {"id": item["id"], "revision": 1, "date": "2024-02-03", "text": "编者解读"}]}
        saved = self.post("save", data)
        self.assertEqual((saved["revision"], saved["nodes"][0]["dateBasis"]), (1, "manual"))
        self.assertEqual(saved["nodes"][0]["date"], "2024-02-03")
        self.workspace = Workspace(self.folder, Library(self.engine), self.news)
        self.assertEqual(self.post("trace", {"id": saved["id"]})["notes"], data["notes"])
        self.workspace.store.update(item["id"], title="修订", tags=[], space="默认空间", revision=1,
                                    text="Sim-to-Real employs tactile feedback.")
        fresh = self.post("trace", {"id": saved["id"]})
        self.assertEqual(fresh["undated"][0]["revision"], 2)
        self.assertTrue(any("未应用" in w for w in fresh["warnings"]))
        self.assertEqual(fresh["notes"], data["notes"])
        with self.assertRaises(ValueError):
            self.post("save", {"id": saved["id"], "revision": 1, "notes": [{**data["notes"][0], "text": "改变历史"}]})
        resaved = self.post("save", {"id": saved["id"], "revision": 1, "notes": []})
        self.assertEqual(resaved["notes"], data["notes"])
        self.workspace.store.archive(item["id"], True)
        archived = self.post("trace", {"id": saved["id"]})
        self.assertFalse(archived["nodes"] or archived["undated"])
        self.assertTrue(any("归档" in w for w in archived["warnings"]))

    def test_concurrency_invalid_notes_and_nonfuture_date(self):
        item = self.create("概念", "物理 AI 研究。")
        saved = self.post("save", {"name": "物理AI", "aliases": []})
        with self.assertRaises(ValueError):
            self.post("trace", {"name": "物理AI", "aliases": ["物理 AI"]})
        with self.assertRaises(ValueError):
            self.post("trace", {"name": "物理AI", "aliases": [], "notes": [{"id": item["id"], "revision": 1, "date": "2027-01-01", "text": ""}]})
        def update(_):
            try:
                return self.post("save", {"id": saved["id"], "revision": 1})
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(update, range(2)))
        self.assertEqual(sum(r is not None for r in results), 1)
        self.assertEqual(self.post("trace", {"id": saved["id"]})["revision"], 2)

    def test_demo_uses_supplied_memory_only(self):
        item = self.create("示例原文", "sim to real 提供仿真迁移。")
        mock_module = types.ModuleType("lab.concept_example")
        mock_module.example_items = lambda: [item]
        mock_module.example_notes = lambda: []
        before = self.workspace.catalog()
        with patch.dict(sys.modules, {"lab.concept_example": mock_module}):
            demo = self.post("demo", {})
        self.assertEqual(demo["revision"], 0)
        self.assertEqual(demo["undated"][0]["id"], item["id"])
        self.assertEqual(self.workspace.catalog(), before)
        self.assertEqual(self.workspace.get("/api/knowledge/concepts", {})["concepts"], [])

    def test_http_access_and_list(self):
        server = Server(0, Library(self.engine), folder=self.folder / "http")
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            payload = json.dumps({"name": "触觉", "aliases": []}).encode()
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("POST", "/api/knowledge/concept/save", payload)
                self.assertEqual(conn.getresponse().status, 403)
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("POST", "/api/knowledge/concept/save", payload, {"X-Lab": "1"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response)["revision"], 1)
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("GET", "/api/knowledge/concepts", headers={"X-Lab": "1"})
                self.assertEqual(len(json.load(conn.getresponse())["concepts"]), 1)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


if __name__ == "__main__":
    unittest.main()
