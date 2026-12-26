"""分块连续性和检索分数的可复算示例。"""

import math
import unittest

from lab.ranking import rank, split_page


class PageTests(unittest.TestCase):
    def test_short_or_empty_page(self) -> None:
        self.assertEqual(split_page(" \n\t"), [])
        self.assertEqual(split_page("知识图谱"), ["知识图谱"])
        self.assertEqual(split_page("甲乙丙", 1, 0), ["甲", "乙", "丙"])

    def test_invalid_parameters(self) -> None:
        for size, overlap in [(0, 0), (10, -1), (10, 10), (10, 11)]:
            with self.subTest(size=size, overlap=overlap):
                with self.assertRaises(ValueError):
                    split_page("材料", size, overlap)

    def test_sentence_and_paragraph_boundaries(self) -> None:
        for separator in ("。", "！", "？", "\n", ". "):
            with self.subTest(separator=separator):
                text = "第一句完整结束" + separator + "以下内容应该进入第二块"
                chunks = split_page(text, size=12, overlap=2)
                self.assertEqual(chunks[0], text[:8])
                self.assertEqual(chunks[0][-2:], chunks[1][:2])

    def test_no_gaps_or_tiny_tail(self) -> None:
        text = "甲乙丙丁戊己庚辛壬癸" * 42 + "末"
        chunks = split_page(text)
        self.assertEqual(len(chunks), 2)
        self.assertGreaterEqual(len(chunks[-1]), 60 + (420 - 60) // 3)
        self.assertEqual(chunks[0] + chunks[1][60:], text)

    def test_reconstruct_long_passages(self) -> None:
        text = "".join(f"第{i}段。知识检索、模型评估与应用！\n" for i in range(90))
        for size, overlap in [(420, 60), (27, 0), (16, 15), (58, 21)]:
            with self.subTest(size=size, overlap=overlap):
                chunks = split_page(text, size, overlap)
                self.assertTrue(all(0 < len(chunk) <= size for chunk in chunks))
                rebuilt = chunks[0] + "".join(chunk[overlap:] for chunk in chunks[1:])
                self.assertEqual(rebuilt, text)


class RankingTests(unittest.TestCase):
    def test_bigrams_and_english_words(self) -> None:
        texts = ["向量检索", "向和量", "BM25 ok", "bm251"]
        self.assertEqual(rank("向量", texts)["bm25"][0]["index"], 0)
        result = rank("BM25 bm25", texts)
        self.assertEqual([hit["index"] for hit in result["bm25"]], [2])
        self.assertEqual(result, rank("bm25", texts))
        self.assertEqual(result["vector"], [])
        self.assertEqual(result["hybrid"], [])

    def test_nonmatches_and_empty_inputs(self) -> None:
        empty = {"bm25": [], "vector": [], "hybrid": []}
        self.assertEqual(rank("图谱", ["检索", "猫", "狗"]), empty)
        self.assertEqual(rank("图谱", ["", "。"]), empty)
        self.assertEqual(rank("图谱", []), empty)
        self.assertEqual(rank("\t", ["词"], vectors=[[1]], query_vector=[1]), empty)
        self.assertEqual(rank("词", ["词"], limit=0), empty)
        with self.assertRaises(ValueError):
            rank("词", ["词"], limit=-1)

    def test_bm25_ties_and_idf(self) -> None:
        hits = rank("向量", ["向量", "向量", "数据"])["bm25"]
        self.assertEqual([hit["index"] for hit in hits], [0, 1])
        self.assertAlmostEqual(hits[0]["score"], math.log(1 + 1.5 / 2.5))

    def test_normalized_cosine_keeps_negatives(self) -> None:
        result = rank(
            "测试",
            ["甲", "乙", "丙", "丁"],
            vectors=[[-1, 0], [0, 1], [3, 4], [6, 8]],
            query_vector=[10, 0],
        )
        hits = result["vector"]
        self.assertEqual([hit["index"] for hit in hits], [2, 3, 1, 0])
        self.assertEqual([hit["score"] for hit in hits], [0.6, 0.6, 0.0, -1.0])
        self.assertAlmostEqual(result["hybrid"][0]["score"], 1 / 61)

    def test_rrf_precedes_display_limit(self) -> None:
        result = rank(
            "图谱",
            ["图谱", "苹果", "西瓜"],
            vectors=[[-1, 0], [1, 0], [0, 1]],
            query_vector=[1, 0],
            limit=1,
        )
        self.assertTrue(all(len(hits) == 1 for hits in result.values()))
        self.assertEqual(result["vector"][0]["index"], 1)
        self.assertEqual(result["hybrid"][0]["index"], 0)
        self.assertAlmostEqual(result["hybrid"][0]["score"], 1 / 61 + 1 / 63)

    def test_invalid_embeddings(self) -> None:
        cases = [
            (None, [1]),
            ([[1]], None),
            ([], [1]),
            ([[1, 2]], [1]),
            ([[1]], [0]),
            ([[0]], [1]),
            ([[math.nan]], [1]),
            ([[]], []),
        ]
        for vectors, query in cases:
            with self.subTest(vectors=vectors, query=query):
                with self.assertRaises(ValueError):
                    rank("文本", ["文本"], vectors=vectors, query_vector=query)
