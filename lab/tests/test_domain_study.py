"""All documents, public lookups and model outputs here are isolated fixtures."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from lab import kernel
from lab.domain_study import DomainStudy, Reader, MODEL, _ground
from lab.knowledge import KnowledgeStore

OLD = "Only the simulated platform was evaluated."
NEW = "The authors tested the platform on the actual hardware."
PAPER = dict(
    title="Testing platforms",
    published="2024-06-02",
    text=NEW,
    provider="arXiv",
    url="https://arxiv.org/abs/2406.00001v1",
)
ROW = dict(
    section="concepts",
    text="两项试验使用了不同平台。",
    evidence=[dict(id="K1", quote=OLD), dict(id="S1", quote=NEW)],
)


def verdict(status):
    return dict(status=status, label="登记核查", reason="", links=[], registeredTitle="")


def reply(text="", **actions):
    return dict(
        text=text,
        calls=[dict(id=str(i), name=k, arguments={"query": v}) for i, (k, v) in enumerate(actions.items())],
    ), {}


def plan():
    return [
        reply(preprints="platforms"),
        reply(read_source="S1"),
        reply("[S1]"),
        reply(json.dumps(dict(rows=[ROW, {**ROW, "evidence": [dict(id="S1", quote=OLD)]}]))),
        reply('{"approved":[0,1,true]}'),
    ]


class DomainStudyTests(TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = KnowledgeStore(Path(td.name) / "db")
        self.item = self.store.create(kind="note", title="Simulation", tags=[], pages=[(1, OLD)])
        self.a = self.item["id"]
        self.turn = dict(
            id="turn",
            query="What is different?",
            claims=[dict(evidence=[dict(id=self.a, revision=1, page=1, excerpt=OLD)])],
        )
        self.thread = dict(id="thread", stale=False, versions={self.a: 1}, turns=[self.turn])
        self.model = Mock(return_value=(MODEL, SimpleNamespace(model="gpt-6.1-terra", _provider="openai")))
        self.ws = SimpleNamespace(
            store=self.store,
            qa=SimpleNamespace(get=lambda p: {"thread": self.thread}),
            semantic_topics=SimpleNamespace(_backend=self.model),
        )
        self.service = DomainStudy(self.ws)
        self.data = dict(
            threadId="thread", turnId="turn", generator=MODEL, cloudConfirmed=True, expectedVersion=0
        )
        self.web = self.enterContext(patch("lab.academic.sources", return_value=[PAPER]))
        self.check = self.enterContext(patch("lab.paper_integrity.check", return_value=verdict("matched")))
        self.infer = self.enterContext(patch("lab.open_loop.infer", side_effect=plan()))

    def test_versioned_and_verified(self):
        with kernel.execution("native") as run:
            result = self.service.run(self.data)["history"][0]
        self.assertEqual(run["calls"], 5)
        self.assertEqual(result["metrics"]["calls"], 5)
        self.assertEqual(result["metrics"]["tools"], 2)
        self.assertEqual(result["metrics"]["kept"], 1)
        self.assertEqual(result["sections"]["concepts"][0]["refs"], ["K1", "S1"])
        self.assertEqual(result["sections"]["concepts"][0]["citations"][1]["excerpt"], NEW)
        self.assertEqual(result["sources"][0]["revision"], 1)
        self.assertNotIn(self.a, repr(self.infer.call_args_list))
        self.assertTrue(any("仅有摘要" in item for item in result["warnings"]))
        self.assertEqual(len(self.store.list_items()), 1)
        self.assertEqual(DomainStudy(self.ws).history("thread", "turn"), {"history": [result]})
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.assertEqual(self.infer.call_count, 5)
        self.infer.side_effect = plan()
        self.assertEqual(self.service.run({**self.data, "expectedVersion": 1})["history"][1]["version"], 2)
        self.assertEqual(self.service.history("thread", "other")["history"], [])

    def test_no_authorization_or_stale(self):
        for changed in (
            {"generator": "local"},
            {"cloudConfirmed": 1},
            {"turnId": "bad"},
            {"expectedVersion": False},
        ):
            with self.assertRaises(ValueError):
                self.service.run({**self.data, **changed})
        with self.service.lock, self.assertRaises(ValueError):
            self.service.run(self.data)
        self.thread["stale"] = True
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.thread["stale"] = False
        self.turn["claims"][0]["evidence"][0]["excerpt"] = "never in the source"
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.web.assert_not_called()
        self.model.assert_not_called()
        self.infer.assert_not_called()

    def test_rejected_entire_claim_on_partial_mismatch_or_ineligible_evidence(self):
        for status in ("retracted", "mismatch", "notice"):
            with self.subTest(status=status):
                self.check.side_effect = lambda title, url: verdict(status if url else "unknown")
                self.infer.side_effect = plan()[:4]
                data = {
                    **self.data,
                    "expectedVersion": len(self.service.history("thread", "turn")["history"]),
                }
                result = self.service.run(data)["history"][-1]
                self.assertEqual(result["metrics"]["kept"], 0)
                self.assertEqual(result["sources"][0]["integrity"]["status"], status)
                self.assertNotIn(NEW, self.infer.call_args.args[2][0]["text"])
                self.assertFalse(result["sources"][0]["quotes"])

    def test_search_preview_is_never_evidence_and_review_can_veto(self):
        self.infer.side_effect = [plan()[0], plan()[2], plan()[3]]
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.infer.side_effect = plan()[:4] + [reply('{"approved":[false,-1,"0"]}')]
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.assertEqual(self.service.history("thread", "turn")["history"], [])
        self.infer.side_effect = plan()
        self.check.return_value = verdict("unknown")
        row = self.service.run(self.data)["history"][0]
        self.assertEqual(row["sources"][1]["integrity"]["status"], "unknown")

    def test_change_during_review_aborts_write(self):
        sequence = iter(plan())

        def infer(*args):
            if self.infer.call_count == 5:
                self.store.archive(self.a, True)
            return next(sequence)

        self.infer.side_effect = infer
        with self.assertRaises(ValueError):
            self.service.run(self.data)
        self.assertEqual(self.service.history("thread", "turn")["history"], [])

    def test_pdf_locations_and_errors(self):
        reader = Reader({})
        self.web.side_effect = [TimeoutError(), [PAPER]]
        self.assertIn("error", json.loads(reader.execute("papers", "platform")))
        reader.execute("preprints", "platform")
        self.assertEqual(reader.seen, {})
        with patch("lab.open_arxiv.pages", return_value=["first", NEW]):
            reader.execute("read_pdf", "S1|hardware")
        self.assertEqual(reader.seen["S1"]["quotes"], [dict(page=2, excerpt=NEW, level="全文片段")])
        self.assertEqual(reader.failures, 1)
        proposal = dict(
            section="timeline", text="平台试验", evidence=[dict(id="S1", quote=NEW.replace(" ", "   "))]
        )
        self.assertEqual(_ground([proposal], reader.seen)[0]["evidence"][0]["page"], 2)
        self.assertFalse(_ground([ROW, {}, None, {**proposal, "section": "other"}], reader.seen))

    def test_private_context_is_not_in_the_exploration_loop(self):
        self.turn["query"] = "请理解平台。不要联系 me@example.org"
        self.service.run(self.data)
        first = self.infer.call_args_list[0].args[2][0]["text"]
        self.assertNotIn(OLD, first)
        self.assertNotIn("me@example.org", first)
        reader = Reader({})
        for q in ["test@example.org", "https://www.example.org", "sk-notarealcredential", "123456789"]:
            self.assertIn("error", json.loads(reader.execute("papers", q)))
        self.web.assert_called_once()

    def test_context_and_per_snippet_level(self):
        text = "Training did not improve accuracy in this limited task."
        row = dict(section="gaps", text="测试条件有限", evidence=[dict(id="S1", quote=text[17:])])
        source = dict(
            title="Platform",
            published="",
            level="全文片段",
            quotes=[
                dict(page=None, excerpt=text, level="摘要"),
                dict(page=5, excerpt=NEW, level="全文片段"),
            ],
        )
        proof = _ground([row], {"S1": source})[0]["evidence"][0]
        self.assertIn("did not", proof["context"])
        self.assertEqual(proof["level"], "摘要")

    def test_follow_up_is_checked_against_host_question_only(self):
        from lab.domain_study import _ground

        quote = "Observed in the laboratory only."
        source = dict(title="A test", published="2025", level="摘要", quotes=[dict(page=None, excerpt=quote)])
        question = "换到室外是否可靠？"
        proposal = dict(text="能在室外复测吗？", evidence=[dict(id="S1", quote=quote)],
                        question="模型自行替换的问题", previousAnswer="无效旧版")
        rows = _ground([dict(proposal, section=s) for s in ("answer", "next")],
                       {"S1": source}, question=question)
        self.assertNotIn("question", rows[0])
        self.assertEqual(rows[1]["question"], question)
        self.assertNotIn("previousAnswer", rows[1])
        self.assertNotIn(question, str(rows[1]["evidence"]))
        self.assertEqual(rows[1]["evidence"][0]["quote"], quote)

    def test_same_work_across_doi_and_version(self):
        from lab.domain_study import _group_works

        rows = [
            dict(id="K1", url="https://arxiv.org/abs/2406.00001v1", title="Example K"),
            dict(id="S1", url="https://doi.org/10.48550/arxiv.2406.00001", title="Example paper revisited"),
            dict(id="S2", url="https://arxiv.org/abs/2406.00001v2", title="Example PDF"),
            dict(id="S3", url="", title="example paper revisited!"),
            dict(id="S4", url="https://arxiv.org/abs/2406.00002v1", title="Other"),
        ]
        _group_works(rows)
        self.assertCountEqual(rows[0]["sameWork"], ["S1", "S2", "S3"])
        self.assertEqual(rows[4]["sameWork"], [])

    def test_institutional_news_is_separate_and_does_not_receive_query(self):
        row = dict(
            title="Robotics research",
            summary="Robots on a simulated platform.",
            published="2025-02-03",
            feed="deepmind",
            url="https://deepmind.google/blog/robots/",
            source="Google DeepMind",
        )
        reader = Reader({})
        with patch(
            "lab.domain_study.fetch_feeds",
            return_value={
                "articles": [row, {**row, "url": "https://unrelated.example/story"}],
                "errors": [{"id": "mit_ai", "error": "timeout"}],
            },
        ) as fetch:
            self.assertFalse(json.loads(reader.execute("recent", "history"))["results"])
            result = json.loads(reader.execute("recent", "simulated platform"))
            self.assertEqual(result["unavailable"], ["mit_ai"])
            self.assertEqual(len(result["results"]), 1)
            self.assertFalse(reader.seen)
            self.assertEqual(json.loads(reader.execute("read_source", "S1"))["type"], "新闻摘要")
            self.assertEqual(reader.seen["S1"]["quotes"][0]["level"], "新闻摘要")
            fetch.assert_called_once_with(["ieee_robotics", "deepmind", "nvidia", "mit_ai"])

    def test_interrupted_exploration_preserves_only_read_evidence(self):
        from lab.semantic_transport import TemporaryModelError

        error = TemporaryModelError("HTTP 520")
        self.infer.side_effect = [error]
        with self.assertRaisesRegex(ValueError, "公开检索时模型连接中断"):
            self.service.run(self.data)
        self.infer.side_effect = [*plan()[:2], error, *plan()[3:]]
        saved = self.service.run(self.data)["history"][0]
        self.assertEqual(saved["metrics"]["calls"], 5)
        self.assertEqual(saved["metrics"]["tools"], 2)
        self.assertTrue(any("中断" in w for w in saved["warnings"]))
        self.web.assert_called_once()

    def test_retry_tool_free_review_only_does_not_replay_tools_or_accept_unreviewed_claims(self):
        from lab.semantic_transport import TemporaryModelError

        transient = TemporaryModelError("temporary transport problem")
        self.infer.side_effect = [*plan()[:4], transient, plan()[4]]
        with kernel.execution("native") as run:
            result = self.service.run(self.data)["history"][0]
        self.assertEqual(run["calls"], 6)
        self.assertEqual((result["metrics"]["calls"], result["metrics"]["tools"]), (6, 2))
        self.assertEqual(self.infer.call_args_list[-1], self.infer.call_args_list[-2])
        self.assertTrue(any("证据核验时连接中断" in w for w in result["warnings"]))
        self.web.assert_called_once()
        self.infer.side_effect = [*plan()[:4], transient, transient]
        with self.assertRaisesRegex(ValueError, "证据核验时模型连接中断"):
            self.service.run({**self.data, "expectedVersion": 1})
        self.assertEqual(len(self.service.history("thread", "turn")["history"]), 1)

    def test_generation_retry_never_spends_the_reserved_verification_call(self):
        from lab.semantic_transport import TemporaryModelError

        error = TemporaryModelError("temporary transport problem")
        self.infer.side_effect = [plan()[0], *([plan()[1]] * 10), plan()[2], error]
        with self.assertRaisesRegex(ValueError, "归纳时模型连接中断"):
            self.service.run(self.data)
        self.assertEqual(self.infer.call_count, 13)
        self.assertFalse(self.service.history("thread", "turn")["history"])

    def test_safe_failures_keep_stage_without_provider_details_or_replaying_requests(self):
        from lab.chat import ChatError

        for steps, error, expected in [
            (0,"生成模型请求失败（HTTP 429），请检查模型和服务配置。","公开检索时服务返回 HTTP 429"),
            (3,"模型返回的工具请求无法解析。","归纳时模型响应格式不完整"),
            (4,"返回模型与所选模型不一致。","证据核验时返回的模型与所选模型不一致"),
            (4,"upstream returned untrusted private request body","证据核验时未获得有效模型响应"),
        ]:
            with self.subTest(stage=steps):
                self.infer.reset_mock()
                self.infer.side_effect = [*plan()[:steps], ChatError(error)]
                with self.assertRaisesRegex(ValueError, expected) as failure:
                    self.service.run(self.data)
                self.assertNotIn("untrusted", str(failure.exception))
                self.assertEqual(self.infer.call_count, steps + 1)
                self.assertFalse(self.service.history("thread", "turn")["history"])
