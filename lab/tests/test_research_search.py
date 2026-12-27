import unittest
from unittest.mock import patch
from urllib.error import URLError

from lab import research_search as search


class DiscoveryTests(unittest.TestCase):
    def test_arxiv_fallback_only_strict_doi(self):
        with patch.object(search, "_get_json", side_effect=URLError("offline")), patch.object(search, "_arxiv_authors", return_value=["Jane Doe"]) as fetch:
            result = search.lookup_metadata(["10.48550/arxiv.2401.12345", "10.48550/arxiv.2401.12345v1"])
        fetch.assert_called_once_with("2401.12345")
        self.assertEqual(result["10.48550/arxiv.2401.12345"]["authors"], ["Jane Doe"])

    def test_citation_author_and_bad_openalex_fields(self):
        parser = search._CitationAuthors()
        parser.feed('<meta name="citation_author" content="Doe, Jane">')
        self.assertEqual(parser.authors, ["Jane Doe"])
        rows = [None, {"title": "Valid", "id": "https://openalex.org/W1", "abstract_inverted_index": {"Text": [0]}, "authorships": [None, {"author": [], "institutions": [None]}]}]
        with patch.object(search, "_get_json", return_value={"results": rows}):
            self.assertEqual(len(search._openalex("query")), 1)

    def test_metadata_validates_doi_and_handles_malformed_fields(self):
        data = {"results": [{"doi": "https://doi.org/10.1234/test", "authorships": [None, {"author": {"display_name": "A"}, "institutions": [{"display_name": "University"}, None]}]}, {"doi": "https://doi.org/10.1234/other", "authorships": []}]}
        with patch.object(search, "_get_json", return_value=data) as get:
            result = search.lookup_metadata(["10.1234/test", "https://evil.example/"])
        self.assertEqual(result, {"10.1234/test": {"authors": ["A"], "institutions": ["University"]}})
        self.assertTrue(get.call_args.args[0].startswith("https://api.openalex.org/works?"))
        with patch.object(search, "_get_json", return_value=[]):
            self.assertEqual(search.lookup_metadata(["10.1234/test"]), {})
        with patch.object(search, "_get_json", side_effect=URLError("offline")):
            self.assertEqual(search.lookup_metadata(["10.1234/test"]), {})

    def test_openalex_reconstructs_complete_abstract_and_metadata(self):
        row = {"title": "A paper", "doi": "https://doi.org/10.123/a", "publication_date": "2024-01-02", "abstract_inverted_index": {"Second": [1], "First": [0]}, "authorships": [{"author": {"display_name": "A Person"}, "institutions": [{"display_name": "University"}]}]}
        with patch.object(search, "_get_json", return_value={"results": [row]}):
            result = search._openalex("a phrase")
        self.assertEqual(result[0]["text"], "First Second")
        self.assertEqual(result[0]["authors"], ["A Person"])
        self.assertEqual(result[0]["institutions"], ["University"])
        self.assertEqual(result[0]["query"], "a phrase")
        self.assertEqual(search._abstract({"missing": [1]}), "")

    def test_failure_falls_back_without_disclosing_query(self):
        with patch.object(search, "_openalex", side_effect=URLError("secret")), patch.object(search, "_europe_pmc", return_value=[{"title": "T", "doi": "d"}]):
            result, notices = search.discover(["private phrase"])
        self.assertEqual(len(result), 1)
        self.assertNotIn("private phrase", str(notices))
        self.assertNotIn("secret", str(notices))

    def test_round_robin_deduplicates_and_limits(self):
        def fake(query):
            return ([{"title": "Shared", "doi": "same"}] + [{"title": f"{query} {i}"} for i in range(20)], [])
        with patch.object(search, "_search", side_effect=fake):
            results, _ = search.discover(["a", "b", "c", "d", "ignored"])
        self.assertEqual(len(results), 16)
        self.assertEqual(sum(x["title"] == "Shared" for x in results), 1)
        self.assertTrue(all(any(x["title"].startswith(q + " ") for x in results) for q in "abcd"))

    def test_transient_failure_retries(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size): return b'{"ok": true}'
        with patch.object(search._OPENER, "open", side_effect=[URLError("offline"), Response()]) as call:
            self.assertEqual(search._get_json("https://api.openalex.org/works"), {"ok": True})
            self.assertEqual(call.call_count, 2)

    def test_europe_pmc_extracts_abstract(self):
        data = {"resultList": {"result": [{"title": "Test", "id": "123", "source": "MED", "abstractText": "<p>First <b>second</b>.</p>", "authorList": {"author": [{"fullName": "A Person"}]}, "affiliation": "University"}]}}
        with patch.object(search, "_get_json", return_value=data):
            result = search._europe_pmc("phrase")
        self.assertEqual(result[0]["text"], "First second.")
        self.assertEqual(result[0]["institutions"], ["University"])


if __name__ == "__main__":
    unittest.main()
