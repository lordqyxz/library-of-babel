"""Offline checks, including the public Crossref Retraction Watch example."""

import json
import unittest
from unittest.mock import patch

from lab import paper_integrity as integrity


# https://api.crossref.org/works/10.1021/am300292v
# https://api.crossref.org/works/10.1021/acsami.9b11759
ORIGINAL = "10.1021/am300292v"
NOTICE = "10.1021/acsami.9b11759"
TITLE = ("Flexible and Microporous Chitosan Hydrogel/Nano ZnO Composite Bandages "
         "for Wound Dressing: In Vitro and In Vivo Evaluation")
DOI = "10.1038/nature14539"


def records(doi=DOI, title="Deep learning", retracted=False, **fields):
    crossref = {"message": {"DOI": doi, "title": [title], **fields}}
    alex = {"doi": "https://doi.org/" + doi, "title": title, "type": "article", "is_retracted": retracted}
    return [json.dumps(record).encode() for record in (crossref, alex)]


def entry(identifier="1706.03762v7", comment=""):
    return f"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:a="http://arxiv.org/schemas/atom">
      <entry><id>http://arxiv.org/abs/{identifier}</id>
      <title>Attention Is All You Need</title><a:comment>{comment}</a:comment></entry>
    </feed>""".encode()


class PaperIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.read = self.enterContext(patch.object(integrity, "_read"))
        self.enterContext(patch.object(integrity, "_next_arxiv", 0))
        self.enterContext(patch.object(integrity.time, "sleep"))

    def test_normalization_transmits_only_identifier(self):
        self.read.side_effect = records()
        result = integrity.check("DEEP — Learning!", f"https://dx.doi.org/{DOI.upper()}?token=secret#pdf")
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["registeredTitle"], "Deep learning")
        self.assertEqual(result["links"], [
            "https://api.crossref.org/works/10.1038/nature14539",
            "https://api.openalex.org/works/https://doi.org/10.1038/nature14539?select=doi,title,type,is_retracted",
        ])
        self.assertEqual([c.args[0] for c in self.read.call_args_list], result["links"])

    def test_fabricated_title_requires_manual_review(self):
        self.read.side_effect = records()
        result = integrity.check("Geological History of the Moon and Other Satellites", DOI)
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual(result["registeredTitle"], "Deep learning")
        self.assertNotIn("造假", result["reason"])

    def test_short_translated_or_ambiguous_titles(self):
        for title in ("", "DL", "深度学习与神经网络的发展", "Deep learning for sensing"):
            with self.subTest(title=title):
                self.read.side_effect = records()
                self.assertEqual(integrity.check(title, DOI)["status"], "unknown")

    def test_crossref_real_retraction_and_inverse_notification(self):
        for alex in (False, True):
            self.read.side_effect = records(ORIGINAL, TITLE, alex, **{
                "updated-by": [{"DOI": NOTICE, "type": "retraction", "source": "retraction-watch"}],
            })
            result = integrity.check(TITLE, ORIGINAL)
            self.assertEqual(result["status"], "retracted")
            self.assertIn("https://doi.org/" + NOTICE, result["links"])
        notification = "Retraction of “" + TITLE + "”"
        self.read.side_effect = records(NOTICE, notification, True, **{
            "update-to": [{"DOI": ORIGINAL, "type": "retraction", "source": "retraction-watch"}],
        })
        result = integrity.check(TITLE, NOTICE)
        self.assertEqual(result["status"], "notice")
        self.assertIn("https://doi.org/" + ORIGINAL, result["links"])

    def test_update_to_is_never_read_as_retracted_by(self):
        self.read.side_effect = records(**{"update-to": [{"DOI": ORIGINAL, "type": "retraction"}]})
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "notice")

    def test_openalex_retraction_and_non_boolean(self):
        self.read.side_effect = records(retracted=True)
        result = integrity.check("Deep learning", DOI)
        self.assertEqual(result["status"], "retracted")
        self.assertIn("OpenAlex", result["reason"])
        self.read.side_effect = records(retracted="false")
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "unknown")

    def test_openalex_retraction_survives_missing_title_or_broken_crossref(self):
        for crossref in ({"DOI": DOI}, {"DOI": DOI, "updated-by": None},
                         {"DOI": DOI, "update-to": [{}]}, {}):
            with self.subTest(crossref=crossref):
                self.read.side_effect = [
                    json.dumps({"message": crossref}).encode(),
                    json.dumps({"doi": DOI, "is_retracted": True}).encode(),
                ]
                result = integrity.check("Deep learning", DOI)
                self.assertEqual(result["status"], "retracted")
                self.assertIn("OpenAlex", result["reason"])
        self.read.side_effect = records(retracted=True, **{"updated-by": None})
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "retracted")

    def test_crossref_retraction_survives_unrelated_broken_fields(self):
        crossref = {"DOI": ORIGINAL, "update-to": None,
                    "updated-by": [None, {"DOI": NOTICE, "type": "retraction"}, {}]}
        self.read.side_effect = [json.dumps({"message": crossref}).encode(), TimeoutError()]
        result = integrity.check(TITLE, ORIGINAL)
        self.assertEqual(result["status"], "retracted")
        self.assertIn("Crossref", result["reason"])
        self.assertIn("https://doi.org/" + NOTICE, result["links"])

    def test_notification_direction_without_title(self):
        crossref = {"DOI": NOTICE, "updated-by": None,
                    "update-to": [{"DOI": ORIGINAL, "type": "retraction"}]}
        self.read.side_effect = [
            json.dumps({"message": crossref}).encode(),
            json.dumps({"doi": NOTICE, "is_retracted": True}).encode(),
        ]
        result = integrity.check(TITLE, NOTICE)
        self.assertEqual(result["status"], "notice")
        self.assertIn("https://doi.org/" + ORIGINAL, result["links"])

    def test_reinstatement_requires_review_and_links_to_reinstatement(self):
        for kind in ("reinstated", "reinstatement"):
            with self.subTest(kind=kind):
                self.read.side_effect = records(ORIGINAL, TITLE, True, **{
                    "updated-by": [{"DOI": NOTICE, "type": "retraction"}, {},
                                   {"DOI": DOI, "type": kind}],
                })
                result = integrity.check(TITLE, ORIGINAL)
                self.assertEqual(result["status"], "notice")
                self.assertIn("恢复", result["label"])
                self.assertEqual(result["links"][0], "https://doi.org/" + DOI)

    def test_index_title_conflict_is_isolated_in_both_directions(self):
        for other in ("Geological History of the Moon", "Deep learning 2"):
            for supplied in ("Deep learning", other):
                with self.subTest(other=other, supplied=supplied):
                    self.read.side_effect = [records()[0], records(title=other)[1]]
                    result = integrity.check(supplied, DOI)
                    self.assertEqual(result["status"], "notice")
                    self.assertIn("Crossref", result["reason"])
                    self.assertIn("OpenAlex", result["reason"])
        self.read.side_effect = [records()[0], records(title="DEEP — Learning!")[1]]
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "matched")

    def test_retraction_precedes_index_title_conflict(self):
        self.read.side_effect = [records()[0], records(title="Geological History of the Moon", retracted=True)[1]]
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "retracted")

    def test_correction_is_not_linked_as_evidence_of_retraction(self):
        self.read.side_effect = records(retracted=True, **{
            "updated-by": [{"DOI": NOTICE, "type": "correction"}],
        })
        result = integrity.check("Deep learning", DOI)
        self.assertEqual(result["status"], "retracted")
        self.assertNotIn("https://doi.org/" + NOTICE, result["links"])

    def test_correction_is_notice_and_external_links_are_discarded(self):
        self.read.side_effect = records(**{
            "updated-by": [{"DOI": "https://example.com/untrusted", "type": "correction"}],
            "URL": "https://example.com/untrusted",
        })
        result = integrity.check("Deep learning", DOI)
        self.assertEqual(result["status"], "notice")
        self.assertIn("更正", result["label"])
        self.assertNotIn("example.com", repr(result))

    def test_missing_or_broken_records_downgrade_then_retry(self):
        for raw in (b"{}", b"bad json", b"[]", b'{"message":null}', TimeoutError(), OSError("disconnected")):
            self.read.side_effect = [raw, raw, *records()]
            self.assertEqual(integrity.check("Deep learning", DOI)["status"], "unknown")
            self.assertEqual(integrity.check("Deep learning", DOI)["status"], "matched")

    def test_wrong_doi_cannot_transfer_retraction(self):
        self.read.side_effect = records(ORIGINAL, TITLE, True, **{"updated-by": [{"type": "retraction"}]})
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "unknown")

    def test_malformed_or_incomplete_metadata_cannot_confirm_a_match(self):
        for data in ({"updated-by": [{}]}, {"update-to": "notice"}, {"updated-by": None}):
            self.read.side_effect = records(**data)
            self.assertEqual(integrity.check("Deep learning", DOI)["status"], "unknown")
        self.read.side_effect = [records()[0], TimeoutError()]
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "unknown")
        self.read.side_effect = records(title="RETRACTED: Deep learning")
        self.assertEqual(integrity.check("Deep learning", DOI)["status"], "notice")

    def test_invalid_identifiers_do_not_fetch(self):
        for url in ("", "https://doi.org.evil.org/10.1038/x", "https://doi.org@evil.org/10.1038/x",
                    "https://evil.org/?doi=10.1038/x", "https://arxiv.org:444/abs/1706.03762",
                    "https://doi.org/10.1038/%2e%2e/other", "https://doi.org/10.1038/a%3fkey",
                    "file:///10.1038/x", "10.1038/" + "x" * 201, "http://[bad", "1706.03762v0",
                    "https://doi.org/1706.03762", "arxiv:10.1038/nature14539", "doi:1706.03762"):
            with self.subTest(url=url):
                self.assertEqual(integrity.check("Deep learning", url)["status"], "unknown")
        self.read.assert_not_called()

    def test_arxiv_exact_version_and_pdf(self):
        self.read.return_value = entry()
        result = integrity.check("Attention is all you need", "https://arxiv.org/pdf/1706.03762.pdf")
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["links"], ["https://arxiv.org/abs/1706.03762v7"])
        self.read.assert_called_once_with("https://export.arxiv.org/api/query?id_list=1706.03762")
        self.assertEqual(integrity.check("Some Other Research", "https://arxiv.org/abs/1706.03762v1")["status"], "unknown")
        self.read.assert_called_with("https://export.arxiv.org/api/query?id_list=1706.03762v1")

    def test_arxiv_author_withdrawal_is_a_notice(self):
        self.read.return_value = entry(comment="This paper has been withdrawn by the author")
        result = integrity.check("Attention is all you need", "https://doi.org/10.48550/arXiv.1706.03762")
        self.assertEqual(result["status"], "notice")
        self.assertIn("作者备注", result["reason"])

    def test_verified_arxiv_withdrawal_survives_missing_title(self):
        self.read.return_value = entry(comment="Withdrawn by authors").replace(b"Attention Is All You Need", b"")
        self.assertEqual(integrity.check("Attention is all you need", "1706.03762")["status"], "notice")

    def test_no_wrong_record_or_xml_entity_expansion(self):
        for data in (entry("2201.12345v1"), b"<feed/>", b"not XML", b"<!DOCTYPE feed>" + entry(), TimeoutError()):
            self.read.side_effect = [data]
            self.assertEqual(integrity.check("Attention is all you need", "arXiv:1706.03762")["status"], "unknown")


class TransportTest(unittest.TestCase):
    def test_limited_response_no_redirect(self):
        self.assertIsNone(integrity._NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.org/"))
        with patch.object(integrity, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"x" * (integrity._MAX_BYTES + 1)
            with self.assertRaises(ValueError):
                integrity._read("https://api.crossref.org/works/" + DOI)
            response.read.assert_called_once_with(integrity._MAX_BYTES + 1)
            self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], 4)
            with self.assertRaises(ValueError):
                integrity._read("https://api.crossref.org.evil.org/works/" + DOI)
            opener.return_value.open.assert_called_once()
