"""Synthetic, offline review-clue examples; no user data or external services."""
import unittest

from lab.review import assess, extract_claim


def item(*pages):
    return {"id": "synthetic", "revision": 1,
            "pages": [{"page": n, "text": text} for n, text in enumerate(pages, 1)]}


class ReviewTests(unittest.TestCase):
    def test_extract_chooses_complete_observation_and_page(self):
        document = item("项目背景。我们计划继续观察。", "温室番茄在遮阴条件下测得叶片温度为 24℃。\n其他说明。")
        claim = extract_claim(document)
        self.assertEqual(claim["page"], 2)
        self.assertEqual(claim["statement"], "温室番茄在遮阴条件下测得叶片温度为 24℃。")
        self.assertIn(claim["excerpt"], document["pages"][1]["text"])
        self.assertTrue(claim["reason"])

    def test_extract_abstains_on_hype_plans_and_empty(self):
        for document in (item("这个方案将带来革命性的未来。"), item("计划测试温室番茄，预计温度降低 4℃。"), item("只有标题"), {"pages": []}):
            self.assertIsNone(extract_claim(document))

    def test_chinese_fitting_and_simulation_are_not_plans(self):
        for text in ("温室番茄在模拟条件下测得叶片温度为24℃。",
                     "温室番茄在虚拟条件下测得叶片温度为24℃。",
                     "拟合结果显示温室番茄的叶片温度为24℃。"):
            with self.subTest(text=text):
                self.assertEqual(extract_claim(item(text))["excerpt"], text)
        self.assertIsNone(extract_claim(item("温室番茄拟进行测试，预计叶片温度为24℃。")))

    def test_chinese_values_touching_words_still_show_changes(self):
        old = "温室番茄在遮阴条件下测得叶片温度为24℃。"
        new = "温室番茄在遮阴条件下测得叶片温度为26℃。"
        result = assess(old, [], item(new))
        self.assertEqual(result["signal"], "insufficient")
        self.assertGreaterEqual(result["priority"], 60)
        self.assertIn("24℃", result["match"])
        self.assertIn("26℃", result["match"])

    def test_english_extract_respects_sentence_and_decimal(self):
        text = "Background information. During testing, copper samples showed 2.5 mm expansion. Further details follow."
        claim = extract_claim(item(text))
        self.assertEqual(claim["excerpt"], "During testing, copper samples showed 2.5 mm expansion.")

    def test_english_qualitative_findings_prefer_results_to_background(self):
        for conclusion in (
            "Across the benchmark, the coating remains stable under repeated heating.",
            "In the trials, the revised coating outperforms the older treatment.",
            "The treated samples do not retain their strength under repeated heating.",
            "Experimental results reveal a persistent decline in sample strength.",
        ):
            with self.subTest(conclusion=conclusion):
                document = item("We propose a coating method. " + conclusion + " Future work may assess other samples.")
                self.assertEqual(extract_claim(document)["excerpt"], conclusion)

    def test_title_and_previous_sentence_anchor_a_later_finding(self):
        old = "The AX-7 alloy coating retains strength under repeated heating."
        evidence = [{"title": "AX-7 alloy coating durability", "excerpt": old, "page": 1}]
        document = item("The AX-7 alloy coating was tested under repeated heating. It remains stable during cooling.")
        document["title"] = "Revisiting AX-7 alloy coating durability"
        result = assess(old, evidence, document)
        self.assertEqual(result["excerpt"], "It remains stable during cooling.")
        self.assertGreaterEqual(result["priority"], 60)
        self.assertIn("remains", result["match"])
        self.assertIn("共同线索", result["match"])
        self.assertIn(result["excerpt"], document["pages"][0]["text"])

    def test_previous_sentence_does_not_attach_unrelated_result(self):
        old = "The AX-7 alloy coating retains strength under repeated heating."
        evidence = [{"title": "AX-7 alloy coating durability", "excerpt": old}]
        document = item("The AX-7 alloy coating was introduced. Ceramic transport failures increased.")
        document["title"] = "AX-7 alloy coating durability"
        result = assess(old, evidence, document)
        self.assertTrue(result is None or result["excerpt"] != "Ceramic transport failures increased.")

    def test_matching_versions_does_not_make_different_metrics_comparable(self):
        old = "The AX-7-v1 coating benchmark measured accuracy at 80%."
        evidence = [{"title": "AX-7-v1 coating benchmark", "excerpt": old}]
        other = item("The AX-7-v2 coating benchmark measured latency at 90 ms.")
        other["title"] = "AX-7-v2 coating benchmark"
        self.assertIsNone(assess(old, evidence, other))
        other["pages"][0]["text"] = "The AX-7-v2 coating benchmark measured accuracy at 82%."
        found = assess(old, evidence, other)
        self.assertIsNotNone(found)
        self.assertIn("口径", found["match"])
        self.assertNotIn("提升", found["match"])

    def test_distinct_named_methods_are_not_conflated(self):
        old = "The method Alder measured coating accuracy at 80%."
        new = "The method Birch measured coating accuracy at 82%."
        self.assertIsNone(assess(old, [], item(new)))

    def test_opposite_environment_is_limit_not_numerical_improvement(self):
        old = "温室番茄在模拟条件下测得叶片温度为 24℃。"
        new = "温室番茄在实地条件下测得叶片温度为 26℃。"
        result = assess(old, [{"excerpt": old}], item("无关背景。", new))
        self.assertEqual((result["signal"], result["page"]), ("limit", 2))
        self.assertGreaterEqual(result["priority"], 60)
        self.assertIn("模拟", result["match"])
        self.assertIn("实地", result["match"])
        self.assertEqual(result["excerpt"], new)

    def test_uncertainty_and_separate_numbers_are_not_causal_claims(self):
        old = "温室番茄在遮阴条件下测得叶片温度为 24℃。"
        result = assess(old, [], item("温室番茄在遮阴条件下测得叶片温度为 26℃。"))
        self.assertEqual(result["signal"], "insufficient")
        self.assertNotIn("提升", result["match"])
        uncertain = assess(old, [], item("温室番茄的叶片温度尚未报告。"))
        self.assertEqual(uncertain["signal"], "insufficient")
        self.assertLess(uncertain["priority"], 60)

    def test_english_limit_and_identical_statement(self):
        old = "Copper expansion in heated samples showed 2.5 mm displacement."
        new = "Copper expansion in heated samples showed measurement error at high temperature."
        result = assess(old, [], item("Unrelated introduction. " + new))
        self.assertEqual(result["signal"], "insufficient")
        self.assertIn("error", result["match"])
        self.assertEqual(result["excerpt"], new)
        self.assertEqual(assess(old, [], item(old))["signal"], "support")

    def test_different_object_and_generic_overlap_abstain(self):
        old = "遮阴温室中的番茄叶片温度测得 24℃。"
        self.assertIsNone(assess(old, [], item("遮阴温室中的黄瓜根系长度测得 32 毫米。")))
        self.assertIsNone(assess("Copper expansion showed an effect in a test.", [],
                                 item("The paper studied ceramic fracture in a test.")))
        self.assertIsNone(assess("The AX-3 copper expansion was measured at 5 mm.", [],
                                 item("The AX-3 ceramic fracture was measured at 9 mm.")))

    def test_negated_results_do_not_conflict_just_by_both_being_negative(self):
        old = "铜片在高温条件下未能达到预期的膨胀长度。"
        new = "铜片在高温条件下未能达到目标膨胀长度。"
        result = assess(old, [], item(new))
        self.assertIsNotNone(result)
        self.assertNotEqual(result["signal"], "conflict")

    def test_conflicting_observations_still_require_condition_check(self):
        old = "铜片在高温条件下测试表明膨胀长度增加。"
        new = "铜片在高温条件下测试表明膨胀长度没有增加。"
        result = assess(old, [], item(new))
        self.assertEqual(result["signal"], "conflict")
        self.assertIn("条件", result["match"])

    def test_no_fragments_or_unquoted_page(self):
        old = "温室番茄在遮阴条件下测得叶片温度为 24℃。"
        text = "前言。" * 200 + "温室番茄的叶片温度测量存在误差。" + "附录。"
        result = assess(old, [], item("无关内容。", text))
        self.assertEqual(result["page"], 2)
        self.assertIn(result["excerpt"], text)
        self.assertEqual(result["signal"], "insufficient")

    def test_context_links_version_and_selects_later_finding(self):
        old = "An orchard monitoring procedure detects irrigation changes."
        evidence = [{"title": "BlueHarbor: orchard monitoring", "excerpt": old,
                     "context": "BlueHarbor provides an orchard monitoring procedure."}]
        newer = item("BlueHarbor-2 builds on the earlier procedure. "
                     "The assessment revealed unstable readings during winter. "
                     "Future work might explore additional conditions.")
        newer["title"] = "BlueHarbor-2: a follow-up assessment"
        result = assess(old, evidence, newer)
        self.assertEqual(result["excerpt"], "The assessment revealed unstable readings during winter.")
        self.assertIn("BlueHarbor", result["match"])
        self.assertIn(result["excerpt"], newer["pages"][0]["text"])

    def test_intro_and_enumerated_list_do_not_outrank_result(self):
        text = ("Existing approaches fail to cover several questions. "
                "The collection highlights 1) the first issue; 2) the second issue; 3) the third issue. "
                "Measurements revealed stable leaf colour after seasonal storage.")
        self.assertEqual(extract_claim(item(text))["excerpt"],
                         "Measurements revealed stable leaf colour after seasonal storage.")

    def test_proposal_sentence_with_actual_comparison_can_be_selected(self):
        old = "AmberSail monitors moisture in stored grain."
        evidence = [{"title": "AmberSail: moisture monitoring", "excerpt": old}]
        later = item("We propose AmberSail-2, which boosts detection accuracy from 61% to 75% in storage trials. "
                     "We measured a separate effect using another instrument during field tests.")
        later["title"] = "AmberSail-2 assessment"
        result = assess(old, evidence, later)
        self.assertIn("75%", result["excerpt"])

    def test_unpunctuated_long_page_is_skipped_without_truncated_quote(self):
        document = item("无" * 150001, "Across repeated tests, treated fabric retained its original colour.")
        result = extract_claim(document)
        self.assertEqual(result["page"], 2)
        self.assertEqual(result["excerpt"], document["pages"][1]["text"])
        self.assertIsNone(extract_claim(item("未完成" * 50000)))

    def test_generic_title_phrases_and_common_code_are_not_standalone_anchors(self):
        old = "The previous study proposed a procedure for chemical preservation."
        evidence = [{"title": "Open Source Large Scale Framework for Archive Analysis", "excerpt": old,
                     "context": "The sim2real framework tested chemical preservation."}]
        later = item("The sim2real framework demonstrated results for marine navigation.")
        later["title"] = "A Large Scale Open Source Framework for Field Navigation"
        self.assertIsNone(assess(old, evidence, later))

    def test_series_version_with_distinct_suffix_and_honest_label(self):
        old = "HarborGrid2 provides 30 sample grids for coastal mapping."
        evidence = [{"title": "HarborGrid2: Coastal Mapping", "excerpt": old}]
        newer = item("HarborGrid3 provides 50 sample grids for coastal mapping.")
        newer["title"] = "HarborGrid3: Coastal Mapping"
        result = assess(old, evidence, newer)
        self.assertIsNotNone(result)
        self.assertIn("相关系列", result["match"])
        self.assertIn(result["excerpt"], newer["pages"][0]["text"])

    def test_old_proposal_and_new_experiment_are_not_opposite_conditions(self):
        old = "BayCedar provides a proposed procedure for archival conservation."
        later = item("Experiments conducted with BayCedar demonstrate improved archival conservation.")
        later["title"] = "BayCedar evaluation"
        result = assess(old, [{"title": "BayCedar: archival conservation", "excerpt": old}], later)
        self.assertIsNotNone(result)
        self.assertNotIn("旧文提及", result["match"])

    def test_short_title_name_requires_real_shared_context(self):
        old = "Mira provides archival restoration samples for document conservation."
        later = item("Mira combines archival restoration records for document conservation.")
        later["title"] = "A Follow-up Study"
        result = assess(old, [{"title": "Mira: archival restoration", "excerpt": old}], later)
        self.assertIsNotNone(result)
        self.assertIn("Mira", result["match"])

    def test_real_world_reference_is_not_itself_a_real_world_evaluation(self):
        old = "BayCedar in simulation measures archival restoration accuracy."
        later = item("BayCedar includes simulated archival restoration using real-world records.")
        later["title"] = "BayCedar assessment"
        result = assess(old, [{"title": "BayCedar: archival restoration", "excerpt": old}], later)
        self.assertIsNotNone(result)
        self.assertNotIn("旧文提及", result["match"])

    def test_abbreviations_and_decimal_numbers_preserve_the_sentence(self):
        text = "Across several settings (e.g. sheltered sites), measurements showed a 2.5% reduction."
        result = extract_claim(item(text))
        self.assertEqual(result["excerpt"], text)


if __name__ == "__main__":
    unittest.main()
