"""本地账本、新闻去重与历史时点隔离。"""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lab.ledger import Ledger


ARTICLE = {
    "title": "项目启动", "summary": "首期建设", "source": "公司公告", "lang": "zh",
    "url": "https://example.org/1", "published": "2026-03-31T22:00:00Z",
    "feed": "公告", "thread": "capex", "topic": "投资",
}
FORECAST = {
    "title": "年度投资", "unit": "亿元", "low": 8, "high": 10,
    "issued": "2025-01-10", "due": "2026-01-31", "source": "年初说明会",
}
RESULT = {
    "actual": "10.1", "actual_date": "2026-02-02",
    "actual_source": "核验数据", "actual_url": "https://example.org/actual",
}


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.file = Path(folder) / "data" / "test.sqlite"
        self.db = Ledger(self.file)

    def test_article_deduplication_across_restarts(self) -> None:
        self.assertEqual(self.db.ingest([ARTICLE, ARTICLE]), 1)
        first, = self.db.articles()
        self.assertEqual(first["published"], "2026-04-01T06:00:00+08:00")
        self.assertTrue(first["id"])
        self.assertEqual(first["thread"], "capex")
        db = Ledger(self.file)
        self.assertEqual(db.ingest([
            dict(ARTICLE, title="标题有更新", source="转载"),
            dict(ARTICLE, url="https://example.org/2", published="2026-04-01T11:20"),
        ]), 0)
        self.assertEqual(db.articles(), [first])
        manual = {"title": "项目启动", "source": "公司公告", "published": "2026-03-31"}
        self.assertEqual(db.ingest([manual, dict(manual, source="二次报道"), manual]), 2)
        self.assertEqual(db.articles()[0], first)
        self.assertEqual(db.articles()[1]["url"], "")
        self.db.remove_article(first["id"])
        self.assertEqual(len(db.articles()), 2)
        with self.assertRaises(ValueError):
            db.remove_article(first["id"])

    def test_same_event_from_concurrent_calls(self) -> None:
        with ThreadPoolExecutor(max_workers=5) as pool:
            added = list(pool.map(self.db.ingest, [[ARTICLE]] * 10))
        self.assertEqual(sum(added), 1)
        self.assertEqual(len(self.db.articles()), 1)

    def test_future_results_are_invisible_until_disclosure(self) -> None:
        key = self.db.add_forecast(FORECAST)
        self.db.settle(key, RESULT)
        db = Ledger(self.file)
        self.assertEqual(db.forecasts("2025-01-09"), [])
        for day, status in [("2025-01-10", "跟踪中"), ("2026-01-31", "待核验"),
                            ("2026-02-01", "待核验")]:
            with self.subTest(day=day):
                row, = db.forecasts(day)
                self.assertEqual(row, dict(FORECAST, id=key, url="", status=status, delta=None,
                                           actual=None, actual_date="", actual_source="", actual_url=""))
        row, = db.forecasts("2026-02-02")
        self.assertEqual(row, dict(FORECAST, **RESULT, id=key, url="", status="高于上限",
                                   delta=0.1) | {"actual": 10.1})
        db.remove_forecast(key)
        self.assertEqual(self.db.forecasts("2026-02-02"), [])
        with self.assertRaises(ValueError):
            db.settle(key, RESULT)

    def test_intervals_and_revised_disclosures(self) -> None:
        key = self.db.add_forecast(FORECAST)
        for actual, delta, status in [(7.9, -0.1, "低于下限"), (8, 0, "落在区间"),
                                      (9, 0, "落在区间"), (10, 0, "落在区间"),
                                      (11, 1, "高于上限"), (0, -8, "低于下限")]:
            self.db.settle(key, dict(RESULT, actual=actual))
            row, = self.db.forecasts("2026-02-02")
            self.assertEqual((row["actual"], row["delta"], row["status"]), (actual, delta, status))
        self.db.settle(key, dict(RESULT, actual_date="2026-02-09", actual_source="更正"))
        self.assertEqual(self.db.forecasts("2026-02-08")[0]["actual"], 0)
        self.assertEqual(self.db.forecasts("2026-02-09")[0]["actual_source"], "更正")

    def test_batch_validation_is_atomic(self) -> None:
        for invalid in ({"title": "  "}, {"source": None}, {"lang": "xyz"},
                        {"published": "2025-02-29"}, {"published": "2026-03-15T25:00"},
                        {"url": "javascript:alert(1)"}, {"url": "https://user@host/"},
                        {"url": "http://[bad"}, {"url": "https://host:89999"},
                        {"summary": "字" * 50001}, {"thread": "\x00代码"}):
            with self.assertRaises(ValueError):
                self.db.ingest([ARTICLE, dict(ARTICLE, **invalid)])
        self.assertEqual(self.db.articles(), [])

    def test_forecast_validation(self) -> None:
        for invalid in ({"issued": "20250110"}, {"due": "2024-04-01"}, {"unit": " "},
                        {"url": "file:///foo"}, {"high": 2}, {"low": float("nan")},
                        {"low": True}, {"low": None}, {"high": "1e50000"}, {"high": " "},
                        {"low": "1e-50000"},
                        {"source": []}, {"title": ""}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.db.add_forecast(dict(FORECAST, **invalid))
        key = self.db.add_forecast(FORECAST)
        for invalid in ({"actual": "NaN"}, {"actual": float("inf")}, {"actual": False},
                        {"actual_date": "2025-01-01"}, {"actual_source": ""},
                        {"actual_url": "data:text/html,test"}, {"actual": "10亿元"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.db.settle(key, dict(RESULT, **invalid))
        self.assertIsNone(self.db.forecasts("2026-02-15")[0]["actual"])
        with self.assertRaises(ValueError):
            self.db.forecasts("2026-02-29")
