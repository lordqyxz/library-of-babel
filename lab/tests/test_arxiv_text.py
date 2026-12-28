"""Read-only arXiv article extraction, source binding and citation integrity."""

import unittest
from unittest.mock import patch

from lab import arxiv_text
from lab.domain_study import Reader, _ground
from lab.study_comparison import baseline

IDENTIFIER = "2401.00001v2"
URL = "https://arxiv.org/abs/" + IDENTIFIER


def article(body, version=IDENTIFIER):
    return (
        '<html><div id="watermark-tr">arXiv:' + version + " [cs.RO] 1 Jan 2024</div>"
        '<article class="ltx_document ltx_pruned_first">' + body + "</article></html>"
    ).encode()


BODY = """
<div class="ltx_abstract"><p id="abstract1.1" class="ltx_p">Abstract only.</p></div>
<section id="S2"><div id="S2.p1" class="ltx_para">
<p class="ltx_p" id="S2.p1.1">The <em>complete</em> trial counted every failed attempt.</p></div>
<figure id="S2.F2" class="ltx_figure"><img alt="ignored">
<figcaption class="ltx_caption">Figure 2. Full sequence after the first failure.</figcaption></figure>
<figure id="S2.T3" class="ltx_table"><figcaption>Table 3. Trials by site.</figcaption>
<table><tr><th>Site</th><th>Attempts</th></tr><tr><td>Factory</td><td>12</td></tr></table></figure>
</section><section class="ltx_bibliography"><p class="ltx_p" id="bib.2">References only.</p></section>
"""


