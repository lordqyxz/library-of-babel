import unittest
from unittest.mock import patch

from lab import domain_study, native_evidence


def row(quotes):
    return dict(id="S1", title="A", published="2000", level="全文片段", quotes=quotes, sameWork=[])


def q(page, text):
    return dict(page=page, excerpt=text, level="全文片段")


def claim(quote):
    return [dict(section="gaps", text="有限条件", evidence=[dict(id="S1", quote=quote)])]


class NativeEvidenceTests(unittest.TestCase):
    def test_restricted_packet_and_untrusted_references(self):
        proof = dict(
            id="S7",
            quote="Observed in the lab.",
            level="网页正文",
            title="A",
            page=None,
            anchor="S1.p2",
            context="Observed in the lab. Other results unknown.",
        )
        packet = native_evidence.packet(
            [
                dict(
                    section="frontier",
                    text="模型原解读",
                    evidence=[proof, proof, {**proof, "id": "K1", "quote": "Private original."}],
                ),
                dict(section="next", evidence=[{**proof, "quote": "Not an observation."}]),
            ]
        )
        self.assertEqual(packet, {"Q1": proof})
        row = dict(
            section="answer",
            text="在实验室观察到。",
            refs=["Q1"],
            evidence=[dict(id="S8", quote="invented")],
        )
        for refs in (None, "Q1", [], ["Q1", "Q2"], ["Q1", "Q1"], [True], [object()], [{}]):
            self.assertEqual(native_evidence.expand([{**row, "refs": refs}], packet), [])
        self.assertFalse(native_evidence.expand([{**row, "text": "详见 Q1"}], packet))
        self.assertEqual(
            native_evidence.expand([row, row], packet),
            [
                dict(
                    section="answer",
                    text=row["text"],
                    evidence=[dict(id="S7", page=None, anchor="S1.p2", quote="Observed in the lab.")],
                )
            ],
        )

    def restricted_run(self, *, engine="native", calls=10, review=None, failure=None, repeated=False):
        reader = domain_study.Reader({})
        reader.calls = calls
        text = "We tested only a laboratory prototype."
        source = {**row([q(4, text)]), "url": "", "provider": "", "integrity": {"status": "ok"}}
        observed = []

        def structured(backend, system, data, key):
            observed.append((key, data))
            if len(observed) == 1:
                return [
                    dict(section="answer", text="能直接用于生产。", evidence=[dict(id="S1", quote=text)]),
                    dict(
                        section="frontier", text="只在实验室测试过。", evidence=[dict(id="S1", quote=text)]
                    ),
                ]
            if len(observed) == 2:
                return [1]
            if failure:
                raise failure
            if len(observed) == 3:
                return [
                    dict(
                        section="answer",
                        text="能直接用于生产。" if repeated else "现有实验还不能证明生产表现。",
                        refs=["Q1"],
                    ),
                    dict(section="next", text="能否在现场复测？", refs=["Q1"]),
                ]
            return [0, 1] if review is None else review

        with (
            patch.object(domain_study.open_loop, "run", return_value="[S1]"),
            patch.object(reader, "shortlist", return_value=[source]),
            patch.object(domain_study, "_structured", side_effect=structured),
            patch.object(domain_study.kernel, "record_request"),
        ):
            result = reader.study("可以投产吗？", object(), engine)
        self.assertTrue(result["sections"]["frontier"])
        self.assertLessEqual(result["metrics"]["calls"], 14)
        return result, observed

    def test_narrow_answer_gets_fresh_grounding_and_review(self):
        saved, calls = self.restricted_run()
        self.assertEqual(saved["metrics"]["calls"], 14)
        self.assertEqual(saved["sections"]["answer"][0]["citations"][0]["page"], 4)
        self.assertEqual(len(saved["sections"]["next"]), 1)
        self.assertNotIn("能直接用于生产", str(calls[2:]))
        self.assertEqual(calls[3][1][1]["question"], "可以投产吗？")
        self.assertIn("only a laboratory", calls[3][1][0]["evidence"][0]["quote"])

    def test_repair_never_retries_rejected_answer_or_discards_first_findings(self):
        for options, n in (
            (dict(calls=11), 2),
            (dict(engine="pi"), 2),
            (dict(review=[1]), 4),
            (dict(failure=ValueError("bad response")), 3),
            (dict(repeated=True), 3),
            (dict(failure=domain_study.TemporaryModelError("busy")), 3),
        ):
            with self.subTest(options=options):
                saved, calls = self.restricted_run(**options)
                self.assertEqual(len(calls), n)
                self.assertFalse(saved["sections"]["answer"] or saved["sections"]["next"])

    def test_same_phrase_on_two_pages_needs_a_matching_location(self):
        phrase = "the average success rate was stable"
        source = row([q(2, "Simulation only: " + phrase), q(8, "Hardware: " + phrase)])
        picks = native_evidence.select(source, "[S1，第8页] “" + phrase + "”")
        self.assertEqual(picks[0]["page"], 8)
        sources = {"S1": {**source, "quotes": picks}}
        self.assertFalse(domain_study._ground(claim(phrase), sources))
        for page in (1, 9, True, -1, 0, "8", None, 8.0):
            item = claim(phrase)
            item[0]["evidence"][0]["page"] = page
            self.assertFalse(domain_study._ground(item, sources))
        item = claim(phrase)
        item[0]["evidence"][0]["page"] = 8
        proof = domain_study._ground(item, sources)[0]["evidence"][0]
        self.assertEqual(proof["page"], 8)
        self.assertIn("Hardware", proof["context"])
        self.assertNotIn("Simulation", proof["context"])

    def test_page_less_duplicate_context_and_inline_labels(self):
        phrase = "the sensor was stable"
        source = row([q(None, "Simulated: " + phrase), q(None, "On hardware: " + phrase)])
        self.assertFalse(domain_study._ground(claim(phrase), {"S1": source}))
        source["quotes"] = [q(None, phrase), q(None, "Unverified: " + phrase)]
        candidate = claim(phrase)
        candidate[0]["evidence"][0]["page"] = None
        result = domain_study._ground(candidate, {"S1": source})
        self.assertIn("Unverified", result[0]["evidence"][0]["context"])
        for text in ["研究S1表明", "可见[K77]", "见S123。"]:
            candidate[0]["text"] = text
            self.assertFalse(domain_study._ground(candidate, {"S1": source}))
        candidate[0]["text"] = "可在 ROS2 中复核。"
        self.assertTrue(domain_study._ground(candidate, {"S1": source}))

    def test_late_quotation_and_full_context(self):
        literal = "a counterexample with conditions"
        text = "x" * 2600 + "限定条件 " + literal + " afterwards" + "y" * 2600
        source = row([q(1, "earlier material"), q(8, text), q(9, "final page")])
        selected = native_evidence.select(source, "[S1] “" + literal + "”")
        self.assertLessEqual(len(selected), 4)
        self.assertTrue(all(len(x["excerpt"]) <= 2200 for x in selected))
        self.assertEqual({x["page"] for x in selected}, {1, 8, 9})
        grounded = domain_study._ground(claim(literal), {"S1": {**source, "quotes": selected}})
        self.assertEqual(grounded[0]["evidence"][0]["page"], 8)
        self.assertIn("限定条件", grounded[0]["evidence"][0]["context"])

    def test_fabrication_and_invisible_text_cannot_be_grounded(self):
        source = row([q(1, "a" * 2400 + "hidden phrase beyond window")])
        selected = native_evidence.select(source, "[S1] “invented quotation”")
        visible = {"S1": {**source, "quotes": selected}}
        self.assertEqual(domain_study._ground(claim("invented quotation"), visible), [])
        self.assertEqual(domain_study._ground(claim("hidden phrase beyond window"), visible), [])

    def test_ordinary_markers_keep_first_and_last_page(self):
        source = row([q(n, "material number " + str(n)) for n in range(1, 7)])
        selected = native_evidence.select(source, "此前研究 [S1]，另有反例。")
        self.assertEqual([x["page"] for x in selected], [1, 6, 2, 3])

    def test_page_ranges_use_read_endpoints_and_preserve_boundaries(self):
        source = row([q(n, "page " + str(n)) for n in range(1, 11)])
        selected = native_evidence.select(source, "[S1，第 7—8 页]")
        self.assertEqual([x["page"] for x in selected], [7, 8, 1, 10])
        selected = native_evidence.select(source, "［S1，第 2、6 页］")
        self.assertEqual([x["page"] for x in selected], [2, 6, 1, 10])
        for draft in ("[S2，第 7—8 页]", "[S1，第 70—80 页]"):
            self.assertEqual([x["page"] for x in native_evidence.select(source, draft)], [1, 10, 2, 3])

    def test_paragraph_hints_use_only_valid_offsets_and_deduplicate(self):
        text = (
            "a" * 2500
            + "fourth paragraph counterexample"
            + "b" * 2500
            + "sixth paragraph conditions"
            + "c" * 2500
        )
        source = row([{**q(None, text), "_paragraphs": [(4, 2500), (5, 2600), (6, 5030)]}])
        selected = native_evidence.select(source, "[S1，第 4—6 段]")
        self.assertTrue(any("fourth paragraph counterexample" in x["excerpt"] for x in selected))
        self.assertTrue(any("sixth paragraph conditions" in x["excerpt"] for x in selected))
        self.assertTrue(
            all(
                x["_full_excerpt"] == text and text[x["_window_start"] :].startswith(x["excerpt"])
                for x in selected
            )
        )
        self.assertLessEqual(len(selected), 4)
        selected = native_evidence.select(source, "[S1，第 4、5 段]")
        self.assertEqual(sum("fourth paragraph counterexample" in x["excerpt"] for x in selected), 1)
        source["quotes"][0]["_paragraphs"] = [(4, -1), (6, len(text) + 1), ("4", 2500)]
        self.assertFalse(
            any(
                "sixth paragraph conditions" in x["excerpt"]
                for x in native_evidence.select(source, "[S1，第 4—6 段]")
            )
        )

    def test_verified_quote_takes_priority_over_location_hint(self):
        source = row(
            [q(n, ("verified conditions here" if n == 5 else "page " + str(n))) for n in range(1, 10)]
        )
        selected = native_evidence.select(source, "[S1，第 7—8 页] [S1] “verified conditions here”")
        self.assertEqual(selected[0]["page"], 5)
        self.assertIn(7, [x["page"] for x in selected])

    def test_page_hint_prefers_full_read_and_preserves_comparison(self):
        inputs = [
            q(None, "background"),
            q(2, "hit"),
            q(3, "short"),
            q(2, "the full second page"),
            q(3, "the full third page"),
            q(9, "last"),
        ]
        chosen = native_evidence.select(row(inputs), "[S1，第2—3页]")
        self.assertEqual([x["page"] for x in chosen], [2, 3, None, 9])
        self.assertEqual(
            [x["excerpt"] for x in chosen[:2]], ["the full second page", "the full third page"]
        )

    def test_short_range_includes_read_interior_not_unrelated_lead(self):
        inputs = [{**q(None, str(n) + " paragraph"), "_paragraphs": [(n, 0)]} for n in range(1, 11)]
        chosen = native_evidence.select(row(inputs), "[S1，第 5 至 7 段]")
        self.assertEqual({x["excerpt"] for x in chosen}, {f"{n} paragraph" for n in (1, 5, 6, 7)})

    def test_study_sends_same_windows_to_ground_and_excludes_flags(self):
        reader = domain_study.Reader({})
        good = {
            **row([q(1, "early source material"), q(7, "late evidence phrase")]),
            "url": "",
            "provider": "",
            "integrity": {"status": "ok"},
        }
        bad = {
            **row([q(1, "excluded dangerous text")]),
            "id": "S2",
            "url": "",
            "provider": "",
            "integrity": {"status": "retracted"},
        }
        observed = []

        def structured(backend, system, data, key):
            observed.append((key, data))
            return claim("late evidence phrase") if key == "rows" else [0]

        with (
            patch.object(domain_study.open_loop, "run", return_value="[S1] “late evidence phrase”"),
            patch.object(reader, "shortlist", return_value=[good, bad]),
            patch.object(domain_study, "_structured", side_effect=structured),
            patch.object(domain_study.kernel, "record_request"),
        ):
            result = reader.study("question", object(), "native")
        self.assertEqual([s["id"] for s in observed[0][1]["sources"]], ["S1"])
        self.assertEqual(result["sections"]["gaps"][0]["citations"][0]["page"], 7)
        self.assertNotIn("_full_excerpt", str(observed))

    def test_other_kernel_preserves_first_four(self):
        reader = domain_study.Reader({})
        source = {
            **row([q(n, "source text number " + str(n)) for n in range(1, 7)]),
            "url": "",
            "provider": "",
            "integrity": {"status": "ok"},
        }
        observed = []

        def structured(backend, system, data, key):
            observed.append(data)
            return claim("source text number 1") if key == "rows" else [0]

        with (
            patch.object(domain_study.open_loop, "run", return_value="[S1] “source text number 6”"),
            patch.object(reader, "shortlist", return_value=[source]),
            patch.object(domain_study, "_structured", side_effect=structured),
            patch.object(domain_study.kernel, "record_request"),
        ):
            reader.study("question", object(), "pi")
        self.assertEqual([q["page"] for q in observed[0]["sources"][0]["quotes"]], [1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
