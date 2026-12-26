"""Fusion and evidence gates using only synthetic data and mocked models."""
import unittest
from unittest.mock import Mock, patch

from lab.library import Document, Library, Passage, _evidence_status
from lab.evidence import answer_signal
from lab.ollama import Ollama
from lab.ranking import rank


class RetrievalEvidenceTests(unittest.TestCase):
    def test_reason_requires_causal_statement(self):
        question = "活动为何取消？"
        for text in ("活动因强降雨取消。", "活动因道路封闭而取消。", "活动由于场地维修而取消。"):
            self.assertTrue(answer_signal(question, text)[0], text)
        for text in ("活动取消，未说明原因。", "活动原因不明，因此取消。", "影响因素仍待研究。", "活动资料打印完成。"):
            self.assertFalse(answer_signal(question, text)[0], text)

    def test_responsibility_matches_action_not_permission_or_plan(self):
        question = "由谁负责设备检查？"
        self.assertTrue(answer_signal(question, "张工负责采购，李工负责设备检查。")[0])
        self.assertTrue(answer_signal(question, "李工负责检查设备。")[0])
        self.assertTrue(answer_signal("设备检查的负责人是谁？", "设备检查负责人是李工。")[0])
        self.assertFalse(answer_signal("设备检查的负责人是谁？", "设备检查负责人未知。")[0])
        for text in ("张工批准设备检查，李工负责采购。", "计划由李工负责设备检查。", "李工负责资料归档。", "未说明设备检查负责人。"):
            self.assertFalse(answer_signal(question, text)[0], text)
        self.assertFalse(answer_signal(question, "张工负责采购设备，李工负责检查报告。")[0])

    def test_dates_times_and_quantities_have_distinct_evidence(self):
        for text in ("会议于2025年3月4日召开。", "会议于3月4日召开。", "The meeting occurred on March 4, 2025.", "The meeting occurred on 4 March 2025.", "会议于2025-03-04召开。"):
            self.assertTrue(answer_signal("会议在几月几日召开？", text)[0], text)
        for text in ("会议去年召开。", "会议于2025年召开。", "会议日期待定。", "会议尚未召开。"):
            self.assertFalse(answer_signal("会议在几月几日召开？", text)[0], text)
        for text in ("会议昨天下午举行。", "会议于14:30召开。", "The meeting happened yesterday.", "The meeting occurred on 4 March 2025."):
            self.assertTrue(answer_signal("会议何时召开？", text)[0], text)
        for text in ("会议由团队组织。", "会议时间待定。", "会议预计于3月4日举行。"):
            self.assertFalse(answer_signal("会议何时召开？", text)[0], text)
        self.assertTrue(answer_signal("会议几点召开？", "会议下午三点召开。")[0])
        self.assertFalse(answer_signal("会议几点召开？", "会议于3月4日召开。")[0])
        self.assertTrue(answer_signal("会议持续多少分钟？", "会议持续30分钟。")[0])
        self.assertFalse(answer_signal("会议有多少次？", "会议记录于 March 4, 2025 发布。")[0])
        self.assertFalse(answer_signal("会议有多少次？", "这是一个会议记录。")[0])
        self.assertTrue(answer_signal("会议有多少次？", "本周共举行3次会议。")[0])
        self.assertIsNone(answer_signal("什么时候需要更换？", "读数异常时需要更换。")[0])

    def test_passive_responsibility_requires_named_actor_and_relevant_action(self):
        self.assertTrue(answer_signal("设备检查由谁执行？", "设备检查由李工执行。")[0])
        self.assertTrue(answer_signal("谁来回复客户？", "客户由王工回复。")[0])
        self.assertTrue(answer_signal("谁承担设备检查？", "设备检查由李工承担。")[0])
        for text in ("设备检查可能由李工执行。", "设备检查不是由李工执行。", "设备检查由系统执行。", "报告检查由李工执行。", "设备检查由某人执行。"):
            self.assertFalse(answer_signal("设备检查由谁执行？", text)[0], text)

    def test_method_requires_steps_and_preserves_negative_actions(self):
        for question in ("用什么方法判断密封状态？", "怎么判断密封状态？"):
            self.assertTrue(answer_signal(question, "通过观察压力变化判断密封状态。")[0])
            self.assertFalse(answer_signal(question, "目标是判断密封状态，未描述如何进行检查。")[0])
        self.assertTrue(answer_signal("如何判断是否需要更换？", "观察压力变化；若读数稳定，无需更换。")[0])
        self.assertIsNone(answer_signal("是否需要更换？", "无需更换。")[0])
        self.assertIsNone(answer_signal("负责人是否同意？", "负责人未同意。")[0])

    def test_which_model_synonyms(self):
        for question in ("选哪款？", "选哪一款？", "哪款适合这项工作？", "哪一款适合这项工作？"):
            self.assertTrue(answer_signal(question, "采用型号 AX-3 进行处理。")[0])
            self.assertFalse(answer_signal(question, "需要选择合适的设备，尚未确定型号。")[0])
    def test_fusion_preserves_raw_rankings_and_resists_weak_lexical_overlap(self):
        query = "什么时候需要更换阀门密封圈"
        texts = ["需要更换其他零件的通用流程", "发现阀门密封圈裂纹应立即替换"]
        vectors = [[0.7, 0.7141428429], [0.9, 0.4358898944]]
        baseline = rank(query, texts, vectors=vectors, query_vector=[1, 0])
        adaptive = rank(query, texts, vectors=vectors, query_vector=[1, 0], fusion="adaptive")
        self.assertEqual(adaptive["bm25"], baseline["bm25"])
        self.assertEqual(adaptive["vector"], baseline["vector"])
        self.assertEqual(adaptive["hybrid"][0]["index"], 1)

    def test_precise_evidence_can_break_close_semantic_tie(self):
        result = rank("铜管接口漏水", ["铜管接口漏水应检查密封垫", "设备连接出现问题"],
                      vectors=[[0.80, 0.60], [0.82, 0.5723635]], query_vector=[1, 0], fusion="adaptive")
        self.assertEqual(result["vector"][0]["index"], 1)
        self.assertEqual(result["hybrid"][0]["index"], 0)

    def test_insufficient_never_calls_generator_but_keeps_hits(self):
        engine = Mock(spec=Ollama, port=11435)
        engine.models.return_value = (None, ["demo"])
        engine.answer.return_value = "模拟回答 [1]"
        lib = Library(engine)
        lib.documents = {"a": Document("租用记录", [Passage(1, 1, "租用价格尚未公布，场地允许提前预约。")])}
        with patch("lab.library.backends", return_value={"local": Mock()}):
            result = lib.search("场地租金多少钱？", ["a"], method="bm25", generator="local")
            self.assertEqual(result["mode"], "insufficient")
            self.assertEqual(result["evidenceStatus"], "insufficient")
            self.assertTrue(result["answer"].startswith("所选资料中没有找到足够的依据"))
            self.assertTrue(result["sources"])
            engine.answer.assert_not_called()
            lib.documents["a"] = Document("租用记录", [Passage(1, 1, "场地租金每月为 500 元。")])
            valid = lib.search("场地租金多少钱？", ["a"], method="bm25", generator="local")
            self.assertEqual(valid["evidenceStatus"], "sufficient")
            self.assertEqual(valid["evidenceOrder"], [str(valid["scores"]["bm25"][0]["index"])])
            engine.answer.assert_called_once()

    def test_missing_count_month_and_condition_mismatch(self):
        scores = {"bm25": [{"index": 0}], "vector": [], "hybrid": []}
        for question, passage in (("十一月鸟类数量是多少？", "鸟类常在湿地迁徙。"),
                                  ("真机抓取测试结果？", "仿真抓取测试进行了多次。"),
                                  ("4℃条件下的保存方法？", "在 8℃ 条件下保存。"),
                                  ("成功率是多少？", "成功率尚在统计中。")):
            with self.subTest(question=question):
                self.assertFalse(_evidence_status(question, [passage], scores, "bm25")[0])
        self.assertTrue(_evidence_status("场地租金多少钱？", ["场地租金每月 500 元。"], scores, "bm25")[0])

    def test_identity_time_condition_and_non_disclosure(self):
        scores = {"bm25": [{"index": 0}], "vector": [{"index": 0, "score": .75}], "hybrid": [{"index": 0}]}
        negatives = (("型号 A-12 怎样维护？", "A-13 应定期清洗。", "设备指南"),
                     ("Version R2 operating procedure?", "Version R3 uses a dry filter.", "Service manual"),
                     ("2024年温室记录有哪些？", "2025年温室记录。", "年度概览"),
                     ("1月的鸟类记录？", "11月鸟类记录完整。", "观测记录"),
                     ("4℃下怎样保存样品？", "14℃下保存样品。", "保存指南"),
                     ("在冷藏条件下如何保存样品？", "常温条件下应遮光保存样品。", "保存指南"),
                     ("规格是多少？", "规格尚未公布；另有 50 项记录。", "规格说明"),
                     ("每月租金多少钱？", "租金未知；场地提供 50 个座位，停车费用为 20 元。", "场地租金"),
                     ("每月租金多少钱？", "租金条款另见协议。停车票价 20 元。", "场地租金"),
                     ("湿地有多少只候鸟？", "湿地候鸟迁徙，参与调查的研究员有 10 名。", "湿地记录"))
        for question, body, title in negatives:
            with self.subTest(question=question):
                self.assertFalse(_evidence_status(question, [body], scores, "hybrid", title=title)[0])
        self.assertTrue(_evidence_status("型号 A-12 怎样维护？", ["定期清洗并检查密封。"], scores, "hybrid", title="型号 A-12 维护指南")[0])
        self.assertTrue(_evidence_status("4℃下怎样保存样品？", ["冷藏保存样品。"], scores, "hybrid", title="4摄氏度保存指南")[0])
        self.assertTrue(_evidence_status("成本为什么降低？", ["成本降低是因为运输距离缩短。"], scores, "bm25")[0])
        self.assertTrue(_evidence_status("能否免费使用？", ["这个服务可以免费使用。"], scores, "bm25")[0])

    def test_weak_single_overlap_does_not_unlock_hybrid(self):
        scores = {"bm25": [{"index": 0}], "vector": [{"index": 0, "score": .55}], "hybrid": [{"index": 0}]}
        self.assertFalse(_evidence_status("湿地的迁徙鸟类为何减少？", ["湿地调查记录。"], scores, "hybrid")[0])
        self.assertFalse(_evidence_status("量子模型产生什么影响？", ["量子模型的介绍。"], scores, "hybrid")[0])

    def test_fallback_reports_actual_method(self):
        engine = Mock(spec=Ollama, port=11435)
        engine.models.return_value = (None, [])
        lib = Library(engine)
        lib.documents = {"a": Document("记录", [Passage(1, 1, "场地租金每月 500 元。")])}
        result = lib.search("场地租金多少钱？", ["a"], method="hybrid")
        self.assertEqual(result["method"], "bm25")
        self.assertIsNone(result["fusion"])
        self.assertTrue(result["warnings"])

    def test_generated_citations_map_to_returned_evidence_order(self):
        engine = Mock(spec=Ollama, port=11435)
        engine.models.return_value = (None, ["demo"])
        engine.answer.return_value = "答案 [1]"
        lib = Library(engine)
        lib.documents = {"a": Document("甲", [Passage(1, 1, "花园的灌溉安排。")]),
                         "b": Document("乙", [Passage(2, 1, "租金为每月 500 元。")])}
        with patch("lab.library.backends", return_value={"local": Mock()}):
            result = lib.search("租金多少钱？", ["a", "b"], method="bm25", generator="local")
        self.assertEqual(result["evidenceOrder"], ["1"])
        self.assertEqual(result["sources"][result["evidenceOrder"][0]]["id"], "b")
        self.assertEqual(engine.answer.call_args.args[2], [result["sources"]["1"]["text"]])
        self.assertIn("[1]", result["answer"])

    def test_offline_meeting_decision_without_vector(self):
        engine = Mock(spec=Ollama, port=11435)
        engine.models.return_value = (None, [])
        lib = Library(engine)
        lib.documents = {"a": Document("例会纪要", [Passage(1, 1, "# 例会纪要\n本周会议决定先复核标定，再执行机械臂抓取实验。")])}
        result = lib.search("本周会议决定先复核什么？", ["a"], method="bm25")
        self.assertEqual(result["evidenceStatus"], "sufficient")
        self.assertIn("复核标定", result["answer"])

    def test_document_identity_promotes_answer_page_without_changing_raw_rank(self):
        query = "2025年 A-17 的测试次数是多少？"
        texts = ["设备 A-17\n本手册记录设备概况。", "设备 A-17\n测试次数为 12 次。",
                 "设备 B-18\n测试次数为 20 次。"]
        vectors = [[.78, .62578], [.79, .61311], [.82, .57236]]
        kwargs = {"vectors": vectors, "query_vector": [1, 0]}
        raw = rank(query, texts, **kwargs)
        result = rank(query, texts, **kwargs, fusion="adaptive", document_groups=[0, 0, 1],
                      document_heads=["设备 A-17\n2025年 A-17 概况", "设备 A-17\n2025年 A-17 概况",
                                      "设备 B-18\n2025年 B-18 概况"])
        self.assertEqual(result["bm25"], raw["bm25"])
        self.assertEqual(result["vector"], raw["vector"])
        self.assertEqual(result["hybrid"][0]["index"], 1)
        scores = {"bm25": [{"index": 0}], "hybrid": [{"index": 0}],
                  "vector": [{"index": 0, "score": .75}]}
        self.assertTrue(_evidence_status(query, ["测试次数为 12 次。"], scores, "hybrid",
                                         identity_context="2025年 A-17 概况")[0])
        self.assertFalse(_evidence_status(query, ["B-18 的测试次数为 12 次。"], scores, "hybrid",
                                          identity_context="2025年 A-17 概况")[0])

    def test_number_value_units_and_scoped_nondisclosure(self):
        scores = {"bm25": [{"index": 0}], "hybrid": [{"index": 0}],
                  "vector": [{"index": 0, "score": .75}]}
        self.assertFalse(_evidence_status("2025年设备的测量数值是多少？", ["设备在2025年完成测量。"], scores, "hybrid")[0])
        self.assertFalse(_evidence_status("A-17 的采样频率是多少？", ["A-17 的颜色是蓝色。"], scores, "hybrid")[0])
        for value in ("400Hz", "400 Hz"):
            self.assertTrue(_evidence_status("A-17 的采样频率是多少？", [f"采样频率为 {value}。"], scores, "hybrid", identity_context="A-17")[0])
            self.assertTrue(_evidence_status("400Hz 条件下如何采集？", [f"采用 {value} 进行采集。"], scores, "hybrid")[0])
        self.assertFalse(_evidence_status("400 Hz 条件下如何采集？", ["采用 1400Hz 进行采集。"], scores, "hybrid")[0])
        self.assertTrue(_evidence_status("场地租金多少钱？", ["场地租金每月500元，座位数尚未公布。"], scores, "hybrid")[0])
        for body in ("同一项目保留了另一份说明。", "上一年完成同一项目。", "记录日期为 2025年12月24日。"):
            self.assertFalse(_evidence_status("2025年 A-17 的容量是多少？", [body], scores, "hybrid",
                                              identity_context="2025年 A-17 文件")[0])

    def test_chinese_rare_head_phrase_and_cross_language_limit_one(self):
        query = "蓝陶釉层脱落怎么处理？"
        texts = ["应先清理再进行修补。", "应先清理再进行修补。"]
        kwargs = {"vectors": [[.70, .71414], [.71, .7042]], "query_vector": [1, 0], "fusion": "adaptive"}
        without = rank(query, texts, **kwargs)
        with_heads = rank(query, texts, **kwargs, document_groups=[0, 1],
                          document_heads=["蓝陶釉层脱落调查", "其他资料"])
        self.assertEqual(without["hybrid"][0]["index"], 1)
        self.assertEqual(with_heads["hybrid"][0]["index"], 0)
        engine = Mock(spec=Ollama, port=11435)
        engine.models.return_value = ("bge-m3", [])
        engine.embed.side_effect = lambda model, texts: ([[.56, .82849], [.50, .866025]] if len(texts) == 2 else [[1, 0]])
        lib = Library(engine)
        lib.documents = {"a": Document("维修手册", [Passage(1, 1, "Use a clean cloth to wipe the surface.")]),
                         "b": Document("其他资料", [Passage(1, 1, "A separate catalogue lists the equipment.")])}
        result = lib.search("如何清洁表面？", ["a", "b"], method="hybrid", limit=1)
        self.assertEqual(result["evidenceStatus"], "sufficient")
        self.assertEqual(len(result["scores"]["vector"]), 1)
        self.assertEqual(result["sources"][result["evidenceOrder"][0]]["id"], "a")

    def test_rare_head_phrase_within_matching_year(self):
        query = "2025年蓝陶釉层脱落怎么处理？"
        texts = ["应先清理再进行修补。"] * 3
        result = rank(query, texts, vectors=[[.70, .71414], [.71, .7042], [.72, .69397]],
                      query_vector=[1, 0], fusion="adaptive", document_groups=[0, 1, 2],
                      document_heads=["2025年蓝陶釉层调查", "2025年金属涂层调查", "2023年蓝陶釉层调查"])
        self.assertEqual(result["hybrid"][0]["index"], 0)

    def test_typed_identity_low_vector_and_cross_language_answers(self):
        scores = {"bm25": [], "hybrid": [{"index": 2}], "vector": [
            {"index": 0, "score": .68}, {"index": 1, "score": .60}, {"index": 2, "score": .31}]}
        self.assertTrue(_evidence_status("型号 A-17 的测试次数是多少？", ["2025年测试次数为12次。"], scores,
                                         "hybrid", identity_context="型号 A-17")[0])
        self.assertFalse(_evidence_status("2025年型号 A-17 的测试次数是多少？", ["2025年 B-18 的测试次数为12次。"],
                                          scores, "hybrid", identity_context="2025年型号 A-17")[0])
        cross = {"bm25": [], "hybrid": [{"index": 0}], "vector": [
            {"index": 0, "score": .56}, {"index": 1, "score": .50}]}
        self.assertTrue(_evidence_status("哪项工作研究了视觉策略？", ["The paper studies visual policies for manipulation."], cross, "hybrid")[0])
        self.assertTrue(_evidence_status("为什么轨迹难以保持？", ["Noisy observations can hurt trajectory tracking."], cross, "hybrid")[0])
        second = {"bm25": [], "hybrid": [{"index": 1}], "vector": [
            {"index": 0, "score": .58}, {"index": 1, "score": .56}]}
        self.assertTrue(_evidence_status("如何清洁表面？", ["Use a clean cloth to wipe the surface."], second, "hybrid")[0])
        self.assertTrue(_evidence_status("长度是多少？", ["| length | 25 | cm |"], cross, "hybrid")[0])
        self.assertTrue(_evidence_status("4米条件下如何操作？", ["在 400 cm 处进行操作。"], cross, "hybrid")[0])

    def test_quantity_dimension_may_as_verb_and_specific_location(self):
        scores = {"bm25": [{"index": 0}], "hybrid": [{"index": 0}],
                  "vector": [{"index": 0, "score": .75}, {"index": 1, "score": .60}]}
        body = "机械臂的采样频率参见附录，机械臂重量为 12 千克。"
        for method in ("bm25", "hybrid"):
            self.assertFalse(_evidence_status("机械臂的采样频率是多少？", [body], scores, method)[0])
        self.assertTrue(_evidence_status("How may I clean the lens?", ["Clean the lens with a dry cloth."], scores, "bm25")[0])
        self.assertFalse(_evidence_status("五月的测试成功率是多少？", ["The test may reach 65% in August."], scores, "hybrid")[0])
        self.assertTrue(_evidence_status("机械臂测试地点在哪里？", ["机械臂测试地点在上海。"], scores, "bm25")[0])

    def test_units_tables_purpose_and_concrete_objects(self):
        scores = {"bm25": [{"index": 0}], "hybrid": [{"index": 0}],
                  "vector": [{"index": 0, "score": .75}, {"index": 1, "score": .60}]}
        for text in ("| 面积 | 120 | 平方米 |", "| 面积 | 平方米 | 120 |", "| area | m2 | 120 |"):
            self.assertTrue(_evidence_status("面积是多少？", [text], scores, "hybrid")[0], text)
        for text in ("记录年份为2025年。", "共有12名参与者。", "第3章介绍了测量。"):
            self.assertFalse(_evidence_status("面积是多少？", [text], scores, "hybrid")[0], text)
        for text in ("调查结果见第3章。", "调查结果见卷2。", "调查结果仅有编号123。"):
            self.assertFalse(_evidence_status("调查结果是多少？", [text], scores, "hybrid")[0], text)
        self.assertTrue(_evidence_status("新展柜为何要先换气？", ["布展前通风，以免柜内气味积聚。"], scores, "hybrid", title="展柜记录")[0])
        self.assertFalse(_evidence_status("哪种设备测量重量？", ["重量测量需要使用合适的设备。"], scores, "hybrid")[0])
        self.assertTrue(_evidence_status("哪种设备测量重量？", ["使用电子天平测量重量。"], scores, "hybrid")[0])
        self.assertFalse(_evidence_status("设备是什么型号？", ["设备规格尚在讨论，文档版本为 v2。"], scores, "hybrid")[0])
        self.assertTrue(_evidence_status("设备是什么型号？", ["设备型号为 AB-25。"], scores, "hybrid")[0])


if __name__ == "__main__":
    unittest.main()
