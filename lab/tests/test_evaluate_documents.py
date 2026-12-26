"""Isolation and source-location checks for the synthetic document evaluation."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import evaluate_documents as evaluation


class EvaluateDocumentsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = evaluation.run()

    def test_frozen_scenarios_and_real_local_workflow(self):
        rows = self.result['results']
        self.assertGreaterEqual(len(rows), 15)
        self.assertTrue(all(row['passed'] for row in rows),
                        [(r['case'].key, r['actual']) for r in rows if not r['passed']])
        indexed = {row['case'].key: row for row in rows}
        for key in ('gb18030', 'markdown_table', 'pages', 'long_tail', 'pdf_p1', 'pdf_p3', 'instruction'):
            self.assertTrue(indexed[key]['retrieval'])
        self.assertEqual(indexed['pdf_p3']['case'].page, 3)
        for key in ('duplicate', 'csv', 'json', 'docx', 'xlsx', 'pptx', 'scan', 'corrupt'):
            self.assertIn('知识库未变化', indexed[key]['actual'])
        self.assertNotEqual(indexed['same_old']['item']['id'], indexed['same_new']['item']['id'])

    def test_report_states_boundaries_and_denominators(self):
        text = evaluation.report(self.result)
        self.assertIn('26/26', text)
        self.assertIn('12/12（命中率 100.0%）', text)
        self.assertIn('14/14', text)
        self.assertIn('不能证明模型生成场景免受提示注入', text)
        self.assertIn('不代表未知领域的总体准确率', text)
        self.assertIn('第 3 页', text)

    def test_export_and_report_are_new_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / 'tmp' / 'samples'
            report = root / 'report.md'
            with patch.object(evaluation, 'ROOT', root), patch.object(evaluation, 'run', return_value=self.result):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(evaluation.main(['--export', str(destination), '--report', str(report)]), 0)
                    with self.assertRaises(FileExistsError):
                        evaluation.main(['--report', str(report)])
                    with self.assertRaises(FileExistsError):
                        evaluation.main(['--export', str(destination)])
            self.assertEqual((destination / 'mixed' / 'terrain.txt').read_bytes(),
                             next(c.content for c in evaluation.cases() if c.key == 'mixed'))
            self.assertIn('异构文档离线实测', report.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
