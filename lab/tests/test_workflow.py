"""验收检索、时间截点、生成及降级行为，不调用外部服务。"""

import os
import unittest
from unittest.mock import patch

from lab.chat import ChatBackend, ChatError
from lab.history import archive, as_of, timeline
from lab.library import Library
from lab.ollama import ModelError, Ollama


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.engine = Ollama()
        self.models = self.enterContext(patch.object(self.engine, "models", return_value=(None, [])))
        self.library = Library(self.engine)

    def test_import_source_remove(self) -> None:
        key = self.library.add("notes.md", [(3, "甲公司披露年度营业收入为五百万元。")])
        result = self.library.search("营业收入", [key])
        self.assertEqual(result["method"], "bm25")
        self.assertEqual(result["mode"], "extract")
        self.assertEqual(result["sources"]["0"]["page"], 3)
        self.assertEqual(result["total"], 1)
        with self.assertRaises(ValueError):
            self.library.add("notes.md", [(4, "同名文档")])
        self.library.remove(key)
        with self.assertRaises(ValueError):
            self.library.search("营业收入", [key])

    def test_no_match(self) -> None:
        result = self.library.search("金星大气含量", ["demo-0"])
        self.assertEqual(result["mode"], "insufficient")

    def test_bad_parameters(self) -> None:
        for query, keys in [("  ", ["demo-0"]), ("问", []), ("问", ["demo-1"] * 2)]:
            with self.assertRaises(ValueError):
                self.library.search(query, keys)

    def test_local_cache_and_degradation(self) -> None:
        self.models.return_value = ("bge-m3", [])
        def fake_embed(model, texts):
            return [[1., 0.] for _ in texts]
        with patch.object(self.engine, "embed", side_effect=fake_embed) as embed:
            for _ in range(2):
                results = self.library.search("过拟合", ["demo-2"])
                self.assertEqual(results["method"], "hybrid")
            self.assertEqual(embed.call_count, 3)
        with patch.object(self.engine, "embed", side_effect=ModelError("连接错误")):
            results = self.library.search("过拟合", ["demo-2"])
            self.assertEqual(results["method"], "bm25")
            self.assertIn("连接错误", results["warnings"][0])

    def test_batch_embeddings_preserve_document_offsets(self) -> None:
        self.models.return_value = ("bge-m3", [])
        a = self.library.add("a", [(1, "alpha"), (2, "beta")])
        b = self.library.add("b", [(1, "gamma")])
        with patch.object(self.engine, "embed", side_effect=lambda m, parts: [
            [1., 0.] if p == "gamma" else [0., 1.] for p in parts
        ]) as embed:
            for keys in ([a, b], [b, a]):
                result = self.library.search("gamma", keys, "vector")
                best = result["scores"]["vector"][0]["index"]
                self.assertEqual(result["sources"][str(best)]["id"], b)
            self.assertEqual(embed.call_count, 3)
            self.assertEqual(embed.call_args_list[0].args[1], ["alpha", "beta", "gamma"])

    def test_no_future_data_in_prompt(self) -> None:
        self.models.return_value = (None, ["test"])
        corpus = archive(self.engine)
        with patch.object(ChatBackend, "complete", return_value="已上调。[1]") as chat:
            result = as_of(corpus, "2025-04-30", "资本开支", "bm25", 8, "本机 · test")
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["mode"], "generated")
            prompt = chat.call_args.args[-1]
            self.assertIn("2025-04-30", prompt)
            self.assertNotIn("722.2", prompt)
            self.assertNotIn("2025-07-30", prompt)
            self.assertTrue(all(s["id"] <= result["cutoff"] for s in result["sources"].values()))
            with self.assertRaises(ValueError):
                as_of(corpus, "2024-12-31", "资本开支", "bm25", 3, "")

    def test_disclosures(self) -> None:
        rows = timeline()
        self.assertEqual([r["low"] for r in rows], [600, 640, 660, 700, 722.2])
        self.assertIn("55 亿美元", rows[1]["change"])
        self.assertIn("2.2 亿美元", rows[-1]["change"])

    def test_guidance_is_not_actual(self) -> None:
        corpus = archive(self.engine)
        query = "全年实际支出公布了吗？"
        before = as_of(corpus, "2025-10-29", query, "bm25", 3, "")
        after = as_of(corpus, "2026-01-28", query, "bm25", 3, "")
        self.assertEqual(before["mode"], "insufficient")
        self.assertNotIn("722.2", str(before))
        self.assertIn("722.2", after["answer"])
        last = as_of(corpus, "2026-01-28", "最新资本开支指引是多少？", "bm25", 3, "")
        self.assertIn("700–720", last["answer"])

    def test_cloud_must_be_selected(self) -> None:
        os.environ.update(OPENAI_MODEL="test", OPENAI_API_KEY="test-key")
        with patch.object(ChatBackend, "complete", return_value="仅作测试 [1]") as chat:
            self.library.search("BM25", ["demo-1"])
            chat.assert_not_called()
            generated = self.library.search("BM25", ["demo-1"], generator="OpenAI · test")
            self.assertEqual(generated["mode"], "generated")
            self.assertNotIn("test-key", str(generated))
            self.assertEqual(chat.call_count, 1)

    def test_bad_citations_and_model_errors(self) -> None:
        self.models.return_value = (None, ["test"])
        with patch.object(ChatBackend, "complete", side_effect=[
            "无依据", "超出范围 [9]", ChatError("配置错误"), "资料不足。",
        ]):
            for mode in ["extract", "extract", "extract", "insufficient"]:
                answer = self.library.search("BM25", ["demo-1"], generator="本机 · test")
                self.assertEqual(answer["mode"], mode)
                self.assertNotIn("[9]", answer["answer"])
