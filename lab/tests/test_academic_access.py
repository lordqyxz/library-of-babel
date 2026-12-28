"""Offline arXiv timing, version and PDF recovery tests."""

import unittest
from io import BytesIO
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from lab import academic, open_arxiv


class Clock:
    def __init__(self):
        self.now = 100.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Response:
    def __init__(self, data):
        self.data = BytesIO(data)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read1(self, count):
        return self.data.read(count)


class ArxivAccessTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.patches = [
            patch.object(open_arxiv.time, "monotonic", self.clock.monotonic),
            patch.object(open_arxiv.time, "sleep", self.clock.sleep),
            patch.object(open_arxiv, "_next_request", 0.0),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_rate_wait_does_not_consume_download_timeout(self):
        open_arxiv._next_request = 108

        def opening(request, timeout):
            self.assertEqual(self.clock.now, 108)
            self.assertEqual(timeout, 25)
            self.clock.now += 20
            return Response(b"%PDF-test")

        with patch.object(open_arxiv._opener, "open", side_effect=opening):
            self.assertEqual(
                open_arxiv._download("https://arxiv.org/pdf/2401.00001v1", "application/pdf", 100),
                b"%PDF-test",
            )
        self.assertEqual(open_arxiv._next_request, 111)

    def test_queue_and_limit_are_bounded_and_retry_after_respected(self):
        lock = Mock()
        lock.acquire.return_value = False
        with patch.object(open_arxiv, "_lock", lock), self.assertRaisesRegex(RuntimeError, "繁忙"):
            open_arxiv._download("https://arxiv.org/pdf/x", "application/pdf", 100)
        lock.acquire.assert_called_once_with(timeout=30)
        open_arxiv._next_request = 131
        with self.assertRaisesRegex(RuntimeError, "限流"):
            open_arxiv._download("https://arxiv.org/pdf/x", "application/pdf", 100)
        open_arxiv._next_request = 0
        failure = HTTPError("https://arxiv.org/pdf/x", 429, "rate", {"Retry-After": "60"}, BytesIO())
        with (
            patch.object(open_arxiv._opener, "open", side_effect=failure),
            self.assertRaisesRegex(RuntimeError, "429"),
        ):
            open_arxiv._download("https://arxiv.org/pdf/x", "application/pdf", 100)
        self.assertEqual(open_arxiv._next_request, 160)

    def test_size_and_download_deadline(self):
        with patch.object(open_arxiv._opener, "open", return_value=Response(b"abcdef")):
            with self.assertRaisesRegex(RuntimeError, "大小限制"):
                open_arxiv._download("https://arxiv.org/pdf/x", "application/pdf", 5)

        def opening(*args, **kwargs):
            self.clock.now += 26
            return Response(b"x")

        with patch.object(open_arxiv._opener, "open", side_effect=opening):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                open_arxiv._download("https://arxiv.org/pdf/x", "application/pdf", 10)

    def test_first_page_version_mismatch_is_rejected(self):
        url = "https://arxiv.org/abs/2401.00001v2"
        page = Mock()
        reader = Mock(pages=[page] * 30)
        with (
            patch.object(open_arxiv, "_download", return_value=b"%PDF-fake"),
            patch.object(open_arxiv, "PdfReader", return_value=reader),
        ):
            page.extract_text.return_value = "arXiv:2401.00001v1 [cs.AI]"
            with self.assertRaisesRegex(RuntimeError, "版本"):
                open_arxiv.pages(url)
            page.extract_text.return_value = "arXiv:2401.00001v2 [cs.AI]"
            self.assertEqual(len(open_arxiv.pages(url)), 24)
            page.extract_text.return_value = (
                "An earlier paper arXiv:2312.11111v1.\narXiv:2401.00001v2 [cs.AI]"
            )
            self.assertEqual(len(open_arxiv.pages(url)), 24)
            page.extract_text.return_value = "No version stamp"
            self.assertEqual(len(open_arxiv.pages(url)), 24)

    def test_pdf_failure_backoff_and_recovery_per_version(self):
        clock = self.clock
        fetch = Mock(side_effect=[RuntimeError("failed"), ["page one", "page two"], ["other version"]])
        client = academic.Academic(fetch=fetch)
        for key, version in (("S1", 1), ("S2", 1), ("S3", 2)):
            client.catalog[key] = {
                "url": f"https://arxiv.org/abs/2401.00001v{version}",
                "provider": "arXiv",
                "text": "abstract",
                "title": "Paper",
                "published": "",
            }
        self.assertIn("摘要", client.pdf("S1", "1")["error"])
        self.assertIn("摘要", client.pdf("S2", "search")["error"])
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(client.action("read_source", "S1")["text"], "abstract")
        self.assertEqual(client.pdf("S3", "1")["text"], "page one")
        clock.now += 61
        self.assertEqual(client.pdf("S1", "1")["text"], "other version")
        self.assertEqual(client.pdf("S1", "other")["matches"][0]["page"], 1)
        self.assertEqual(fetch.call_count, 3)

    def test_titles_validate_phrase_and_filter_abstract_only_matches(self):
        feed = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><id>http://arxiv.org/abs/2401.00001v2</id><title>A Model-2 Study</title>
            <summary>Original abstract one.</summary><published>2024-01-01T00:00:00Z</published></entry>
          <entry><id>http://arxiv.org/abs/2401.00002v1</id><title>Other topic</title>
            <summary>Model-2 occurs only in this abstract.</summary><published>2024-01-02T00:00:00Z</published></entry>
        </feed>"""
        with patch.object(open_arxiv, "_download", return_value=feed) as download:
            result = open_arxiv.titles("model 2")
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["url"], "https://arxiv.org/abs/2401.00001v2")
            self.assertEqual(result[0]["text"], "Original abstract one.")
            self.assertEqual(
                parse_qs(urlsplit(download.call_args.args[0]).query)["search_query"], ['ti:"model 2"']
            )
            self.assertEqual(open_arxiv.titles("model-2")[0]["title"], "A Model-2 Study")
            self.assertEqual(open_arxiv.titles("unrelated phrase"), [])
        for bad in (
            "",
            '"model"',
            "ti:model",
            "model OR other",
            "https://example.org",
            "model*",
            "model\nAND other",
            "x" * 121,
        ):
            with self.subTest(bad=bad), patch.object(open_arxiv, "_download") as download:
                with self.assertRaises(ValueError):
                    open_arxiv.titles(bad)
                download.assert_not_called()

    def test_titles_reuses_source_id_and_reads_original_abstract(self):
        item = dict(
            url="https://arxiv.org/abs/2401.00001v2",
            title="Model-2 Study",
            text="Original abstract.",
            published="2024-01-01",
            provider="arXiv",
        )
        with patch.object(academic, "sources", return_value=[item]) as search:
            client = academic.Academic()
            self.assertEqual(client.action("preprints", "model")["results"][0]["id"], "S1")
            self.assertEqual(client.action("titles", "model-2")["results"][0]["id"], "S1")
            self.assertEqual(client.action("read_source", "S1")["text"], "Original abstract.")
            self.assertEqual(search.call_args_list[-1].args, ("titles", "model-2"))
        self.assertIn("titles", academic.SEARCH)
        self.assertIn("titles", [tool["name"] for tool in academic.TOOLS])
        with patch.object(open_arxiv, "titles", return_value=[item]) as titles:
            self.assertEqual(academic.sources("titles", "model-2"), [item])
            titles.assert_called_once_with("model-2")

    def test_outer_reader_rejects_private_query_before_title_search(self):
        from lab.domain_study import Reader

        reader = Reader({})
        with patch.object(reader.library, "action") as action:
            result = reader.execute("titles", "private@example.org")
            self.assertIn("error", result)
            action.assert_not_called()


if __name__ == "__main__":
    unittest.main()
