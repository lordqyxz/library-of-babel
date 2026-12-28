"""Offline tests for the independent public study history."""

import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from lab import public_study
from lab.domain_study import MODEL, DomainStudy
from lab.workspace import Workspace


class Store:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE unrelated (body TEXT)")
        self.db.execute("INSERT INTO unrelated VALUES ('private')")
        self.db.commit()

    @contextmanager
    def _db(self, write=False):
        try:
            yield self.db
            if write:
                self.db.commit()
        except Exception:
            self.db.rollback()
            raise


class PublicStudyTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.workspace = Mock(store=self.store)
        self.service = DomainStudy(self.workspace)
        self.service.backend = Mock(return_value=object())
        self.data = dict(
            studyId="a" * 32,
            question="什么是具身智能？",
            expectedVersion=0,
            generator=MODEL,
            cloudConfirmed=True,
        )
        self.study = {"sections": {}, "sources": [], "warnings": [], "metrics": {"kept": 0}}

    def save(self, data=None):
        with (
            patch("lab.public_study.Reader") as reader,
            patch("lab.public_study.kernel.current_kernel", return_value="native"),
        ):
            reader.return_value.study.return_value = dict(self.study)
            before = public_study.history(self.service, (data or self.data)["studyId"])["history"]
            result = public_study.run(self.service, data or self.data)
            reader.assert_called_once_with({})
            reader.return_value.study.assert_called_once_with(
                (data or self.data)["question"].strip(),
                self.service.backend.return_value,
                "native",
                **({"previous": before[-1]} if before else {}),
            )
            return result

    def test_versions_conflicts_and_independent_history(self):
        first = self.save()["history"][0]
        self.assertEqual(
            (first["version"], first["question"], first["kernel"]), (1, self.data["question"], "native")
        )
        self.assertIn("+00:00", first["created"])
        with self.assertRaises(ValueError):
            self.save()
        second = self.save({**self.data, "expectedVersion": 1})
        self.assertEqual([s["version"] for s in second["history"]], [1, 2])
        with self.assertRaises(ValueError):
            self.save({**self.data, "expectedVersion": 2, "question": "另一个问题"})
        self.assertEqual(self.service.history("other", self.data["studyId"]), {"history": []})
        self.assertEqual(self.store.db.execute("SELECT * FROM unrelated").fetchall(), [("private",)])

    def test_repeated_paper_is_marked_in_post_and_history_without_changing_saved_record(self):
        self.study["sources"] = [dict(id="S7", url="arxiv:2406.10000v1", quotes=[dict(excerpt="first")])]
        self.save()
        self.study["sources"] = [
            dict(id="S2", url="doi:10.48550/arxiv.2406.10000", quotes=[dict(excerpt="second")])
        ]
        self.study["sections"] = {"change": [dict(refs=["S2"])]}
        updated = self.save({**self.data, "expectedVersion": 1})["history"]
        self.assertEqual(updated[1]["comparisonOverlap"], "all")
        self.assertEqual(updated, public_study.history(self.service, self.data["studyId"])["history"])
        for row in self.store.db.execute("SELECT body FROM kb_syntheses"):
            self.assertNotIn("comparisonOverlap", row[0])

    def test_reject_invalid_and_missing_permission_before_model(self):
        for changes in (
            {"cloudConfirmed": False},
            {"generator": "other"},
            {"studyId": "A" * 32},
            {"question": " "},
            {"question": "x" * 401},
            {"expectedVersion": True},
            {"expectedVersion": -1},
            {"threadId": "private"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                public_study.run(self.service, {**self.data, **changes})
        self.service.backend.assert_not_called()
        self.assertEqual(public_study.history(self.service, self.data["studyId"]), {"history": []})

    def test_failure_does_not_save(self):
        with patch("lab.public_study.Reader") as reader:
            reader.return_value.study.side_effect = RuntimeError("offline failure")
            with self.assertRaises(RuntimeError):
                public_study.run(self.service, self.data)
        self.assertEqual(public_study.history(self.service, self.data["studyId"]), {"history": []})
        self.service.backend.side_effect = ValueError("model mismatch")
        with self.assertRaises(ValueError):
            public_study.run(self.service, self.data)
        self.assertEqual(public_study.history(self.service, self.data["studyId"]), {"history": []})

    def test_public_queries_are_isolated_and_validate_scope(self):
        self.save()
        self.store.db.execute("INSERT INTO kb_syntheses VALUES (?,?,?,?)", ("private", "x", 1, "{}"))
        workspace = Mock(domain_study=self.service)
        get = lambda params: Workspace.get(workspace, "/api/knowledge/synthesis", params)
        self.assertEqual(len(get({"studyId": [self.data["studyId"]]})["history"]), 1)
        recent = get({"scope": ["public"]})["recent"]
        self.assertEqual(len(recent), 1)
        self.assertEqual(set(recent[0]), {"studyId", "question", "version", "created"})
        for params in (
            {"studyId": ["bad"]},
            {"scope": ["private"]},
            {"scope": ["public"], "threadId": ["private"]},
            {"threadId": ["public"], "turnId": [self.data["studyId"]]},
            {"studyId": [self.data["studyId"], self.data["studyId"]]},
            {},
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                get(params)


class PublicStudyRuntimeIntegrationTests(unittest.TestCase):
    """Exercise the real application route and runtime with isolated storage."""

    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ws = Workspace(Path(directory.name), Mock(), Mock())
        self.item = self.ws.store.create(
            kind="note", title="Private fixture", tags=[], pages=[(1, "PRIVATE LIBRARY CONTENT")]
        )
        with self.ws.qa._db(write=True) as db:
            db.execute("INSERT INTO threads VALUES (?,?)", ("private-thread", '{"private":true}'))
        self.before_items = self.ws.store.list_items()
        self.backend = SimpleNamespace(model="gpt-6.1-terra", _provider="openai")
        self.model_mock = self.enterContext(
            patch.object(self.ws.semantic_topics, "_backend", return_value=(MODEL, self.backend))
        )
        self.reader = self.enterContext(patch("lab.public_study.Reader"))
        self.reader.return_value.study.side_effect = lambda *args, **kwargs: {
            "sections": {},
            "sources": [],
            "warnings": [],
            "metrics": {"kept": 0},
        }
        self.data = dict(
            studyId="b" * 32, question="公开问题", expectedVersion=0, generator=MODEL, cloudConfirmed=True
        )

    def post(self, changes=None):
        return self.ws.post("/api/knowledge/synthesis", {**self.data, **(changes or {})})

    def history(self):
        return self.ws.get("/api/knowledge/synthesis", {"studyId": [self.data["studyId"]]})["history"]

    def test_runtime_routes_versions_and_private_isolation(self):
        first = self.post()["history"][0]
        self.assertEqual(first["version"], 1)
        self.assertEqual(first["kernel"], "native")
        self.reader.assert_called_once_with({})
        self.reader.return_value.study.assert_called_once_with("公开问题", self.backend, "native")
        run = self.ws.runtime.runs()[0]
        self.assertEqual(run["status"], "done")
        self.assertEqual(run["steps"][0]["id"], "domain_study")
        self.assertEqual(run["steps"][0]["kernel"], "native")
        self.assertEqual(self.history(), [first])
        self.assertEqual(
            self.ws.get("/api/knowledge/synthesis", {"scope": ["public"]})["recent"][0]["version"], 1
        )
        second = self.post({"expectedVersion": 1})["history"]
        self.assertEqual([row["version"] for row in second], [1, 2])
        self.assertEqual(second[0], first)
        self.assertEqual(self.reader.call_count, 2)
        self.assertEqual(
            self.reader.return_value.study.call_args.args, ("公开问题", self.backend, "native")
        )
        self.assertEqual(self.reader.return_value.study.call_args.kwargs, {"previous": first})
        self.assertEqual(self.history(), second)
        with self.assertRaises(ValueError):
            self.post({"expectedVersion": 1})
        self.assertEqual(self.reader.call_count, 2)
        self.assertEqual(self.ws.store.list_items(), self.before_items)
        with self.ws.qa._db() as db:
            self.assertEqual(
                db.execute("SELECT * FROM threads").fetchall(), [("private-thread", '{"private":true}')]
            )
        with self.ws.store._db() as db:
            self.assertEqual(
                [
                    tuple(row)
                    for row in db.execute("SELECT thread_id, COUNT(*) FROM kb_syntheses GROUP BY thread_id")
                ],
                [("public", 2)],
            )

    def test_confirmed_older_answer_survives_reload_and_cannot_override_newer_claim(self):
        def answer():
            quote = dict(page=2, excerpt="We evaluated on a single site.")
            source = dict(
                id="S4",
                url="arxiv:2406.10000v2",
                title="One factory",
                quotes=[quote],
                integrity=dict(status="matched"),
            )
            claim = dict(text="只验证了一处现场。", refs=["S4"], citations=[dict(id="S4", **quote)])
            return dict(sections=dict(answer=[claim]), sources=[source], warnings=[], metrics=dict(kept=1))

        gap = dict(sections=dict(answer=[], change=[]), sources=[], warnings=[], metrics=dict(kept=0))
        self.reader.return_value.study.side_effect = [answer(), gap, answer()]
        first = self.post()["history"][0]
        latest = self.post({"expectedVersion": 1})["history"][-1]
        self.assertEqual(latest["availableBaseline"], 1)
        with self.assertRaises(ValueError):
            self.post({"expectedVersion": 2, "compareVersion": 2})
        updated = self.post({"expectedVersion": 2, "compareVersion": 1})["history"]
        self.assertEqual(self.reader.return_value.study.call_args.kwargs["previous"], first)
        self.assertEqual(updated[2]["comparedVersion"], 1)
        self.assertNotIn("availableBaseline", updated[2])
        self.assertEqual(updated, self.history())
        with self.assertRaises(ValueError):
            self.post({"expectedVersion": 3, "compareVersion": 1})
        self.assertEqual(self.reader.call_count, 3)

    def test_rejections_never_reach_research(self):
        for changed in (
            {"cloudConfirmed": False},
            {"generator": "other"},
            {"threadId": "private-thread"},
            {"turnId": "private-turn"},
            {"turnData": {"query": "private"}},
            {"expectedVersion": 1},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.post(changed)
        self.assertEqual(self.history(), [])
        self.reader.assert_not_called()
        self.model_mock.assert_not_called()
        self.ws.runtime.enable("domain_study", False)
        with self.assertRaises(ValueError):
            self.post()
        self.reader.assert_not_called()
        self.assertEqual(self.history(), [])

    def test_actual_backend_mismatch_never_reaches_reader(self):
        self.model_mock.return_value = (
            MODEL,
            type("Backend", (), {"model": "other", "_provider": "openai"})(),
        )
        with self.assertRaises(ValueError):
            self.post()
        self.reader.assert_not_called()
        self.assertEqual(self.history(), [])

    def test_progress_snapshots_completion_and_late_callback(self):
        from threading import Event, Thread

        entered, release = Event(), Event()
        failures = []

        def study(*args, **kwargs):
            self.reader.return_value.progress("synthesis")
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test timed out")
            self.reader.return_value.progress("review")
            return {"sections": {}, "sources": [], "warnings": [], "metrics": {"kept": 0}}

        self.reader.return_value.study.side_effect = study

        def execute():
            try:
                self.post()
            except Exception as exc:
                failures.append(exc)

        worker = Thread(target=execute)
        worker.start()
        self.addCleanup(lambda: (release.set(), worker.join(5)))
        self.assertTrue(entered.wait(5))
        active = {"studyId": self.data["studyId"], "phase": "synthesis"}
        result = self.ws.get("/api/knowledge/synthesis", {"studyId": [self.data["studyId"]]})
        self.assertEqual(result, {"history": [], "progress": active})
        self.assertEqual(
            self.ws.get("/api/knowledge/synthesis", {"scope": ["public"]}), {"recent": [], "active": active}
        )
        self.assertEqual(self.ws.get("/api/knowledge/synthesis", {"studyId": ["c" * 32]}), {"history": []})
        with self.assertRaises(ValueError):
            self.post()
        self.assertEqual(self.reader.call_count, 1)
        release.set()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(len(self.history()), 1)
        self.assertEqual(
            set(self.ws.get("/api/knowledge/synthesis", {"studyId": [self.data["studyId"]]})), {"history"}
        )
        self.assertEqual(set(self.ws.get("/api/knowledge/synthesis", {"scope": ["public"]})), {"recent"})
        self.reader.return_value.progress("search")
        self.assertEqual(set(self.ws.get("/api/knowledge/synthesis", {"scope": ["public"]})), {"recent"})

    def test_progress_cleared_after_failure_and_retry(self):
        seen = []

        def failing(*args, **kwargs):
            seen.append(self.ws.get("/api/knowledge/synthesis", {"studyId": [self.data["studyId"]]}))
            self.reader.return_value.progress("review")
            raise RuntimeError("simulated")

        self.reader.return_value.study.side_effect = failing
        with self.assertRaises(ValueError):
            self.post()
        self.assertEqual(
            seen, [{"history": [], "progress": {"studyId": self.data["studyId"], "phase": "search"}}]
        )
        self.assertEqual(
            self.ws.get("/api/knowledge/synthesis", {"studyId": [self.data["studyId"]]}), {"history": []}
        )
        self.reader.return_value.study.side_effect = lambda *a, **kw: {
            "sections": {},
            "sources": [],
            "warnings": [],
            "metrics": {"kept": 0},
        }
        self.assertEqual(self.post()["history"][0]["version"], 1)


if __name__ == "__main__":
    unittest.main()
