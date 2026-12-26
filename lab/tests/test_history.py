"""Historic cutoff must propagate insufficient evidence state."""
import unittest
from unittest.mock import Mock
from lab.history import as_of


class HistoricEvidenceTests(unittest.TestCase):
    def test_missing_actual_updates_all_evidence_fields(self):
        lib = Mock()
        lib.documents = {"2025-10-29": object()}
        lib.search.return_value = {"mode": "extract", "answer": "指引", "evidenceStatus": "sufficient",
                                   "evidenceReason": "有关联", "sources": {}}
        result = as_of(lib, "2025-10-29", "2025年全年实际支出是多少？", "bm25", 3, "")
        self.assertEqual(result["mode"], "insufficient")
        self.assertEqual(result["evidenceStatus"], "insufficient")
        self.assertIn("尚无全年实际支出", result["evidenceReason"])
        self.assertEqual(result["evidenceReason"], result["answer"])
