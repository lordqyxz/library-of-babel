import copy
import unittest

from lab.study_comparison import (
    COMPOSE,
    REVIEW,
    baseline,
    comparison_overlap,
    present,
    present_history,
    requested_previous,
)


def record():
    return {
        "version": 2,
        "sections": {
            "answer": [
                {
                    "text": "已有实验显示此方法在限定条件下可行。",
                    "refs": ["S1"],
                    "citations": [{"id": "S1", "page": 2, "excerpt": "original research passage"}],
                }
            ]
        },
        "sources": [
            {
                "id": "S1",
                "title": "A paper",
                "integrity": {"status": "unknown"},
                "quotes": [{"page": 2, "excerpt": "original research passage"}],
            }
        ],
    }


class ComparisonTests(unittest.TestCase):
    def test_resume_after_inconclusive_version_only_with_explicit_version(self):
        answer = {**record(), "version": 1}
        empty = dict(version=2, sections=dict(answer=[], change=[]), sources=[])
        more = {**empty, "version": 3}
        items = present_history([answer, empty, more])
        self.assertEqual([x.get("availableBaseline") for x in items], [None, 1, 1])
        self.assertIs(requested_previous(items, {}), items[-1])
        self.assertIs(requested_previous(items, {"compareVersion": 1}), items[0])
        for invalid in (True, -1, 0, "1", 2, 3, 4, None):
            with self.assertRaises(ValueError):
                requested_previous(items, {"compareVersion": invalid})
        self.assertNotIn("availableBaseline", empty)
        items[0]["sources"][0]["integrity"]["status"] = "retracted"
        with self.assertRaises(ValueError):
            requested_previous(items, {"compareVersion": 1})

    def test_never_skip_an_intervening_checked_change_or_unverified_answer(self):
        for sections in (
            dict(answer=[{"text": "cannot be checked"}]),
            dict(answer=[], change=[dict(text="superseded", refs=["S1"])]),
        ):
            history = present_history(
                [
                    {**record(), "version": 1},
                    dict(version=2, sections=sections, sources=[]),
                    dict(version=3, sections=dict(answer=[], change=[]), sources=[]),
                ]
            )
            self.assertNotIn("availableBaseline", history[-1])
            with self.assertRaises(ValueError):
                requested_previous(history, {"compareVersion": 1})

    def test_match_repeated_work_only_for_the_change_claim(self):
        old, new = record(), record()
        old["sources"][0]["url"] = "https://arxiv.org/abs/2406.00001v1"
        source = new["sources"][0]
        # Reusing S1 for a different paper must not affect the match.
        source["url"] = "https://arxiv.org/abs/2406.00002v1"
        new["sources"].append({**source, "id": "S9", "url": "https://doi.org/10.48550/arXiv.2406.00001"})
        row = {"refs": ["S9"]}
        new["sections"]["change"] = [row]
        snapshot = copy.deepcopy([old, new])
        self.assertEqual(present(new, old)["comparisonOverlap"], "all")
        self.assertEqual([old, new], snapshot)
        row["refs"] = ["S9", "S1", "S9"]
        self.assertEqual(comparison_overlap(old, new), "some")
        row["refs"] = ["S1"]
        self.assertIsNone(comparison_overlap(old, new))
        old["sources"][0]["url"] = "https://doi.org/10.1000/Test"
        source["url"] = "doi:10.1000/test"
        self.assertEqual(comparison_overlap(old, new), "all")
        old["sources"][0]["quotes"] = []
        self.assertIsNone(comparison_overlap(old, new))

    def test_overlap_never_infers_independence_from_unknown_or_invalid_records(self):
        old, new = record(), record()
        self.assertIsNone(comparison_overlap(old, new))
        old["sources"][0]["url"] = new["sources"][0]["url"] = "arxiv:2406.00005v4"
        for refs in (None, [], ["S1", "missing"], ["S1", {}], "S1"):
            new["sections"]["change"] = [{"refs": refs}]
            self.assertIsNone(comparison_overlap(old, new))
        new["sections"]["change"] = [{"refs": ["S1"]}]
        new["sources"].append(new["sources"][0])
        self.assertIsNone(comparison_overlap(old, new))
        for invalid in (None, {}, [], {"sources": [None]}):
            self.assertIsNone(comparison_overlap(invalid, new))
            self.assertIsNone(comparison_overlap(old, invalid))

    def test_valid_returns_only_version_and_claim(self):
        self.assertEqual(baseline(record()), {"version": 2, "text": "已有实验显示此方法在限定条件下可行。"})
        self.assertIsNone(baseline(None))
        self.assertIn("previousAnswer", COMPOSE)
        self.assertIn("previousAnswer", REVIEW)

    def test_legacy_context_and_explicit_empty_are_not_headline_claims(self):
        data = record()
        row = data["sections"].pop("answer")
        data["sections"]["concepts"] = row
        self.assertIsNone(baseline(data))
        data["sections"]["concepts"] = []
        data["sections"]["frontier"] = row
        self.assertIsNone(baseline(data))
        data["sections"]["answer"] = []
        self.assertIsNone(baseline(data))

    def test_invalid_evidence_and_flagged_or_corrupt_sources(self):
        for change in (
            "missing refs",
            "missing citation",
            "wrong page",
            "wrong excerpt",
            "wrong id",
            "flag",
            "unknown source",
            "bad version",
            "bad source",
            "duplicate source",
        ):
            data = record()
            row, source = data["sections"]["answer"][0], data["sources"][0]
            if change == "missing refs":
                row["refs"] = []
            if change == "missing citation":
                row["citations"] = []
            if change == "wrong page":
                row["citations"][0]["page"] = 1
            if change == "wrong excerpt":
                row["citations"][0]["excerpt"] = "invented passage"
            if change == "wrong id":
                row["citations"][0]["id"] = "S2"
            if change == "flag":
                source["integrity"]["status"] = "retracted"
            if change == "unknown source":
                data["sources"] = []
            if change == "bad version":
                data["version"] = True
            if change == "bad source":
                data["sources"] = [None]
            if change == "duplicate source":
                data["sources"].append(copy.deepcopy(source))
            with self.subTest(change=change):
                self.assertIsNone(baseline(data))

    def test_no_identifiers_or_obvious_private_data_in_claim(self):
        for text in (
            "See S1",
            "研究S1表明",
            "见[K98]",
            "A paper",
            "original research passage",
            "contact a@b.com",
            "https://example.org",
            "12345678901",
        ):
            data = record()
            data["sections"]["answer"][0]["text"] = text
            with self.subTest(text=text):
                self.assertIsNone(baseline(data))


