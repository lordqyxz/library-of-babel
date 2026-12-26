"""Structural and offline checks for the frozen synthetic benchmark."""
import unittest
from unittest.mock import patch

from tools.evaluate_transfer import CASES, DOCUMENTS, FIXTURE_SHA256, run


class TransferTests(unittest.TestCase):
    def test_fixture_and_gold_pages_are_fixed_and_well_formed(self):
        self.assertEqual((len(DOCUMENTS), len(CASES), len(FIXTURE_SHA256)), (14, 16, 64))
        self.assertEqual(sum(doc is None for _, doc, _ in CASES), 2)
        self.assertTrue(any("|" in page for _, pages in DOCUMENTS for page in pages))
        for _, doc, page in CASES:
            if doc is not None:
                self.assertTrue(0 <= doc < len(DOCUMENTS))
                self.assertTrue(1 <= page <= len(DOCUMENTS[doc][1]))

    def test_default_runs_offline_and_reports_false_positives(self):
        with patch("socket.create_connection", side_effect=AssertionError("network is forbidden")):
            result = run()
        self.assertEqual(set(result), {"bm25"})
        measured = result["bm25"]
        self.assertEqual((measured["answerable"], measured["unanswerable"]), (14, 2))
        self.assertEqual(len(measured["cases"]), 16)
        self.assertEqual(measured["falsePositives"], sum(not c["abstained"] for c in measured["cases"] if c["expected"] is None))
        self.assertTrue(all(c["actualMethod"] == "bm25" for c in measured["cases"]))

    def test_vector_fallback_is_not_reported_as_vector_score(self):
        with patch("socket.create_connection", side_effect=AssertionError("network is forbidden")):
            result = run(methods=("vector",))["vector"]
        self.assertFalse(result["methodAvailable"])
        self.assertIsNone(result["top1"])
        self.assertIsNone(result["falsePositives"])


if __name__ == "__main__":
    unittest.main()
