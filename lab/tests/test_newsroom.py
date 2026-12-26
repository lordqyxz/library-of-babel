"""新闻工作台离线集成测试。真实解析、账本和检索，隔离网络、浏览器与模型。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from lab.newsroom import Newsroom
from lab.ollama import Ollama


DAY = "2026-10-19"
TODAY = "2026-10-20"
STORY = {
    "title": "机械臂抓取试验", "summary": "研究人员展示了机械臂抓取积木的过程。",
    "source": "量子位", "feed": "qbitai", "lang": "zh", "topic": "具身智能",
    "url": "https://www.qbitai.com/2026/10/112233.html", "published": DAY,
}


class NewsroomTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("lab.newsroom.today", return_value=TODAY))
        self.download = self.enterContext(patch("lab.feeds._download", side_effect=AssertionError))
        self.read = self.enterContext(patch("lab.investigate.read_article", side_effect=AssertionError))
        self.enterContext(patch("lab.newsroom.backends", return_value={}))
        self.engine = Mock(spec=Ollama, port=11434)
        self.engine.models.return_value = (None, [])
        self.desk = Newsroom(self.folder, self.engine)

    def add_story(self) -> dict:
        self.desk.ledger.ingest([STORY])
        event, = self.desk.view(DAY)["events"]
        return event

    def test_partial_sync_retains_failed_source_and_persists_status(self) -> None:
        existing = self.add_story()

        def get_feed(feed: str) -> bytes:
            if feed == "qbitai":
                raise TimeoutError
            self.assertEqual(feed, "openai")
            return b"""<rss><channel><item>
                <title>Robotics simulation benchmark</title>
                <description>Grasping tasks are evaluated in simulation.</description>
                <link>https://openai.com/index/robotics-simulation/</link>
                <pubDate>Mon, 19 Oct 2026 05:00:00 GMT</pubDate>
            </item></channel></rss>"""

        self.download.side_effect = get_feed
        request = {"ids": ["qbitai", "openai"]}
        first = self.desk.mutate("/api/sync", request)
        self.assertEqual((first["fetched"], first["added"]), (1, 1))
        self.assertEqual(first["counts"], {"qbitai": 0, "openai": 1})
        self.assertEqual([e["id"] for e in first["errors"]], ["qbitai"])
        repeated = self.desk.mutate("/api/sync", request)
        self.assertEqual(repeated["added"], 0)
        restored = Newsroom(self.folder, self.engine).view(DAY)
        self.assertEqual(restored["sync"], repeated)
        records = {r["feed"]: r for event in restored["events"] for r in event["articles"]}
        self.assertEqual(set(records), {"qbitai", "openai"})
        self.assertEqual(records["qbitai"]["id"], existing["id"])
        self.assertEqual(records["qbitai"]["summary"], STORY["summary"])
        self.assertEqual(records["openai"]["published"], DAY + "T13:00:00+08:00")

    def test_week_uses_seven_beijing_days_even_after_cache_warmup(self) -> None:
        boundary = {
            "前一天": "2026-10-12T15:59:59Z", "首日": "2026-10-12T16:00:00Z",
            "中间": "2026-10-16", "当日": "2026-10-19T15:59:59Z",
            "次日": "2026-10-19T16:00:00Z",
        }
        self.desk.ledger.ingest([
            dict(STORY, title="抓取试验" + label, published=stamp, url="")
            for label, stamp in boundary.items()
        ])
        request = {"newsDay": DAY, "method": "bm25", "limit": 8, "query": "抓取试验"}
        for day in (TODAY, "2026-10-12"):
            self.desk.ask(dict(request, newsDay=day))
        weekly = self.desk.ask(dict(request, week=True))
        self.assertEqual(weekly["total"], 3)
        self.assertEqual({s["name"] for s in weekly["sources"].values()},
                         {"量子位 · 抓取试验" + label for label in ("首日", "中间", "当日")})
        self.assertNotIn("次日", json.dumps(weekly, ensure_ascii=False))
        self.assertNotIn("前一天", json.dumps(weekly, ensure_ascii=False))
        daily = self.desk.ask(request)
        self.assertEqual(daily["total"], 1)
        self.assertIn("抓取试验当日", daily["answer"])
        self.assertEqual({e["published"][:10] for e in self.desk.view(DAY)["recent"]},
                         {"2026-10-13", "2026-10-16"})
        self.engine.embed.assert_not_called()
        self.engine.answer.assert_not_called()

    def test_future_cutoff_and_wrong_day_cannot_open_an_event(self) -> None:
        event = self.add_story()
        for day in (TODAY, "2026-10-21"):
            with self.subTest(day=day):
                with self.assertRaises(ValueError):
                    self.desk.mutate("/api/investigate", {"day": day, "id": event["id"]})
                with self.assertRaises(ValueError):
                    self.desk.ask({"newsDay": day, "eventId": event["id"], "query": "抓取"})
        with self.assertRaises(ValueError):
            self.desk.ask({"newsDay": "2026-10-21", "week": True, "query": "抓取"})
        with self.assertRaises(ValueError):
            self.desk.view("2026-10-21")
        self.read.assert_not_called()

    def test_first_calendar_day_does_not_underflow_the_week(self) -> None:
        first = "0001-01-01"
        self.assertEqual(self.desk.view(first)["recent"], [])
        with self.assertRaises(ValueError):
            self.desk.ask({"newsDay": first, "week": True, "query": "机械臂"})

    def test_invalid_retrieval_method_is_rejected_before_reading(self) -> None:
        event = self.add_story()
        for method in ([], {}, "other"):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "检索方式"):
                self.desk.mutate("/api/investigate", {"day": DAY, "id": event["id"], "method": method})
        self.read.assert_not_called()

    def test_investigation_uses_only_the_stored_source_for_that_day(self) -> None:
        event = self.add_story()
        injected = "https://example.invalid/untrusted"
        params = {"day": DAY, "url": injected, "articles": [dict(STORY, url=injected)],
                  "method": "bm25", "query": "抓取"}
        for key in ("", "unknown"):
            with self.assertRaises(ValueError):
                self.desk.mutate("/api/investigate", dict(params, id=key))
        self.read.assert_not_called()
        text = "研究人员使用机械臂进行了积木抓取测试，记录了不同角度下的失败次数。" * 4
        self.read.side_effect = None
        self.read.return_value = {"text": text, "chars": len(text)}
        result = self.desk.mutate("/api/investigate", dict(params, id=event["id"]))
        self.read.assert_called_once_with(event["articles"][0])
        self.assertTrue(result["ok"])
        self.assertEqual(result["url"], STORY["url"])
        self.assertIn("失败次数", result["paragraphs"][0]["text"])
        self.assertNotIn(injected, json.dumps(result))
        self.assertEqual(self.desk.view(DAY)["events"][0]["summary"], STORY["summary"])

    def test_manual_record_cannot_impersonate_a_subscription(self) -> None:
        self.desk.mutate("/api/article/add", STORY)
        event, = self.desk.view(DAY)["events"]
        self.assertEqual(event["articles"][0]["feed"], "manual")
        self.assertFalse(event["readable"])
        with self.assertRaisesRegex(ValueError, "没有可自动读取"):
            self.desk.mutate("/api/investigate", {"day": DAY, "id": event["id"], **STORY})
        self.read.assert_not_called()

    def test_insufficient_page_keeps_original_summary_available_for_questions(self) -> None:
        event = self.add_story()
        self.read.side_effect = ValueError("未找到足够的公开正文，请直接查看原文。")
        result = self.desk.mutate("/api/investigate", {"id": event["id"], "day": DAY})
        self.assertFalse(result["ok"])
        self.assertIn("原摘要", result["log"][-1])
        self.assertNotIn("paragraphs", result)
        self.assertEqual(self.desk.view(DAY)["events"], [event])
        answer = self.desk.ask({"newsDay": DAY, "eventId": event["id"],
                                "query": "机械臂抓取", "method": "bm25"})
        self.assertEqual(answer["mode"], "extract")
        self.assertIn(STORY["summary"], answer["answer"])

    def test_unconfigured_model_blocks_generation_without_losing_sources(self) -> None:
        event = self.add_story()
        for path in ("/api/analyze", "/api/compose"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "生成模型"):
                self.desk.mutate(path, {"day": DAY, "id": event["id"], "generator": "不存在的模型"})
        self.engine.answer.assert_not_called()
        self.read.assert_not_called()
        self.assertEqual(self.desk.view(DAY)["events"], [event])
