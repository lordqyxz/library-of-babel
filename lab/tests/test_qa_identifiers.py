import unittest

from lab import qa_service as service


class IdentifierTests(unittest.TestCase):
    def test_exact_mixed_case_identifier(self):
        token = 'SOLARA-VNx'
        key = 'id:solara-vnx'
        self.assertIn(key, service._terms('Mission ' + token + ' returned.'))
        self.assertIn(key, service._terms('(' + token + ')'))
        self.assertIn(key, service._terms('探测器' + token + '返回'))
        self.assertIn('id:alpha-foldx', service._terms('Alpha-FoldX'))
        for text in ('SOLARA-VNy', 'SOLARA-VNx-Next', 'XSOLARA-VNx',
                     'SOLARA-VNx2', 'pre-SOLARA-VNx'):
            self.assertNotIn(key, service._terms(text))

    def test_common_adjectives_and_pure_abbreviations_are_ignored(self):
        for text in ('state-of-the-art', 'high-quality', 'High-Quality',
                     'NASA-ESA', 'USA-UK', 'ABC-De', 'SOLARA-VN'):
            self.assertNotIn('id:' + text.casefold(), service._terms(text))

    def test_existing_numbered_identifier_remains(self):
        self.assertIn('id:probe-42', service._terms('The PROBE-42 mission.'))


if __name__ == '__main__':
    unittest.main()
