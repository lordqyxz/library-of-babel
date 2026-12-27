"""Offline MIT News parsing and request-boundary checks."""

from email.message import Message
from io import BytesIO
import unittest
from unittest.mock import patch

from lab import open_news


def _item(href, day="2025-02-03"):
    return f"""<article class="search-result-item">
      <a class="search-result-item--title--link" href="{href}"><span>A &amp; B</span> </span></a>
      <div class="search-result-item--dek"><span>At <b>12.3</b>%.</span></div>
      <div><time datetime="{day}T15:00:00Z">Date</time></div>
    </article>"""


def _response(data, mime="text/html"):
    page = BytesIO(data)
    page.status = 200
    page.headers = Message()
    page.headers["Content-Type"] = mime
    return page


class NewsTests(unittest.TestCase):
    def test_search_uses_one_encoded_keyword_and_filters_links(self):
        html = _item("//elsewhere.test/2025/one") + _item("/2025/bad?x=1")
        html += _item("/2025/one") + _item("https://news.mit.edu/2025/one")
        html += "".join(_item(f"/2025/n-{i}", "2025-02-30") for i in range(10))
        with patch.object(open_news._OPENER, "open", return_value=_response(html.encode())) as get:
            rows = open_news.search("A&B #1")
        request = get.call_args.args[0]
        self.assertEqual(request.full_url, "https://news.mit.edu/search?keyword=A%26B+%231")
        self.assertEqual(get.call_args.kwargs, {"timeout": 7})
        self.assertEqual(len(rows), 8)
        self.assertEqual(len({r["url"] for r in rows}), 8)
        self.assertEqual(rows[0], {
            "provider": "MIT News", "url": "https://news.mit.edu/2025/one",
            "title": "A & B", "text": "At 12.3%.", "published": "2025-02-03",
        })
        self.assertEqual(rows[1]["published"], "")
        self.assertEqual(rows[-1]["url"], "https://news.mit.edu/2025/n-6")

    def test_body_retains_inline_numbers_lists_and_paragraphs(self):
        html = """<p>Outside</p><div itemprop="articleBody"><div>
          <p>At <strong>1,000</strong>&nbsp;Hz,<br>4.2% &amp; <a>8%</a>.</p>
          <aside><p>Hidden</p></aside><p hidden>Hidden</p><script>invisible()</script>
          <h3>Details</h3><ul><li><em>A</em> result</li><li><p>B</p></li></ul>
          <p>End<span aria-hidden="true">icon</span>.</p>
        </div></div><p>Share</p>"""
        with patch.object(open_news, "_html", return_value=html):
            text = open_news.read("https://news.mit.edu/2025/one")
        self.assertEqual(text, "At 1,000 Hz, 4.2% & 8%.\n\nDetails\n\nA result\n\nB\n\nEnd.")

    def test_input_rejected_before_network(self):
        with patch.object(open_news._OPENER, "open") as get:
            for path in ("http://news.mit.edu/2025/a", "https://other.test/2025/a",
                         "https://news.mit.edu@other.test/2025/a", "https://news.mit.edu/2025/../a",
                         "https://news.mit.edu/2025/a#b", "https://news.mit.edu/2025/a%2fb",
                         "https://news.mit.edu/２０２５/a", "https://news.mit.edu/2025/" + "a" * 256):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    open_news.read(path)
            for query in (" ", "a" * 129):
                with self.assertRaises(ValueError):
                    open_news.search(query)
            get.assert_not_called()

    def test_no_redirect_no_oversized_or_incomplete_body(self):
        handler = open_news._NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "https://other.test"))
        for response in (_response(b" " * (open_news._MAX_BYTES + 1)), _response(b"{}", "application/json"),
                         _response(b"<p>Only navigation</p>"), _response(b'<div itemprop="articleBody"><p>Cut</p>')):
            with patch.object(open_news._OPENER, "open", return_value=response), self.assertRaises(ValueError):
                open_news.read("https://news.mit.edu/2025/one")

    def test_failed_request_does_not_poison_next_search(self):
        with patch.object(open_news._OPENER, "open", side_effect=[TimeoutError(), _response(b"<main></main>")]):
            with self.assertRaises(ValueError):
                open_news.search("first")
            self.assertEqual(open_news.search("second"), [])
