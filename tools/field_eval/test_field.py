"""Regression checks without model fees, remote tools, or the user's knowledge base."""

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from lab.semantic_transport import TemporaryModelError

from . import blind, run
from .collect import tags, window
from .protocol import freeze, pack, write
from .shelf import Shelf


def sample():
    return [
        dict(
            id="S1",
            title="Article one",
            kind="news",
            provider="A",
            url="https://example.org/story",
            period=0,
            published="2023-10-01",
            text="Earlier",
            body=["Earlier context", "Further proof"],
        ),
        dict(
            id="S2",
            title="Article two",
            kind="papers",
            provider="B",
            url="https://example.org/abs",
            period=1,
            published="2025-11-01",
            text="Newer",
            body=["Newer"],
            pages=["one", "two facts"],
        ),
    ]


class FieldTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_period_is_a_permission_boundary(self):
        self.assertEqual(-1, window(dict(published="2024-02-01", version="2025-05-01")))
        early = Shelf(sample(), 0)
        for kind in ("read_source", "read_pdf", "verify"):
            self.assertIn("error", early.answer(kind, "S2|1"))
        for q in ("*", "new|*", "article", "new|article"):
            self.assertEqual(0, early.answer("papers", q)["count"])
        late = Shelf(sample(), 1)
        self.assertEqual(1, late.answer("news", "old|*")["count"])
        self.assertEqual(2, late.answer("read_pdf", "S2|facts")["matches"][0]["page"])
        self.assertIn("error", late.answer("read_pdf", "S2|3"))
        self.assertFalse(late.answer("verify", "S2|guessed")["found"])
        self.assertEqual(2, late.answer("verify", "S1|further proof")["section"])
        self.assertIn("error", late.answer("read_source", "https://example.org/story"))
        self.assertEqual(2, late.answer("read_source", "S1|2")["parts"][0]["section"])

    def test_no_version_or_title_recycling(self):
        self.assertTrue(
            tags(dict(url="https://arxiv.org/abs/2401.12345v2"))
            & tags(dict(url="https://arxiv.org/pdf/2401.12345v1"))
        )
        self.assertTrue(tags(dict(title="Something new!")) & tags(dict(title="Something New")))

    def test_assignment_and_goal(self):
        mapping = run.assignment(self.root)
        self.assertEqual(mapping, run.assignment(self.root))
        self.assertEqual(run.prompt(1), run.prompt(4))
        self.assertNotIn("反例", run.prompt(1))
        self.assertIn("baseline", run.prompt(4, "baseline"))
        with self.assertRaises(FileExistsError):
            write(self.root / "private" / "assignment.json", {})

    def test_mask_and_receipts(self):
        c = {s["id"]: s for s in sample()}
        rec = Shelf(sample(), 1)
        for phase in (0, 1):
            events = [dict(event="model", identity="secret")]
            for name, q in [("news", "*"), ("read_pdf", "S2|2"), ("verify", "S2|wrong")]:
                if not phase and name != "news":
                    continue
                events.append(dict(event="tool", name=name, query=q, observation=rec(name, q)))
            write(
                run.casepath(self.root, "1A", phase),
                dict(events=events, status="ok", final="dsh Native Pi Deep Agents S2"),
            )
        data = blind.packet(self.root, "1A", c)
        self.assertEqual({"S2"}, set(data["sources"]))
        self.assertNotIn("secret", pack(data))
        self.assertNotIn("dsh", pack(data))
        self.assertEqual("two facts", data["sources"]["S2"]["passages"]["p2"][0]["text"])
        with self.assertRaises(ValueError):
            blind.validate(
                dict(scores=[2] * 5, reasons=["x"] * 5, claim="a", locator="p2", source="S1"), data
            )
        with self.assertRaises(ValueError):
            blind.validate(
                dict(scores=[3] * 5, reasons=["x"] * 5, claim="a", locator="p2", source="S2"), data
            )

    def test_network_retries_replay_no_actions(self):
        backend = SimpleNamespace(model="test")
        with (
            patch.object(run.time, "sleep"),
            patch.object(
                run.open_loop, "infer", side_effect=[TemporaryModelError("HTTP 520"), ({"text": "ok"}, {})]
            ) as call,
        ):
            errors = []
            result, _ = run.inference(backend, "sys", [], [], errors)
            self.assertEqual("ok", result["text"])
            self.assertEqual("520", errors[0]["code"])
            self.assertEqual(call.call_args_list[0], call.call_args_list[1])
        with (
            patch.object(run.time, "sleep"),
            patch.object(run.open_loop, "infer", side_effect=TemporaryModelError("no connection")) as call,
        ):
            with self.assertRaises(TemporaryModelError):
                run.inference(backend, "sys", [], [], [])
            self.assertEqual(3, call.call_count)

    def test_drift_and_order(self):
        freeze(self.root)
        write(self.root / "run-lock.json", dict(value=1))
        contract = run.digest(self.root / "run-lock.json")
        for p in (0, 1):
            for k in blind.CODES:
                write(run.casepath(self.root, k, p), dict(status="cancelled"))
            run.stage(self.root, p, blind.CODES, contract)
        blind.check_seals(self.root)
        with patch.object(blind, "snapshot", return_value=sample()):
            blind.prepare(self.root)
        for rater in blind.RATERS:
            for k in blind.CODES:
                blind.submit(self.root, rater, k, {"missing": True})
            blind.seal(self.root, rater)
        with self.assertRaises(FileExistsError):
            blind.submit(self.root, "terra", "1B", {"missing": True})
        run.casepath(self.root, "1A", 0).write_text("{}")
        with self.assertRaises(ValueError):
            blind.check_seals(self.root)


