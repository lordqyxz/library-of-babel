import json
import unittest
from unittest.mock import patch

from lab import research_reasoning as rr

OLD = {"key": "old", "text": "Earlier evidence describes a limited observation.", "independent": False}
NEW = {"key": "new", "text": "Later evidence reports a different observation.", "independent": True}
REF_OLD = {"key": "old", "quote": OLD["text"]}
REF_NEW = {"key": "new", "quote": NEW["text"]}
DRAFT = {"status": "revised", "summary": "新资料提示原认识需要谨慎修正。", "evidence": [REF_NEW], "changes": [{"kind": "counter", "text": "新旧观察存在差异。", "evidence": [REF_OLD, REF_NEW]}], "caveat": "观察条件可能不同。"}
VERDICT = {"summary": True, "caveat": True, "changes": [True]}


class ResearchReasoningTests(unittest.TestCase):
    def run_model(self, responses, fn):
        with patch.object(rr.semantic_transport, "complete", side_effect=[json.dumps(x, ensure_ascii=False) for x in responses]) as mock:
            result = fn()
            return result, mock

    def test_plan_and_synthesis(self):
        terms, _ = self.run_model([["general evidence", "contrary findings"]], lambda: rr.plan(None, "问题", [], [OLD]))
        self.assertEqual(len(terms), 2)
        result, mock = self.run_model([DRAFT, VERDICT], lambda: rr.synthesize(None, "问题", ["旧认识"], [OLD], [NEW]))
        self.assertEqual(result["status"], "revised")
        self.assertEqual(mock.call_count, 2)

    def test_fabricated_and_misattributed_quotes_rejected(self):
        for ref in ({"key": "new", "quote": "invented quotation"}, {"key": "old", "quote": NEW["text"]}):
            draft = dict(DRAFT, evidence=[ref])
            result, _ = self.run_model([draft, VERDICT], lambda: rr.synthesize(None, "问题", [], [OLD], [NEW]))
            self.assertEqual(result["status"], "uncertain")
            self.assertNotEqual(result["evidence"], [ref])

    def test_rejected_verification_and_retry(self):
        result, _ = self.run_model([DRAFT, dict(VERDICT, changes=[False])], lambda: rr.synthesize(None, "问题", [], [OLD], [NEW]))
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["changes"], [])
        result, _ = self.run_model([DRAFT, VERDICT], lambda: rr.synthesize(None, "问题", [], [OLD], [NEW]))
        self.assertEqual(result["status"], "revised")

    def test_partial_verification_and_unverified_summary(self):
        extra = {"kind": "support", "text": "新资料提供观察。", "evidence": [REF_NEW]}
        draft = dict(DRAFT, changes=[DRAFT["changes"][0], extra])
        verdict = {"summary": False, "caveat": False, "changes": [False, True]}
        result, _ = self.run_model([draft, verdict], lambda: rr.synthesize(None, "问题", [], [OLD], [NEW]))
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["changes"], [extra])
        self.assertEqual(result["evidence"], [REF_NEW])
        self.assertNotEqual(result["summary"], DRAFT["summary"])

    def test_invalid_optional_change_and_missing_metadata(self):
        bad = {"kind": "counter", "text": "错误引用。", "evidence": [{"key": "new", "quote": "fabricated words"}]}
        draft = dict(DRAFT, changes=[bad, DRAFT["changes"][0]])
        new = {"key": NEW["key"], "text": NEW["text"]}
        result, _ = self.run_model([draft, VERDICT], lambda: rr.synthesize(None, "问题", [], [OLD], [new]))
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(len(result["changes"]), 1)

    def test_no_independent_new_evidence_downgrades(self):
        result, _ = self.run_model([DRAFT, VERDICT], lambda: rr.synthesize(None, "问题", [], [OLD], [dict(NEW, independent=False)]))
        self.assertEqual(result["status"], "uncertain")

    def test_empty_and_bad_query(self):
        self.assertEqual(rr.synthesize(None, "问题", [], [OLD], [])['status'], 'uncertain')
        for query in ("site:example.org evidence", "https://example.org", "person@example.org"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                self.run_model([[query, "general evidence"]], lambda: rr.plan(None, "问题", [], [OLD]))

    def test_format_drift_and_secrets_not_exposed(self):
        with patch.object(rr.semantic_transport, "complete", side_effect=RuntimeError("secret-response")):
            with self.assertRaises(ValueError) as error:
                rr.plan(None, "问题", [], [OLD])
            self.assertNotIn("secret-response", str(error.exception))
        with patch.object(rr.semantic_transport, "complete", return_value='{"status": 1, "status": 2}'):
            with self.assertRaises(ValueError):
                rr.synthesize(None, "问题", [], [OLD], [NEW])


if __name__ == "__main__":
    unittest.main()
