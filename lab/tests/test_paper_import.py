"""PDF text normalization is limited to extracted invalid control characters."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from lab.importer import read_pages
from lab.knowledge import KnowledgeStore


class PaperImportTests(unittest.TestCase):
    def test_pdf_controls_are_replaced_and_valid_layout_survives_storage(self):
        page = SimpleNamespace(extract_text=lambda: "方程\x00x\x02+\x0by\x0c=\x1f2\x7f。\n下一行\t内容。")
        reader = SimpleNamespace(is_encrypted=False, pages=[page])
        fake_pypdf = SimpleNamespace(PdfReader=lambda *args, **kwargs: reader)
        with patch.dict(sys.modules, {"pypdf": fake_pypdf}):
            pages = read_pages("paper.pdf", b"%PDF-1.7 synthetic")
        self.assertEqual(pages, [(1, "方程 x + y = 2 。\n下一行\t内容。")])
        with TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / "temporary.sqlite3")
            saved = store.create(kind="file", title="合成论文", tags=[], pages=pages)
            self.assertEqual(saved["pages"][0]["text"], pages[0][1])

    def test_plain_text_invalid_control_remains_rejected(self):
        with self.assertRaisesRegex(ValueError, "二进制"):
            read_pages("note.txt", b"ordinary\x02text")


if __name__ == "__main__":
    unittest.main()
