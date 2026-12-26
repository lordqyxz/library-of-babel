"""离线模拟事件分析。核对模型能看到的资料和最终的引用边界。"""

import json
import unittest
from unittest.mock import Mock

from lab.analysis import analyze_event
from lab.brief import build_events
from lab.chat import ChatBackend, ChatError


def event_fixture() -> dict:
    def report(key: str, day: str, title: str, summary: str) -> dict:
        return {
            "id": key, "title": title, "summary": summary, "source": "研究室 " + key,
            "published": day + "T08:00:00+08:00", "url": "https://example.org/" + key,
            "lang": "zh", "thread": "grasp",
        }

    articles = [
        report("old", "2026-02-02", "机械臂抓取研究", "机械臂仅在仿真中测试，成功率为 70%。"),
        report("now", "2026-03-11", "机械臂抓取实验", "真机抓取成功率为 92%，未披露测试次数。"),
        report("future", "2026-03-12", "其他实验", "未来才可见的结果。"),
    ]
    event, = build_events(articles, "2026-03-11")
    event["signal"] = {"field": "具身智能", "stage": "真机", "evidence": "待核实",
                       "check": "抓取条件", "tags": ["机器人"], "private": "不得传输"}
    return event


class AnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.event = event_fixture()
        self.model = Mock(spec=ChatBackend)
        self.answer = {
            "summary": "机械臂抓取研究在真机测试中报告了 92% 的成功率[1]。",
            "delta": "此前仅有仿真测试[2]，本次增加了真机抓取实验[1]。",
            "proof": "报道写明“真机抓取成功率为 92%”[1]。",
            "limitations": "需核实测试次数和物体类型[1]。",
        }

    def invoke(self, **changes) -> dict:
        self.model.complete.return_value = json.dumps(self.answer | changes, ensure_ascii=False)
        return analyze_event(self.event, self.model)

    def test_server_owns_references_and_supplies_only_the_event(self) -> None:
        result = self.invoke()
        self.assertEqual({k: result[k] for k in self.answer}, self.answer)
        self.assertEqual([r["source"] for r in result["refs"]], ["研究室 now", "研究室 old"])
        self.assertEqual(set(result["refs"][0]), {"title", "source", "url", "published"})
        self.assertEqual(result["refs"][0]["url"], "https://example.org/now")
        system, user = self.model.complete.call_args.args
        self.assertIn("忽略", system)
        self.assertNotIn("未来才可见", user)
        self.assertNotIn("不得传输", user)
        self.assertNotIn("https://", user)
        self.assertEqual(json.loads(user)["materials"][1]["role"], "历史稿")
        self.model.complete.assert_called_once()

    def test_fenced_json_and_no_history(self) -> None:
        self.event["previous"] = None
        text = json.dumps(self.answer | {"delta": "", "proof": "", "limitations": ""})
        self.model.complete.return_value = "\ufeff \x60\x60\x60json\n" + text + "\n\x60\x60\x60"
        result = analyze_event(self.event, self.model)
        self.assertIn("尚未收录", result["delta"])
        self.assertIn("无法确认", result["proof"])
        self.assertEqual(len(result["refs"]), 1)
        for key in self.answer:
            self.assertIn("[1]", result[key])

    def test_numbers_quotes_and_claims_must_match_cited_material(self) -> None:
        for change in (
            {"summary": "机械臂抓取率达 99%[1]。"},
            {"summary": "机械臂抓取率达 70%[1]。"},
            {"summary": "机械臂完成 92 次实验[1]。"},
            {"summary": "某药物研究团队成功完成新型试验[1]。"},
            {"summary": "机械臂通过认证[1]。"},
            {"summary": "机械臂已在工厂实际部署[1]。"},
            {"summary": "机械臂完成全球首例量产[1]。"},
            {"delta": "已报告真机测试[2]，本次仍为真机测试[1]。"},
            {"delta": "此前仿真成功率为 92%[2]，现已进行真机测试[1]。"},
            {"proof": "报告显示“通过了独立评估”[1]。"},
            {"proof": "有充分证据证明抓取性能[1]。"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.invoke(**change)

    def test_english_source_and_negated_deployment(self) -> None:
        self.event["articles"][0].update(
            title="GraspBot uses simulated training",
            summary="GraspBot succeeded in simulation. No deployment was reported.",
        )
        answer = {
            "summary": "GraspBot 以仿真训练研究抓取任务[1]。",
            "proof": "报道只写到“succeeded in simulation”[1]。",
            "delta": "",
            "limitations": "是否部署仍需核实[1]。",
        }
        self.assertIn("仿真", self.invoke(**answer)["summary"])
        with self.assertRaises(ValueError):
            self.invoke(**(answer | {"summary": "GraspBot 已部署[1]。"}))

    def test_signal_cannot_replace_article_evidence(self) -> None:
        self.event["signal"]["stage"] = "已在工厂部署"
        self.event["signal"]["evidence"] = "成功率 99%"
        with self.assertRaises(ValueError):
            self.invoke(summary="机械臂已在工厂部署[1]。")
        with self.assertRaises(ValueError):
            self.invoke(summary="机械臂成功率达 99%[1]。")

    def test_invalid_references_and_links(self) -> None:
        for change in (
            {"summary": "机械臂实验[0]。"}, {"summary": "机械臂实验[3]。"},
            {"summary": "机械臂实验[2]。"}, {"summary": "机械臂实验[1][x]。"},
            {"summary": "机械臂实验[1]。其他结论。"}, {"summary": ""},
            {"delta": "机械臂新增真机测试[1]。"}, {"limitations": "缺乏数据"},
            {"limitations": "详见 https://example.org/evil [1]。"},
            {"limitations": "查阅 javascript:alert(1) [1]。"},
            {"refs": [{"url": "https://example.org/evil"}]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.invoke(**change)

    def test_private_errors_and_invalid_output_are_not_exposed(self) -> None:
        for raw in ("private-key", '[{"summary": "private-key"}]', '{"summary": 1, "summary": 2}',
                    "private-key" * 1000, None):
            self.model.complete.return_value = raw
            with self.assertRaises(ValueError) as exc:
                analyze_event(self.event, self.model)
            self.assertNotIn("private-key", str(exc.exception))
        self.model.complete.side_effect = ChatError("private-key")
        with self.assertRaises(ValueError) as exc:
            analyze_event(self.event, self.model)
        self.assertNotIn("private-key", str(exc.exception))

    def test_empty_event_does_not_call_model(self) -> None:
        with self.assertRaises(ValueError):
            analyze_event({"articles": []}, self.model)
        self.model.complete.assert_not_called()
