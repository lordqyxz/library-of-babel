"""离线单元测试；设置 LAB_LIVE_FEEDS=1 时额外联网验证内置订阅源。"""

import gzip
import os
import ssl
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.client import RemoteDisconnected
from unittest.mock import Mock, patch

from lab import feeds


def rss_item(key: str = "1", title: str = "芯片 &amp; 算力") -> str:
    return f"""<item><title>{title}</title>
        <link>https://example.org/{key}</link>
        <pubDate>Wed, 23 Dec 2026 23:00:01 GMT</pubDate>
        <description><![CDATA[<p>甲&nbsp;乙</p><script>bad()</script>]]></description>
        </item>"""


def rss(*items: str) -> bytes:
    return ("<rss><channel>" + "".join(items) + "</channel></rss>").encode()


def recent_page(start: int, end: int, *, days_ago: int = 0) -> bytes:
    stamp = format_datetime(datetime.now(timezone.utc) - timedelta(days=days_ago))
    return rss(*(rss_item(str(i), f"研究 {i}").replace("Wed, 23 Dec 2026 23:00:01 GMT", stamp)
                 for i in range(start, end)))


class FeedTests(unittest.TestCase):
    def test_qbitai_pagination_deduplicates_and_stops_on_short_page(self):
        with patch.object(feeds, "_download", return_value=recent_page(0, 10)), \
             patch.object(feeds, "_qbitai_page", side_effect=[recent_page(7, 17), recent_page(17, 20)]) as pages:
            result = feeds.fetch_feeds(["qbitai"])
        self.assertEqual(len(result["articles"]), 20)
        self.assertEqual(len({a["url"] for a in result["articles"]}), 20)
        self.assertEqual([call.args[0] for call in pages.call_args_list], [2, 3])
        self.assertEqual(result["errors"], [])

    def test_qbitai_stops_at_40_duplicate_page_and_age(self):
        for payloads, expected, calls in (([recent_page(10, 20), recent_page(20, 30), recent_page(30, 40)], 40, 3),
                                          ([recent_page(0, 10)], 10, 1),
                                          ([recent_page(10, 20, days_ago=31)], 10, 1)):
            with self.subTest(expected=expected), patch.object(feeds, "_download", return_value=recent_page(0, 10)), \
                 patch.object(feeds, "_qbitai_page", side_effect=payloads) as pages:
                result = feeds.fetch_feeds(["qbitai"])
            self.assertEqual(result["counts"]["qbitai"], expected)
            self.assertEqual(pages.call_count, calls)

    def test_qbitai_at_most_five_pages_and_budget(self):
        with patch.object(feeds, "_download", return_value=recent_page(0, 10)), \
             patch.object(feeds, "_qbitai_page", side_effect=[recent_page(i, i + 10) for i in range(1, 5)]) as pages:
            result = feeds.fetch_feeds(["qbitai"])
        self.assertEqual(result["counts"]["qbitai"], 14)
        self.assertEqual([c.args[0] for c in pages.call_args_list], [2, 3, 4, 5])
        with patch.object(feeds, "HTTPSConnection") as connection:
            with self.assertRaises(TimeoutError):
                feeds._qbitai_page(2, 0)
            connection.assert_not_called()

    def test_qbitai_uses_same_inclusive_30_day_window(self):
        for days, expected, calls in ((29, 20, 2), (30, 10, 1)):
            with self.subTest(days=days), patch.object(feeds, "_download", return_value=recent_page(0, 10)), \
                 patch.object(feeds, "_qbitai_page", side_effect=[recent_page(10, 20, days_ago=days),
                                                                  recent_page(10, 20, days_ago=days)]) as pages:
                result = feeds.fetch_feeds(["qbitai"])
            self.assertEqual(result["counts"]["qbitai"], expected)
            self.assertEqual(pages.call_count, calls)

    def test_qbitai_old_pinned_item_does_not_stop_recent_pages(self):
        def mixed(start):
            recent = recent_page(start, start + 9)
            old = recent_page(start + 9, start + 10, days_ago=31)
            return recent.replace(b"</channel></rss>", b"") + old.split(b"<channel>", 1)[1]
        with patch.object(feeds, "_download", return_value=mixed(0)), \
             patch.object(feeds, "_qbitai_page", side_effect=[mixed(10), recent_page(20, 22)]) as pages:
            result = feeds.fetch_feeds(["qbitai"])
        self.assertEqual([c.args[0] for c in pages.call_args_list], [2, 3])
        urls = {row["url"] for row in result["articles"]}
        self.assertIn("https://example.org/21", urls)
        self.assertNotIn("https://example.org/19", urls)
        self.assertEqual(len(urls), 21)

    def test_qbitai_partial_failure_preserves_rows_and_other_feed(self):
        def first(feed):
            return recent_page(0, 10) if feed == "qbitai" else recent_page(50, 51)
        for error in (TimeoutError(), ValueError("HTTP 302"), ssl.SSLCertVerificationError()):
            with self.subTest(error=type(error).__name__), patch.object(feeds, "_download", side_effect=first), \
                 patch.object(feeds, "_qbitai_page", side_effect=[recent_page(10, 20), error]):
                result = feeds.fetch_feeds(["qbitai", "ithome"])
            self.assertEqual(result["counts"], {"qbitai": 20, "ithome": 1})
            self.assertIn("仅部分更新", result["errors"][0]["error"])
        with patch.object(feeds, "_download", return_value=recent_page(0, 10)), \
             patch.object(feeds, "_qbitai_page", return_value=b"<bad"):
            result = feeds.fetch_feeds(["qbitai"])
        self.assertEqual(result["counts"]["qbitai"], 10)
        self.assertIn("格式无法解析", result["errors"][0]["error"])

    def test_qbitai_pagination_fixed_host_and_page_validation(self):
        with patch.object(feeds, "HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read1.side_effect = [recent_page(0, 1), b""]
            feeds._download_once("qbitai", page=3)
            self.assertEqual(conn.call_args.args[0], "www.qbitai.com")
            self.assertEqual(conn.return_value.request.call_args.args[:2], ("GET", "/feed?paged=3"))
            for feed, page in (("bbc", 2), ("qbitai", 1), ("qbitai", 6), ("qbitai", True), ("qbitai", "https://evil")):
                with self.assertRaises(ValueError):
                    feeds._download_once(feed, page=page)
            self.assertEqual(conn.call_count, 1)

    def test_qbitai_short_home_and_other_sources_remain_single_page(self):
        with patch.object(feeds, "_download", return_value=recent_page(0, 9)), \
             patch.object(feeds, "_qbitai_page") as pages:
            result = feeds.fetch_feeds(["qbitai", "bbc"])
        self.assertEqual(result["counts"], {"qbitai": 9, "bbc": 9})
        pages.assert_not_called()
    def test_rss_preserves_dates_and_strips_markup(self) -> None:
        rows = feeds._parse("qbitai", rss(rss_item(), rss_item(), rss_item("2", "领券优惠")))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {
            "feed": "qbitai", "title": "芯片 & 算力", "summary": "甲 乙",
            "published": "2026-12-24T07:00:01+08:00",
            "source": "量子位", "lang": "zh", "url": "https://example.org/1",
        })

    def test_atom_prefers_published_and_alternate(self) -> None:
        xml = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
            <title>Research</title><summary>{'a' * 450}</summary>
            <link href="https://example.org/self" rel="self"/>
            <link href="https://example.org/post" rel="alternate"/>
            <published>2026-12-23T15:00:00-08:00</published>
            <updated>2026-12-25T01:00:00Z</updated>
            </entry></feed>"""
        row, = feeds._parse("openai", xml.encode())
        self.assertEqual(row["url"], "https://example.org/post")
        self.assertEqual(row["published"], "2026-12-24T07:00:00+08:00")
        self.assertEqual(len(row["summary"]), 350)

    def test_research_catalog(self) -> None:
        categories = {item["id"]: item["category"] for item in feeds.SOURCES}
        self.assertEqual(set(categories.values()), {"机器人", "前沿研究", "综合科技", "财经"})
        self.assertEqual(categories["arxiv_ro"], "机器人")
        self.assertEqual(categories["ieee_robotics"], "机器人")
        self.assertEqual(categories["deepmind"], "前沿研究")
        self.assertEqual(len(categories), len(feeds.SOURCES))
        self.assertTrue(all(s["url"].startswith("https://") for s in feeds.SOURCES))

    def test_paper_prefix_removal_and_summary_fallback(self) -> None:
        text = """<description><![CDATA[<img src="x">]]></description>
          <summary>arXiv:2612.00001v2 Announce Type: cross-replace
          Abstract: We compare two robot policies.</summary>"""
        item = rss_item().split("<description>")[0] + text + "</item>"
        row, = feeds._parse("arxiv_ro", rss(item))
        self.assertEqual(row["summary"], "We compare two robot policies.")
        item = rss_item().split("<description>")[0] + "<description /></item>"
        self.assertEqual(feeds._parse("deepmind", rss(item))[0]["summary"], "")

    def test_wordpress_summary_and_chinese_length(self) -> None:
        item = rss_item().split("<description>")[0]
        item += '<content:encoded xmlns:content="urn:example">'
        item += "甲" * 260 + "</content:encoded></item>"
        row, = feeds._parse("nvidia_cn", rss(item))
        self.assertEqual(len(row["summary"]), 200)

    @patch("lab.feeds.HTTPSConnection")
    def test_fixed_query_and_bounded_gzip(self, connection) -> None:
        response = connection.return_value.getresponse.return_value
        response.status = 200
        payload = rss(rss_item())
        response.read1.side_effect = [gzip.compress(payload), b""]
        self.assertEqual(feeds._download("arxiv_ro"), payload)
        request = connection.return_value.request.call_args.args
        self.assertIn("search_query=cat%3Acs.RO", request[1])
        self.assertIn("max_results=30", request[1])
        response.read1.side_effect = [gzip.compress(b"0" * (feeds._MAX_BYTES + 1)), b""]
        with self.assertRaisesRegex(ValueError, "MiB"):
            feeds._download("deepmind")

    def test_unsafe_links_dates_and_declarations(self) -> None:
        links = ["javascript:foo", "file:///news", "http://x:secret@host.com",
                 "https://[bad", "https://host.com:99999", "https://host.com/x y"]
        items = [rss_item().replace("https://example.org/1", link) for link in links]
        items.append(rss_item().replace("23 Dec", "33 Dec"))
        self.assertEqual(feeds._parse("bbc", rss(*items)), [])
        with self.assertRaisesRegex(ValueError, "XML"):
            feeds._parse("bbc", b"<!DOCTYPE rss><rss/>")

    def test_limit_and_repeated_or_unknown_ids(self) -> None:
        data = rss(*(rss_item(str(i)) for i in range(80)))
        with patch.object(feeds, "_download", return_value=data) as get:
            result = feeds.fetch_feeds(["qbitai", "qbitai", "https://evil.example"])
            get.assert_called_once_with("qbitai")
        self.assertEqual(len(result["articles"]), 30)
        self.assertEqual(result["errors"][0]["error"], "未知订阅源")

    def test_network_failures_are_isolated(self) -> None:
        def simulate(feed: str) -> bytes:
            if feed == "openai":
                raise TimeoutError
            return b"<bad" if feed == "bbc" else rss(rss_item())

        with patch.object(feeds, "_download", side_effect=simulate):
            result = feeds.fetch_feeds(["openai", "bbc", "ithome"])
        self.assertEqual(result["counts"], {"openai": 0, "bbc": 0, "ithome": 1})
        self.assertEqual([e["id"] for e in result["errors"]], ["openai", "bbc"])
        self.assertEqual(result["articles"][0]["source"], "IT之家")

    def test_transient_failures_retry_once_with_fresh_connection(self) -> None:
        for error in (TimeoutError(), ConnectionResetError(), RemoteDisconnected()):
            with self.subTest(error=type(error).__name__):
                first, second = Mock(), Mock()
                first.request.side_effect = error
                second.getresponse.return_value.status = 200
                second.getresponse.return_value.read1.side_effect = [rss(rss_item()), b""]
                with patch.object(feeds, "HTTPSConnection", side_effect=[first, second]) as connection:
                    rows, failure = feeds._fetch_one("ithome")
                self.assertEqual(failure, "")
                self.assertEqual(len(rows), 1)
                self.assertEqual(connection.call_count, 2)
                self.assertEqual(connection.call_args_list[0], connection.call_args_list[1])
                self.assertEqual(connection.call_args.kwargs["timeout"], 8)
                first.close.assert_called_once()
                second.close.assert_called_once()

    def test_retry_exhaustion_keeps_error_and_other_source(self) -> None:
        def once(feed):
            if feed == "openai":
                raise TimeoutError()
            return rss(rss_item())
        with patch.object(feeds, "_download_once", side_effect=once) as get:
            result = feeds.fetch_feeds(["openai", "ithome"])
        self.assertEqual(get.call_count, 3)
        self.assertEqual(result["counts"], {"openai": 0, "ithome": 1})
        self.assertEqual(result["errors"], [{"id": "openai", "error": "连接或读取超时"}])
        self.assertEqual(result["articles"][0]["source"], "IT之家")

    def test_read_reset_restarts_download_from_empty(self) -> None:
        first, second = Mock(), Mock()
        first.getresponse.return_value.status = second.getresponse.return_value.status = 200
        first.getresponse.return_value.read1.side_effect = [b"partial", ConnectionResetError()]
        second.getresponse.return_value.read1.side_effect = [rss(rss_item()), b""]
        with patch.object(feeds, "HTTPSConnection", side_effect=[first, second]) as connection:
            result = feeds._download("openai")
        self.assertEqual(result, rss(rss_item()))
        self.assertEqual(connection.call_count, 2)
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_security_status_size_and_parse_errors_are_not_retried(self) -> None:
        for error in (ssl.SSLCertVerificationError("certificate"), ValueError("订阅源返回 HTTP 302"),
                      ValueError("订阅源返回 HTTP 503"), ValueError("订阅源响应超过 2 MiB")):
            with self.subTest(error=repr(error)), patch.object(feeds, "_download_once", side_effect=error) as get:
                _, failure = feeds._fetch_one("openai")
                self.assertTrue(failure)
                get.assert_called_once_with("openai")
        with patch.object(feeds, "_download_once", return_value=b"<bad") as get:
            _, failure = feeds._fetch_one("openai")
            self.assertEqual(failure, "订阅源格式无法解析")
            get.assert_called_once_with("openai")

    @patch("lab.feeds.HTTPSConnection")
    def test_byte_cap_and_no_redirects(self, connection) -> None:
        response = connection.return_value.getresponse.return_value
        response.status = 302
        with self.assertRaisesRegex(ValueError, "302"):
            feeds._download("bbc")
        connection.assert_called_once_with("feeds.bbci.co.uk", timeout=feeds._TIMEOUT)
        response.status = 200
        response.read1.side_effect = lambda size: b"x" * size
        with self.assertRaisesRegex(ValueError, "MiB"):
            feeds._download("bbc")
        self.assertEqual(connection.return_value.close.call_count, 2)

    @patch("lab.feeds._download")
    def test_empty_and_bad_selection_do_not_connect(self, get) -> None:
        self.assertEqual(feeds.fetch_feeds([]), {"articles": [], "counts": {}, "errors": []})
        with self.assertRaises(ValueError):
            feeds.fetch_feeds([{}])
        get.assert_not_called()

    @unittest.skipUnless(os.environ.get("LAB_LIVE_FEEDS") == "1", "仅在手动联网验收时运行")
    def test_public_sources(self) -> None:
        result = feeds.fetch_feeds()
        self.assertFalse(result["errors"], result["errors"])
        for source in feeds.SOURCES:
            self.assertGreater(result["counts"][source["id"]], 0)
        for item in result["articles"]:
            self.assertTrue(item["published"].endswith("+08:00"))
