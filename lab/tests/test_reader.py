"""原文阅读的离线测试。不安装浏览器也可以运行。"""

import unittest
from unittest.mock import Mock

from lab import reader
from lab.feeds import SOURCES

ARTICLE = {
    "feed": "arxiv_ro",
    "title": "Robotics",
    "url": "https://arxiv.org/abs/2612.10001v1",
}


class ReaderTests(unittest.TestCase):
    def test_known_feed_and_article_paths(self) -> None:
        self.assertEqual(set(reader._SITES), {source["id"] for source in SOURCES})
        for feed, url in (
            ("arxiv_ro", "https://arxiv.org:443/abs/2612.10001"),
            ("qbitai", "https://www.qbitai.com/2026/12/123456.html"),
            ("ieee_robotics", "https://spectrum.ieee.org/robot-hands"),
            ("bbc", "https://www.bbc.co.uk/news/articles/c123?at_campaign=rss&at_medium=RSS"),
        ):
            with self.subTest(url=url):
                self.assertTrue(reader.allowed({"feed": feed, "url": url}))

    def test_untrusted_requests_rejected_before_browser_import(self) -> None:
        for obj in (None, {}, ARTICLE["url"], {**ARTICLE, "feed": "manual"},
                    {**ARTICLE, "feed": "archive"}, {**ARTICLE, "feed": "qbitai"}):
            with self.subTest(obj=obj):
                self.assertFalse(reader.allowed(obj))
                with self.assertRaisesRegex(ValueError, "订阅库"):
                    reader.read_article(obj)

    def test_authority_scheme_path_and_port(self) -> None:
        for base in (
            "http://arxiv.org", "https://arxiv.org:8000", "https://arxiv.org:",
            "https://user@arxiv.org", "https://arxiv.org@another.org",
            "https://arxiv.org.evil.test", "https://arxiv.org.", "https://arxiv.org\\@evil.org",
            "https://127.0.0.1", "https://[::1]", "https://localhost", "https://arxiv.\norg",
            "file://arxiv.org", "https://[", "https://arxiv.org/..", "https://arxiv.org/%2E%2E",
        ):
            with self.subTest(base=base):
                self.assertFalse(reader.allowed({**ARTICLE, "url": base + "/abs/2612.10001"}))
        for other in ("/login", "/abs/bad", "/abs/2612.10001?url=https://example.org"):
            self.assertFalse(reader.allowed({**ARTICLE, "url": "https://arxiv.org" + other}))

    def test_public_paragraphs_and_size_bound(self) -> None:
        text = reader._clean(["Abstract:  First\nparagraph.", "Second  paragraph.",
                              "Second  paragraph.", "", "中" * 14000])
        self.assertTrue(text.startswith("First paragraph.\n\nSecond paragraph.\n\n中"))
        self.assertEqual(len(text), 12000)
        with self.assertRaisesRegex(ValueError, "正文"):
            reader._clean(["too short"])

    def test_paywall_and_challenge_never_return_partial_text(self) -> None:
        for message in ("Subscribe to continue reading", "Verify you are human", "请登录后继续阅读"):
            with self.assertRaisesRegex(ValueError, "验证"):
                reader._clean(["public " * 50, message])

    def test_reject_redirect_errors_and_downloads(self) -> None:
        for status, mime, mode in [
            (302, "text/html", ""), (403, "text/html", ""),
            (200, "application/pdf", ""), (200, "text/html", "attachment; filename=x.html"),
        ]:
            context = Mock()
            response = context.request.get.return_value
            response.status = status
            response.headers = {"content-type": mime, "content-disposition": mode}
            with self.assertRaises(ValueError):
                reader._render(context, ARTICLE)
            context.request.get.assert_called_once_with(ARTICLE["url"], timeout=12000, max_redirects=0)
            response.dispose.assert_called_once()
            context.new_page.assert_not_called()

    def test_only_one_navigation_and_no_subresources(self) -> None:
        context = Mock()
        response = context.request.get.return_value
        response.status = 200
        response.headers = {"content-type": "text/html; charset=utf-8"}
        response.body.return_value = b"<html></html>"
        page = context.new_page.return_value
        page.url = ARTICLE["url"]
        page.evaluate.return_value = {"lead": "Robotics", "lines": ["Test paragraph. " * 20]}

        def navigate(url, **kwargs):
            intercept = context.route.call_args.args[1]
            for target, method, kind, frame, ok in [
                ("https://another.org/path", "GET", "document", page.main_frame, False),
                (url, "GET", "document", object(), False),
                (url, "POST", "document", page.main_frame, False),
                (url, "GET", "script", page.main_frame, False),
                (url, "GET", "document", page.main_frame, True),
                (url, "GET", "document", page.main_frame, False),
            ]:
                route = Mock()
                route.request.url = target
                route.request.method = method
                route.request.resource_type = kind
                route.request.frame = frame
                route.request.is_navigation_request.return_value = True
                intercept(route)
                self.assertEqual(route.fulfill.called, ok)
                self.assertEqual(route.abort.called, not ok)
                route.continue_.assert_not_called()

        page.goto.side_effect = navigate
        self.assertIn("Test paragraph.", reader._render(context, ARTICLE))
        self.assertEqual(context.request.get.call_count, 1)