class MeasureTests(TestCase):
    def test_repeat_has_no_more_weight_than_other_topics(self):
        from .analyze import balance, primary

        rows = [
            dict(topic=i, axes=[n, n, n, 1, 2] if n is not None else None)
            for i, n in [(0, 2), (1, 1), (2, 1), (0, 2)]
        ]
        self.assertEqual(4, balance(rows, primary))
        rows[-1]["axes"] = None
        self.assertEqual(4, balance(rows, primary))
        self.assertEqual(3, balance(rows, primary, True))

    def test_identity_cannot_be_revealed_early(self):
        from .analyze import authorize

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises((OSError, ValueError)):
                authorize(root)
            self.assertFalse((root / "reveal.json").exists())

    def test_inline_data_cannot_become_active(self):
        from .reader import html

        with tempfile.TemporaryDirectory() as temp:
            path = html(Path(temp) / "qa.html", {"case": "</script><script>window.attack=1</script>"}, [])
            self.assertNotIn("<script>window.attack", path.read_text("utf8"))


class PublishedRecordTests(TestCase):
    def test_public_scores_and_timeline_recompute_without_private_files(self):
        import json

        from .analyze import comparisons
        from .protocol import PLAN, ROOT, pack, read

        data = read(ROOT / "docs/fixtures/field-recheck-01.json")
        self.assertEqual(data["plan"], json.loads(pack(PLAN)))
        stamps = data["timeline"]
        self.assertLess(stamps["plan"], stamps["run-lock"])
        self.assertLess(stamps["run-lock"], stamps["stage-0"])
        self.assertLess(stamps["stage-0"], stamps["stage-1"])
        self.assertLess(stamps["stage-1"], stamps["blind-lock"])
        for r in ("sealed-terra", "sealed-audit"):
            self.assertLess(stamps["blind-lock"], stamps[r])
            self.assertLess(stamps[r], stamps["reveal"])
        self.assertLess(stamps["browser"], stamps["reveal"])
        self.assertEqual(111, len({item["url"] for item in data["sources"]}))
        self.assertEqual(62, sum(bool(item.get("pages")) for item in data["sources"]))
        self.assertEqual(722, sum(item.get("pages", 0) for item in data["sources"]))
        pairs = data["cases"]
        self.assertEqual(len(pairs), 16)
        self.assertEqual(15, sum(p["lookup"]["found"] for p in pairs))
        self.assertEqual(34, sum(p["lookup"]["actions"] for p in pairs))
        for i in range(1, 5):
            self.assertEqual(set(run.ENGINES), {r["engine"] for r in pairs if r["key"][0] == str(i)})
        for row in pairs:
            self.assertEqual(row["models"], ["gpt-6.1-terra"])
            self.assertEqual(row["topic"], PLAN["rounds"][int(row["key"][0]) - 1])
            row["grades"] = [
                dict(scores=scores) if scores else {"missing": True} for scores in row["scores"]
            ]
            if row["axes"]:
                self.assertEqual(row["axes"], [(a + b) / 2 for a, b in zip(*row["scores"])])
                self.assertEqual(len(row["desktop"]), 2)
        self.assertEqual(data["stats"], comparisons(pairs))
