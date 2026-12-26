"""新闻检索和时间对照实验的离线验收，禁止访问真实模型。"""

import unittest
from pathlib import Path
from unittest.mock import patch

from lab.history import META
from lab.library import Library
from lab.news_eval import CASES, NEGATIVES, evaluate, main
from lab.ollama import ModelError, Ollama


class NewsEvaluationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Ollama()
        self.enterContext(patch.object(Ollama, "_call", side_effect=AssertionError))
        self.enterContext(patch.object(Ollama, "answer", side_effect=AssertionError))
        self.models = self.enterContext(
            patch.object(Ollama, "models", return_value=(None, []))
        )

    def test_labels_and_full_pool(self) -> None:
        self.assertEqual({target for _, target, _ in CASES}, set(META))
        self.assertEqual(len(CASES), 6)
        self.assertEqual(len(NEGATIVES), 2)
        search = Library.search
        with patch.object(Library, "search", autospec=True, side_effect=search) as calls:
            report = evaluate(self.client)
        for (question, target, fact), call in zip(CASES, calls.call_args_list):
            self.assertNotIn(target.day, question)
            self.assertEqual(call.args[1], question)
            self.assertEqual(set(call.args[2]), {item.day for item in META})
            self.assertEqual(call.kwargs["limit"], len(META))
            self.assertIn(question, report)
            self.assertIn(target.url, report)
            self.assertIn(fact, report)
        self.assertIn("| BM25 | 5/6（83.3%） | 6/6（100.0%） |", report)
        self.assertIn("| BGE-M3 | 未完整运行 | 未完整运行 |", report)
        self.assertIn("| 自适应混合 | 未完整运行 | 未完整运行 |", report)

    def test_vector_scores_do_not_reuse_bm25(self) -> None:
        self.models.return_value = ("bge-m3", [])
        # 全同向量的名次按输入顺序排列。已知只有一道题的标签在第一个位置。
        def identical(model: str, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

        with patch.object(self.client, "embed", side_effect=identical):
            report = evaluate(self.client)
        self.assertIn("| BGE-M3 | 1/6（16.7%） | 4/6（66.7%） |", report)
        self.assertNotIn("未完整运行", report)
        self.assertRegex(report, r"\| 自适应混合 \| \d/6（")

    def test_partial_vector_run_has_no_summary_metric(self) -> None:
        self.models.return_value = ("bge-m3", [])

        def flaky(model: str, texts: list[str]) -> list[list[float]]:
            if texts == [CASES[2][0]]:
                raise ModelError("模拟单题嵌入失败")
            return [[1.0] for _ in texts]

        with patch.object(self.client, "embed", side_effect=flaky):
            report = evaluate(self.client)
        self.assertIn("| BGE-M3 | 未完整运行 | 未完整运行 |", report)
        self.assertEqual(report.count(" | 未运行 | 未运行 |"), 1)

    def test_negative_cases_are_measured_not_forced(self) -> None:
        report = evaluate(self.client)
        self.assertIn("实际拒答 **1/2**", report)
        self.assertIn(f"| {NEGATIVES[0]} | BM25 | 2025-04-30 | 否 |", report)
        self.assertIn(f"| {NEGATIVES[1]} | BM25 | 无 | 是 |", report)

    def test_cutoff_baseline_date_filter_and_intent(self) -> None:
        report = evaluate(self.client)
        rows = [line for line in report.splitlines() if line.startswith("| 2026-01-")]
        self.assertEqual(len(rows), 6)
        self.assertIn("全库基线 | BM25 | 5 | 2026-01-28 | 1 |", rows[0])
        self.assertIn("仅限日期 | BM25 | 4 | 2025-10-29 | 0 | 摘录指引", rows[1])
        self.assertIn("历史回放 | BM25 | 1 | 2025-10-29 | 0 | 拒答", rows[2])
        self.assertNotIn("722.2", rows[2])
        self.assertIn("历史回放 | BM25 | 1 | 2026-01-28 | 0 |", rows[-1])
        self.assertIn("722.2", rows[-1])

    def test_cli_passes_output_path_and_probes_once(self) -> None:
        args = ["lab.news_eval", "--ollama-port", "11435", "--output", "实验.md"]
        with patch("sys.argv", args), patch.object(Path, "write_text", autospec=True) as write:
            main()
        self.models.assert_called_once()
        path, report = write.call_args.args
        self.assertEqual(path, Path("实验.md"))
        self.assertIn("Meta 全年资本开支", report)
        self.assertEqual(write.call_args.kwargs["encoding"], "utf-8")
