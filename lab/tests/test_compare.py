"""Comparison uses isolated snapshots and mocked providers only."""

import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch

from lab.compare import compare
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server
from lab.workspace import Workspace


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.engine = Mock(spec=Ollama, port=11434)
        self.engine.models.return_value = (None, [])
        self.workspace = Workspace(Path(self.directory), Library(self.engine), Mock())

    def note(self, text):
        return self.workspace.store.create(kind="note", title="记录", tags=[], pages=[(1, text)])

    def run_compare(self, focus, *baselines, **kwargs):
        keys = [focus["id"], *(item["id"] for item in baselines)]
        data = {"focus": keys[0], "baselines": keys[1:],
                "versions": {item["id"]: item["revision"] for item in (focus, *baselines)},
                "question": "", "method": "bm25", **kwargs}
        return self.workspace.post("/api/knowledge/compare", data)

    def test_long_documents_and_separate_baselines(self):
        focus = self.note("前言背景。" * 150 + "机器人抓取实验成功率为 85%，使用仿真环境。")
        old = self.note("无关介绍。" * 150 + "机器人抓取实验成功率为 70%，使用真机环境。")
        same = self.note("机器人抓取实验成功率为 85%，使用仿真环境。")
        result = self.run_compare(focus, old, same, question="机器人抓取实验成功率")
        self.assertEqual(len(result["pairs"]), 2)
        pair = result["pairs"][0]
        self.assertEqual(pair["status"], "incomparable")
        self.assertIn("85%", pair["evidence"][0]["text"])
        self.assertIn("70%", pair["evidence"][1]["text"])
        self.assertEqual(pair["evidence"][0]["id"], focus["id"])
        self.assertEqual(pair["evidence"][1]["id"], old["id"])
        self.assertIn("指定对照顺序", pair["conditions"])

    def test_status_and_date_order(self):
        a = self.note("Robot grasping experiments measured accuracy 80%.")
        b = self.note("Robot grasping experiments measured accuracy 70%.")
        self.assertEqual(self.run_compare(a, b)["pairs"][0]["status"], "different")
        a["published"], b["published"] = "2023-01-01", "2024-01-01"
        result = compare([a, b], "", "bm25", "", self.workspace.library)
        self.assertEqual(result["pairs"][0]["status"], "insufficient")
        unrelated = self.note("天文学家观察了遥远星系。"); self.assertEqual(self.run_compare(a, unrelated)["pairs"][0]["status"], "insufficient")
        duplicate = self.note("Robot grasping experiments measured accuracy 80%.")
        self.assertEqual(self.run_compare(a, duplicate)["pairs"][0]["status"], "same")

    def test_validation_and_no_runtime_content(self):
        a, b = self.note("私密内容 A"), self.note("私密内容 B")
        self.run_compare(a, b, question="私密问题")
        logs = json.dumps(self.workspace.runtime.runs(), ensure_ascii=False)
        self.assertNotIn("私密", logs)
        for data in (
            {"focus": a["id"], "baselines": [a["id"]], "versions": {a["id"]: 1}},
            {"focus": a["id"], "baselines": [b["id"]], "versions": {a["id"]: 1}},
            {"focus": a["id"], "baselines": [b["id"]], "versions": {a["id"]: True, b["id"]: 1}},
        ):
            with self.assertRaises(ValueError):
                self.workspace.post("/api/knowledge/compare", {"method": "bm25", **data})
        self.workspace.store.archive(b["id"], True)
        with self.assertRaises(ValueError):
            self.run_compare(a, b)
        self.workspace.runtime.enable("compare", False)
        with self.assertRaises(ValueError):
            self.run_compare(a, b)

    def test_model_validation_and_vector_fallback(self):
        a = self.note("Robot grasping experiment measured accuracy 80%.")
        b = self.note("Robot grasping experiment measured accuracy 70%.")
        backend = Mock()
        backend.complete.return_value = '{"pairs":[{"index":0,"delta":"accuracy 99%","conditions":"x","impact":"x","check":"x"}]}'
        with patch("lab.compare.backends", return_value={"model": backend}):
            result = self.run_compare(a, b, method="vector", generator="model")
        self.assertEqual(result["mode"], "local")
        self.assertEqual(result["method"], "bm25")
        self.assertEqual(len(result["warnings"]), 2)
        sent = backend.complete.call_args.args[1]
        self.assertNotIn(a["id"], sent)
        self.assertNotIn("记录", sent)

    def test_generated_result_and_revision_conflict(self):
        a = self.note("机器人抓取实验成功率达到 80%。")
        b = self.note("机器人抓取实验成功率达到 70%。")
        backend = Mock()
        def answer(system, user):
            payload = json.loads(user)
            return json.dumps({"pairs": [{"index": p["index"], "new_quote": p["new"],
                    "old_quote": p["baseline"], "explanation": "机器人抓取实验成功率的两处记录不同。"}
                    for p in payload["pairs"]]}, ensure_ascii=False)
        backend.complete.side_effect = answer
        with patch("lab.compare.backends", return_value={"test-model": backend}):
            result = self.run_compare(a, b, generator="test-model")
        self.assertEqual(result["mode"], "generated")
        self.assertEqual(result["pairs"][0]["status"], "different")
        self.workspace.store.update(b["id"], title="新版", tags=[], space="默认空间", revision=b["revision"])
        with self.assertRaises(ValueError):
            self.run_compare(a, b)

    def test_different_metric_is_incomparable(self):
        a = self.note("机器人抓取实验准确率为 80%。")
        b = self.note("机器人抓取实验召回率为 70%。")
        self.assertEqual(self.run_compare(a, b)["pairs"][0]["status"], "incomparable")

    def test_vague_claims_and_both_conditions(self):
        a = self.note("机器人平台开创卓越智能体验，打造领先未来。")
        b = self.note("机器人平台带来出色智能体验，赋能美好未来。")
        self.assertEqual(self.run_compare(a, b)["pairs"][0]["status"], "insufficient")
        a = self.note("Our robot platform offers a revolutionary intelligent future.")
        b = self.note("Our robot platform offers a groundbreaking intelligent future.")
        self.assertEqual(self.run_compare(a, b)["pairs"][0]["status"], "insufficient")
        a = self.note("机器人抓取在仿真和真机测试，成功率为80%。")
        b = self.note("机器人抓取在仿真和真机测试，成功率为70%。")
        result = self.run_compare(a, b)["pairs"][0]
        self.assertEqual(result["status"], "different")
        self.assertIn("80%", result["delta"])
        self.assertIn("70%", result["delta"])

    def test_stage_and_trial_count_differences(self):
        a = self.note("机械臂项目开展真实试点，尚未量产。")
        b = self.note("机械臂项目计划量产。")
        pair = self.run_compare(a, b)["pairs"][0]
        self.assertEqual(pair["status"], "incomparable")
        self.assertIn("阶段", pair["conditions"])
        self.assertIn("试点", pair["conditions"])
        self.assertIn("计划", pair["conditions"])
        for new, old, x, y in (("机械臂抓取测试 200 次，成功率 84%。", "机械臂抓取测试 20 次，成功率 76%。", "200", "20"),
                               ("Robot grasp testing involved 230 trials, success rate 84%.", "Robot grasp testing involved 80 trials, success rate 76%.", "230", "80")):
            pair = self.run_compare(self.note(new), self.note(old))["pairs"][0]
            self.assertEqual(pair["status"], "incomparable")
            self.assertIn("测试次数", pair["conditions"])
            self.assertIn(x, pair["conditions"])
            self.assertIn(y, pair["conditions"])
            self.assertNotIn("百分点", pair["delta"])

    def test_question_relevance_and_specific_percentage(self):
        text = "机械臂抓取积木测试，成功率为84%。"
        pair = self.run_compare(self.note(text), self.note(text), question="电池寿命是多少？")["pairs"][0]
        self.assertEqual(pair["status"], "insufficient")
        a = self.note("团队于2025年开始机械臂抓取评测。抓取成功率为84%。")
        b = self.note("团队于2024年开始机械臂抓取评测。抓取成功率为76%。")
        pair = self.run_compare(a, b, question="抓取成功率")["pairs"][0]
        self.assertEqual(pair["status"], "different")
        self.assertIn("76%", pair["delta"])
        self.assertIn("84%", pair["delta"])
        self.assertIn("暂不相减", pair["delta"])
        self.assertNotIn("2025", pair["delta"])
        self.assertIn("未明确", pair["conditions"])
        a = self.note("团队于2025年开始真机机械臂抓取评测，测试 100 次。抓取成功率为84%。")
        b = self.note("团队于2024年开始真机机械臂抓取评测，测试 100 次。抓取成功率为76%。")
        pair = self.run_compare(a, b, question="抓取成功率")["pairs"][0]
        self.assertIn("抓取成功率从 76% 到 84%", pair["delta"])
        self.assertIn("8 个百分点", pair["delta"])
        self.assertNotIn("2025", pair["delta"])

    def test_simulation_separate_and_ambiguous_percentages(self):
        a = self.note("机械臂抓取真机测试 100 次，成功率为84%。")
        b = self.note("机械臂抓取仿真测试 100 次，成功率为96%。")
        pair = self.run_compare(a, b, question="抓取成功率")["pairs"][0]
        self.assertEqual(pair["status"], "incomparable")
        self.assertIn("真机 84%", pair["delta"])
        self.assertIn("仿真 96%", pair["delta"])
        self.assertNotIn("百分点", pair["delta"])
        self.assertIn("相同环境", pair["check"])
        ambiguous = self.note("机械臂抓取真机测试 100 次，成功率为84%。另一批成功率为90%。")
        same_env = self.note("机械臂抓取真机测试 100 次，成功率为76%。")
        pair = self.run_compare(ambiguous, same_env, question="抓取成功率")["pairs"][0]
        self.assertNotIn("百分点", pair["delta"])

    def test_qualified_percentages_preserve_original_limits(self):
        for new, old in (("不超过84%", "超过76%"), ("约84%", "约76%"),
                         ("不低于84%", "不高于76%"), ("<84%", ">76%"),
                         ("70-84%", "65-76%"), ("目标84%", "目标76%"),
                         ("未达到84%", "未达到76%"), ("84%左右", "76%左右")):
            a = self.note(f"机械臂真机抓取积木测试100次，成功率{new}。")
            b = self.note(f"机械臂真机抓取积木测试100次，成功率{old}。")
            pair = self.run_compare(a, b, question="抓取成功率")["pairs"][0]
            self.assertNotIn("百分点", pair["delta"], (new, old, pair))
            self.assertEqual(pair["delta"].count(new), 1)
            self.assertEqual(pair["delta"].count(old), 1)
        for new, old in (("at least 84%", "under 76%"), ("approximately 84%", "about 76%"),
                         ("70 to 84%", "65 to 76%"), ("~84%", "~76%"),
                         ("not 84%", "not 76%"), ("target 84%", "target 76%")):
            a = self.note(f"Robot real-world grasping of blocks, 100 trials, success rate {new}.")
            b = self.note(f"Robot real-world grasping of blocks, 100 trials, success rate {old}.")
            pair = self.run_compare(a, b, question="grasping success rate")["pairs"][0]
            self.assertNotIn("百分点", pair["delta"], (new, old, pair))
            self.assertIn(new, pair["delta"])
            self.assertIn(old, pair["delta"])
        backend = Mock()
        a = self.note("机器人真机抓取积木测试100次，成功率不超过84%。")
        b = self.note("机器人真机抓取积木测试100次，成功率超过76%。")
        with patch("lab.compare.backends", return_value={"model": backend}):
            result = self.run_compare(a, b, generator="model")
        self.assertEqual(result["mode"], "local")
        backend.complete.assert_not_called()

    def test_task_matching_subject_only_query_and_equal_values(self):
        a = self.note("机械臂在真机上开门，测试100次，成功率84%。")
        b = self.note("机械臂在真机上折叠衣服，测试100次，成功率76%。")
        pair = self.run_compare(a, b)["pairs"][0]
        self.assertEqual(pair["status"], "insufficient")
        self.assertIn("任务", pair["delta"])
        self.assertNotIn("百分点", pair["delta"])
        a = self.note("机器人真机抓取积木测试100次，成功率为84%。")
        b = self.note("机器人真机抓取积木测试100次，成功率为76%。")
        pair = self.run_compare(a, b, question="机器人电池寿命是多少？")["pairs"][0]
        self.assertEqual(pair["status"], "insufficient")
        self.assertNotIn("百分点", pair["delta"])
        pair = self.run_compare(a, b, question="机器人的抓取成功率是多少？")["pairs"][0]
        self.assertIn("8 个百分点", pair["delta"])
        b = self.note("机器人真机抓取积木经过100次测试，成功率84%。")
        pair = self.run_compare(a, b, question="抓取成功率")["pairs"][0]
        self.assertIn("均为 84%", pair["delta"])
        self.assertNotIn("从 84% 到 84%", pair["delta"])

    def test_demo_is_ephemeral_and_uses_optional_plugin(self):
        demo = self.workspace.post("/api/knowledge/compare-demo", {"method": "bm25"})
        self.assertEqual(len(demo["items"]), 3)
        self.assertTrue(all(i["space"] == "教学模拟" and "pages" not in i for i in demo["items"]))
        self.assertEqual([p["status"] for p in demo["result"]["pairs"]], ["different", "incomparable"])
        self.assertEqual(self.workspace.catalog()["items"], [])
        self.assertEqual(self.workspace.runtime.runs()[0]["steps"][0]["id"], "compare")
        with self.assertRaises(ValueError):
            self.workspace.post("/api/knowledge/compare-demo", {"method": "bm25", "generator": "model"})
        self.workspace.runtime.enable("compare", False)
        with self.assertRaises(ValueError):
            self.workspace.post("/api/knowledge/compare-demo", {"method": "bm25"})
        self.assertEqual(self.workspace.catalog()["items"], [])

    def test_demo_http_and_local_guard(self):
        server = Server(0, Library(self.engine), folder=Path(self.directory) / "http")
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("POST", "/api/knowledge/compare-demo", '{"method":"bm25"}', {"X-Lab": "1"})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                result = json.load(response)
                self.assertEqual(len(result["result"]["pairs"]), 2)
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                conn.request("POST", "/api/knowledge/compare-demo", '{"method":"bm25"}')
                self.assertEqual(conn.getresponse().status, 403)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


if __name__ == "__main__":
    unittest.main()
