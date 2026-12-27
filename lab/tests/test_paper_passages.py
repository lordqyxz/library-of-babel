"""Synthetic full-document selection tests with exact source checks."""
import unittest

from lab.paper_passages import MAX_PASSAGE, MAX_TOTAL, select


class PassageTests(unittest.TestCase):
    def item(self, texts):
        return {'pages': [{'page': i + 1, 'text': text} for i, text in enumerate(texts)]}

    def test_long_document_covers_tail_and_original_pages(self):
        texts = [('abstract background ' * 250)] + [
            ('neutral context ' * 180) + f' Experiment results compared baseline {i} and measured 42%. '
            + ('neutral context ' * 180) for i in range(1, 9)] + [
            ('tail context ' * 90) + 'Results showed the tail observation remained stable.']
        selected = select(self.item(texts))
        self.assertLessEqual(sum(len(row['excerpt']) for row in selected), MAX_TOTAL)
        self.assertTrue(all(0 < len(row['excerpt']) <= MAX_PASSAGE for row in selected))
        self.assertTrue(all(row['excerpt'] in texts[row['page'] - 1] for row in selected))
        self.assertTrue(any(row['page'] == 10 for row in selected))
        self.assertEqual([row['page'] for row in selected], sorted(row['page'] for row in selected))

    def test_query_scoring_handles_wrapped_hyphenated_english(self):
        texts = ['Background. ' * 300, 'Context. ' * 300,
                 'The thermo-\ndynamic material showed measured results. ' + 'Context. ' * 200,
                 'Conclusion. ' * 300]
        selected = select(self.item(texts), 'thermodynamic material')
        self.assertTrue(any('thermo-\ndynamic' in row['excerpt'] for row in selected))
        self.assertTrue(all(row['excerpt'] in texts[row['page'] - 1] for row in selected))

    def test_chinese_and_two_columns_preserve_exact_text(self):
        text = '表一  测量结果\n甲列    乙列\n甲组为 22。\n乙组为 25。\n限制：条件不同。'
        rows = select(self.item([text]), '测量结果')
        self.assertEqual(rows, [{'page': 1, 'excerpt': text}])

    def test_reference_pages_are_skipped_but_appendix_resumes(self):
        pages = ['前言与实验。', '结果与限制。\nReferences\n[1] 引用条目。',
                 '[2] 另一篇引文。', 'Appendix A\n附录实验结果。']
        rows = select(self.item(pages))
        self.assertFalse(any('[1]' in r['excerpt'] or '[2]' in r['excerpt'] for r in rows))
        self.assertTrue(any('附录实验结果' in r['excerpt'] for r in rows))

    def test_empty_and_invalid_inputs(self):
        self.assertEqual(select({'pages': []}), [])
        self.assertEqual(select(self.item(['  \n'])), [])
        for item in (None, {}, {'pages': [{'page': True, 'text': 'a'}]},
                     {'pages': [{'page': 1, 'text': 1}]},
                     {'pages': [{'page': 1, 'text': 'a'}, {'page': 1, 'text': 'b'}]}):
            with self.subTest(item=item), self.assertRaises(ValueError):
                select(item)
        with self.assertRaises(ValueError):
            select(self.item(['text']), None)


if __name__ == '__main__':
    unittest.main()
