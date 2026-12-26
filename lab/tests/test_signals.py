"""中英文研究选题和证据阶段的离线边界测试。"""

import unittest

from lab.signals import analyze


def story(title: str, summary: str = "", **fields) -> dict:
    return analyze({"title": title, "summary": summary, **fields})


class SignalTests(unittest.TestCase):
    def test_physical_ai(self) -> None:
        for title, tag in [
            ("Motion World Models for Robot Control", "世界模型"),
            ("World Modeling for Motion Forecasting", "世界模型"),
            ("自动驾驶车辆的多传感器标定", "自动驾驶"),
            ("Sim-to-real transfer via a new physics engine", "物理仿真"),
            ("Differentiable Physics Simulation", "物理仿真"),
            ("数字孪生用于复杂环境构建", "数字孪生"),
        ]:
            with self.subTest(title=title):
                signal = story(title)
                self.assertEqual(signal["field"], "物理 AI")
                self.assertIn(tag, signal["tags"])

    def test_embodied_with_multiple_topics(self) -> None:
        for title in [
            "人形机器人运动控制与灵巧手研究",
            "Vision-Language-Action Models via Reinforcement Learning",
            "从模仿学习到机械臂双臂协同",
            "Quadruped locomotion in simulation",
            "Learning dexterous manipulation from video",
        ]:
            with self.subTest(title=title):
                self.assertEqual(story(title)["field"], "具身智能")
        signal = story("VLA 机器人学习和机械臂运动控制", "世界模型与强化学习。")
        self.assertEqual(len(signal["tags"]), 4)
        self.assertIn("VLA", signal["tags"])

    def test_frontier_and_weak_mentions(self) -> None:
        for title in [
            "多智能体的协同推理优化",
            "OpenAI releases a new reasoning model",
            "Building a lower-cost GPU cluster for AI training",
            "SWE-bench 评估新一代编程工具",
            "ABC 发布支持工具调用的大语言模型",
            "Reasoning system guides LLMs to choose the right tool",
        ]:
            with self.subTest(title=title):
                self.assertEqual(story(title)["field"], "AI 前沿")
        self.assertEqual(story("聊天机器人将接入大语言模型")["field"], "AI 前沿")
        self.assertEqual(story("AI 改变一切", feed="openai", topic="人工智能")["field"], "其他")

    def test_marketing_finance_and_unrelated_are_excluded(self) -> None:
        for title, summary in [
            ("新款 AI 手机正式开售", "搭载智能体和本地大模型。"),
            ("新车 OTA 升级支持 CarPlay 和数字钥匙", "语音大模型正式上车。"),
            ("Best deals on robot vacuums", "50% off this week."),
            ("机器人概念股涨停", "机构看好人形机器人。"),
            ("AI chip shares surge after earnings report", ""),
            ("外汇市场交易量回升", "主要货币走势分化。"),
            ("", ""),
        ]:
            with self.subTest(title=title):
                signal = story(title, summary)
                self.assertEqual(signal["field"], "其他")
                self.assertEqual(signal["score"], 0)
                self.assertEqual(signal["tags"], [])
                self.assertEqual(signal["evidence"], "")

    def test_stage_requires_corresponding_observation(self) -> None:
        for summary, stage in [
            ("团队已在仿真环境完成 50 次测试，但尚未把系统用于真机。", "仿真验证"),
            ("We evaluated the controller in simulation, but not on hardware.", "仿真验证"),
            ("团队在真实机械臂上完成了连续抓取。", "真机演示"),
            ("The policy was tested on a physical robot.", "真机演示"),
            ("首批设备已在工厂生产线投入使用。", "实际部署"),
            ("The robots have been deployed at two production sites.", "实际部署"),
            ("团队已完成真机演示，计划明年正式部署。", "真机演示"),
            ("团队在模拟器中部署了程序并完成测试。", "仿真验证"),
        ]:
            with self.subTest(summary=summary):
                signal = story("具身智能控制器", summary)
                self.assertEqual(signal["stage"], stage)
                self.assertTrue(signal["evidence"])
                self.assertIn(signal["evidence"], summary)
                self.assertLessEqual(len(signal["evidence"]), 180)
                self.assertTrue(signal["check"])

    def test_negation_plans_and_generic_mentions_remain_unverified(self) -> None:
        for claim in [
            "项目拟在厂区完成部署。",
            "团队计划在真机上完成抓取测试。",
            "团队尚未在仿真平台完成测试。",
            "是否已在真实工厂部署？",
            "真机测试条件及仿真验证流程",
            "该产品已完成部署测试，仍在评估场地。",
            "The robots have not been deployed in warehouses.",
            "The company plans to deploy robots at three factories.",
            "The proposed method could be tested in simulation.",
            "Robots are increasingly deployed in shared environments.",
            "The model was tested on real-world datasets.",
            "Enabling robot behavior to be simulated and evaluated.",
        ]:
            with self.subTest(claim=claim):
                result = story("机器人运动规划", claim)
                self.assertEqual(result["stage"], "待核实")
                self.assertEqual(result["evidence"], "")

    def test_publication_is_distinct_from_release_and_access_policy(self) -> None:
        for title, expected in [
            ("团队发布多模态推理模型", "模型发布"),
            ("Introducing Gemini 4 Neon", "模型发布"),
            ("New paper on robot learning", "论文发布"),
            ("团队发表人形机器人运动控制论文", "论文发布"),
            ("团队发布新一代智能体评测集", "评测与数据"),
            ("多家企业限制 Anthropic 获取开源模型授权", "行业动态"),
            ("OpenAI seeks partners for an unreleased AI model", "待核实"),
            ("开源模型授权条款解读", "待核实"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(story(title)["stage"], expected)

    def test_preprint_link_needs_an_actual_identifier(self) -> None:
        title = "Improving contact-rich motion planning"
        valid = story(title, url="https://arxiv.org/abs/2501.12345v2")
        self.assertEqual(valid["stage"], "论文发布")
        self.assertIn("预印本", valid["check"])
        self.assertEqual(valid["evidence"], title)
        for url in ("https://arxiv.org/", "https://notarxiv.org/abs/2501.12345"):
            self.assertEqual(story(title, url=url)["stage"], "待核实")

    def test_score_is_deterministic_and_prioritizes_evidence(self) -> None:
        title = "机器人学习中的强化学习"
        pending = story(title)
        actual = story(title, "已在仓库正式投入使用。")
        self.assertGreater(actual["score"], pending["score"])
        self.assertLessEqual(actual["score"], 100)
        self.assertIsInstance(actual["score"], int)
        self.assertEqual(pending, story(title, feed="arxiv_ro", source="测试来源"))
        self.assertEqual(
            set(pending), {"field", "tags", "evidence", "check", "stage", "score"}
        )