class ArticleTests(unittest.TestCase):
    def test_literal_paragraphs_captions_and_whole_tables(self):
        results = dict(arxiv_text.parse(article(BODY), IDENTIFIER))
        self.assertEqual(set(results), {"S2.p1.1", "S2.F2", "S2.T3"})
        self.assertEqual(results["S2.p1.1"], "The complete trial counted every failed attempt.")
        self.assertIn("Full sequence", results["S2.F2"])
        table = results["S2.T3"]
        self.assertTrue(
            all(term in table for term in ("Trials by site", "Site", "Attempts", "Factory", "12"))
        )
        self.assertNotIn("Factory12", table)
        self.assertLess(table.index("Attempts"), table.index("12"))

    def test_version_and_markup_fail_closed(self):
        for bad in (
            article(BODY, "2401.00001v22"),
            article(BODY, "2401.00001v1"),
            article(BODY, "2401.00002v2"),
            article(BODY).replace(b"watermark-tr", b"other"),
            article(BODY).replace(b"ltx_document", b"untrusted"),
            b"<html>no content</html>",
            article('<p class="ltx_p" id="javascript:go(1)">No anchor</p>'),
        ):
            with self.subTest(bad=bad[:60]), self.assertRaises(ValueError):
                arxiv_text.parse(bad, IDENTIFIER)
        hidden = """
        <p id="evil" class="ltx_p" hidden>Invisible</p>
        <nav><p class="ltx_p" id="nav">Hidden nav</p></nav>
        <p class="ltx_p" id="S1.x">Public <script>untrusted</script><style>hidden</style>
        <span aria-hidden="true">hidden</span>word.</p>"""
        text = arxiv_text.parse(article(hidden), IDENTIFIER)
        # Omitting text must never make the two sides a continuous quote.
        self.assertEqual(text, [("S1.x", "Public"), ("S1.x", "word.")])
        self.assertEqual(arxiv_text.search(text, "Public word"), [])

    def test_read_only_by_catalog_id_and_version(self):
        reader = Reader({})
        reader.library.catalog["S1"] = dict(
            title="A trial", url=URL, published="2024-01-01", text="Abstract.", provider="arXiv"
        )
        reader.library.catalog["S2"] = dict(reader.library.catalog["S1"], url=URL[:-2])
        with patch("lab.open_arxiv._download", return_value=article(BODY)) as fetch:
            for query in ("S3|name", "https://arxiv.org/html/2401.00001v2", "S2|trial", "S1|"):
                self.assertIn("error", reader.execute("read_html", query))
            fetch.assert_not_called()
            self.assertIn("S2.F2", reader.execute("read_html", "S1|failure"))
            self.assertIn("Factory", reader.execute("read_html", "S1|Factory"))
            self.assertIn("complete trial", reader.execute("read_html", "S1|complete trial"))
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.args[0], "https://arxiv.org/html/" + IDENTIFIER)
        source = reader.seen["S1"]
        self.assertEqual(source["quotes"][0]["level"], "网页正文")
        self.assertIsNone(source["quotes"][0]["page"])
        self.assertEqual(source["quotes"][0]["anchor"], "S2.F2")

    def test_identical_text_at_different_anchors_is_not_silently_reassigned(self):
        from lab.native_evidence import select

        text = "An identical line from separate conditions."
        source = dict(
            id="S1",
            title="A trial",
            published="",
            level="网页正文",
            quotes=[dict(page=None, anchor=anchor, excerpt=text) for anchor in ("S1.p1", "S2.p1")],
        )
        source["quotes"] = select(source, "[S1]")
        self.assertEqual(len(source["quotes"]), 2)
        row = dict(section="answer", text="有条件的实验结果。", evidence=[dict(id="S1", quote=text)])
        self.assertFalse(_ground([row], {"S1": source}))

    def test_article_location_survives_both_verification_and_storage(self):
        reader = Reader({})
        reader.library.catalog["S1"] = dict(
            title="Test title", url=URL, provider="arXiv", text="Summary.", published="2024-01-01"
        )
        with patch("lab.open_arxiv._download", return_value=article(BODY)):
            reader.execute("read_html", "S1|failure")
        text = "Full sequence after the first failure."
        rows = [
            dict(
                section="answer",
                text="保留了失败后的完整过程。",
                evidence=[dict(id="S1", page=None, quote=text, anchor="S2.F2")],
            )
        ]
        with (
            patch("lab.domain_study.open_loop.run", return_value="[S1]"),
            patch("lab.domain_study.kernel.record_request"),
            patch("lab.domain_study.paper_integrity.check", return_value=dict(status="matched")),
            patch("lab.domain_study._structured", side_effect=[rows, [0]]) as structured,
        ):
            result = reader.study("完整试验是否保留失败？", object(), "native")
        self.assertEqual(structured.call_args_list[-1].args[2][0]["evidence"][0]["anchor"], "S2.F2")
        quote = result["sources"][0]["quotes"][0]
        self.assertEqual(quote["level"], "网页正文")
        self.assertEqual(quote["anchor"], "S2.F2")
        self.assertEqual(result["sections"]["answer"][0]["citations"][0]["anchor"], "S2.F2")
        self.assertTrue(baseline({**result, "version": 1}))

    def test_anchor_binds_to_receipt_and_prior_version(self):
        text = "Full sequence after the first failure."
        source = dict(
            id="S1",
            title="A trial",
            published="",
            integrity={"status": "unknown"},
            level="网页正文",
            quotes=[dict(page=None, anchor="S2.F2", excerpt=text)],
        )
        evidence = dict(id="S1", quote=text, page=None, anchor="S2.F2")

        def locate(**changes):
            return _ground(
                [
                    dict(
                        section="answer",
                        text="保留了失败后的完整过程。",
                        evidence=[{**evidence, **changes}],
                    )
                ],
                {"S1": source},
            )

        self.assertEqual(locate()[0]["evidence"][0]["anchor"], "S2.F2")
        for data in (dict(anchor="S2.T3"), dict(anchor=1), dict(anchor=[]), dict(page=2)):
            self.assertEqual(locate(**data), [])
        citation = dict(id="S1", page=None, anchor="S2.F2", excerpt=text)
        prior = dict(
            version=1,
            sources=[source],
            sections={"answer": [dict(text="保留了失败后的完整过程。", refs=["S1"], citations=[citation])]},
        )
        self.assertIsNotNone(baseline(prior))
        citation["anchor"] = "S2.T3"
        self.assertIsNone(baseline(prior))


if __name__ == "__main__":
    unittest.main()