class ChangeEvidenceTests(unittest.TestCase):
    """Exercise actual Reader/grounding using simulated tool receipts, not an alternative verification path."""

    def research(self, previous, approved):
        from unittest.mock import patch

        from lab import domain_study as ds

        reader = ds.Reader({})
        source = dict(
            id="S1",
            title="Recent test",
            published="2026-01-01",
            url="",
            level="全文片段",
            quotes=[dict(page=6, excerpt="Only in the lab. Full sample ran twice.")],
            sameWork=[],
            integrity={"status": "matched"},
        )
        current = [dict(id="S1", quote="Full sample ran twice.")]
        rows = [
            dict(section="answer", text="本次做了两次实验。", evidence=current),
            dict(section="change", text="应限于实验室环境。", evidence=current),
            dict(
                section="change",
                text="旧版原文仍然能证明新主张。",
                evidence=[dict(id="S1", quote="original research passage")],
            ),
        ]
        with (
            patch.object(ds.open_loop, "run", return_value="[S1]") as explore,
            patch.object(reader, "shortlist", return_value=[source]),
            patch.object(ds, "_structured", side_effect=[rows, approved]) as structured,
            patch.object(ds.kernel, "record_request"),
        ):
            phases = []
            reader.progress = phases.append
            result = reader.study("请复查旧问题。", object(), "native", previous=previous)
        self.assertEqual(phases, ["search", "synthesis", "review"])
        self.assertNotIn("已有实验显示", str(explore.call_args))
        prompt, review = [call.args[2] for call in structured.call_args_list]
        self.assertNotIn("original research passage", str(prompt))
        self.assertNotIn("previousAnswer", review[0])
        self.assertNotIn("original research passage", str(review))
        self.assertEqual(result["sources"][0]["quotes"][0]["page"], 6)
        self.assertIn("Only in the lab", result["sections"]["answer"][0]["citations"][0]["context"])
        return result, prompt, review

    def test_prior_is_only_a_comparison_target_and_never_in_tools(self):
        saved, prompt, review = self.research(record(), [0, 1, 2])
        self.assertEqual(len(review), 2)
        self.assertEqual(prompt["previousAnswer"], baseline(record()))
        self.assertEqual(review[1]["previousAnswer"], baseline(record()))
        self.assertEqual(saved["comparison"], "checked")
        self.assertEqual(len(saved["sections"]["change"]), 1)
        self.assertEqual(saved["sections"]["change"][0]["citations"][0]["page"], 6)

    def test_no_old_answer_or_review_veto_does_not_assert_no_change(self):
        old = record()
        old["sections"]["answer"] = []
        saved, prompt, review = self.research(old, [0, 1, 2])
        self.assertNotIn("previousAnswer", prompt)
        self.assertEqual(len(review), 1)
        self.assertEqual(saved["comparison"], "noBaseline")
        self.assertEqual(saved["sections"]["change"], [])
        saved, prompt, review = self.research(record(), [0])
        self.assertEqual(saved["comparison"], "uncertain")
        self.assertEqual(saved["sections"]["change"], [])

    def test_bounded_contiguous_quotes_no_truncation_or_slicing_away_conditions(self):
        from lab.domain_study import _ground

        text = "prefix " + "w" * 500 + " ending"
        sources = {
            "S1": dict(title="Paper", published="", level="全文片段", quotes=[dict(page=7, excerpt=text)])
        }

        def ground(quote):
            return _ground(
                [dict(section="answer", text="有条件的判断", evidence=[dict(id="S1", quote=quote)])],
                sources,
            )

        for length in (8, 340, 352, 480):
            self.assertEqual(ground("w" * length)[0]["evidence"][0]["quote"], "w" * length)
        for invalid in ["w" * 7, "w" * 481, "w" * 351 + "x", "prefix ending"]:
            self.assertFalse(ground(invalid))


if __name__ == "__main__":
    unittest.main()
