import unittest
from unittest.mock import patch
from lab.research_sources import prepare


def item(title, url='', authors=None, institutions=None, text=''):
    return {'title': title, 'url': url, 'text': text, 'authors': authors or [], 'institutions': institutions or []}


class SourceTests(unittest.TestCase):
    def test_arxiv_version_and_title_duplicates(self):
        old = [item('Original', 'https://arxiv.org/abs/2301.12345v1', ['Old Author'], ['Old Institute'])]
        new = [item('Different title', 'https://arxiv.org/pdf/2301.12345v3'), item('Original'), item('New', authors=['Another Author'], institutions=['Different Institute'])]
        a, b, w = prepare(old, new)
        self.assertEqual(len(b), 1)
        self.assertFalse(a[0]['independent'])
        self.assertTrue(b[0]['independent'])

    def test_transitive_group_and_institution_domain(self):
        old = [item('One', 'https://examplecorp.com/a', ['Person A'], ['ExampleCorp Research'])]
        new = [item('Two', authors=['Person B'], institutions=['ExampleCorp Research']), item('Three', authors=['Person B'], institutions=['Other Institute'])]
        a, b, _ = prepare(old, new)
        self.assertTrue(all(x['group'] == a[0]['group'] for x in b))
        self.assertFalse(any(x['independent'] for x in b))

    def test_missing_metadata_warns_and_enrichment_only_opening_public_link(self):
        old = [item('Old', text='https://arxiv.org/abs/2301.12345v2\nprivate text')]
        with patch('lab.research_sources.lookup_metadata', return_value={'10.48550/arxiv.2301.12345': {'authors': ['A Name'], 'institutions': ['A University']}}) as lookup:
            a, b, warnings = prepare(old, [item('New')])
        lookup.assert_called_once_with(['10.48550/arxiv.2301.12345'])
        self.assertEqual(a[0]['authors'], ['A Name'])
        self.assertFalse(b[0]['independent'])
        self.assertTrue(warnings)

    def test_recheck_preprint_before_claiming_independence(self):
        old = [item('Original', 'https://arxiv.org/abs/2301.12345v1')]
        new = [item('Follow-up', authors=['Shared Author'], institutions=['Other Institute']),
               item('Survey', authors=['Different Author'], institutions=['Independent University'])]
        with patch('lab.research_sources.lookup_metadata', return_value={}):
            _, unknown, _ = prepare(old, new)
        self.assertFalse(any(candidate['independent'] for candidate in unknown))
        with patch('lab.research_sources.lookup_metadata', return_value={
                '10.48550/arxiv.2301.12345': {'authors': ['Shared Author']}}):
            original, checked, _ = prepare(old, new)
        self.assertEqual(original[0]['group'], checked[0]['group'])
        self.assertFalse(checked[0]['independent'])
        self.assertTrue(checked[1]['independent'])

    def test_text_links_are_not_sent_when_not_standalone_or_late(self):
        old = [item('Old', text='see https://doi.org/10.1234/test\n' + '\n'.join(['line'] * 8) + '\nhttps://doi.org/10.1234/late')]
        with patch('lab.research_sources.lookup_metadata') as lookup:
            prepare(old, [])
        lookup.assert_not_called()

    def test_platform_is_not_source(self):
        old = [item('One', 'https://arxiv.org/abs/2301.11111', ['Person A'], ['Institute A'])]
        new = [item('Two', 'https://arxiv.org/abs/2301.22222', ['Person B'], ['Institute B'])]
        a, b, _ = prepare(old, new)
        self.assertNotEqual(a[0]['group'], b[0]['group'])
        self.assertTrue(b[0]['independent'])

if __name__ == '__main__':
    unittest.main()
