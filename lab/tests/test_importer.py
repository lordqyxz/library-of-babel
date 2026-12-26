import sys
import unittest
from importlib.util import find_spec
from io import BytesIO
from unittest.mock import patch

from lab.importer import MAX_BYTES, MAX_CHARS, MAX_PAGES, read_pages


class ImportTests(unittest.TestCase):
    def test_text_encodings_and_original_page_numbers(self) -> None:
        for name, encoding in (("讲义.MD", "utf-8-sig"), ("课程.txt", "gb18030")):
            with self.subTest(name=name):
                data = " 第一章 \f\n\t\f第三章\r\n".encode(encoding)
                self.assertEqual(read_pages(name, data), [(1, "第一章"), (3, "第三章")])

    def test_rejected_inputs(self) -> None:
        for name, data, hint in [
            ("empty.md", b"", "为空"),
            ("empty.txt", b" \r\n\t\f", "没有"),
            ("x.zip", b"data", "仅支持"),
            ("x.txt", b"abc\x00", "二进制"),
            ("x.md", b"%PDF-1.5", "二进制"),
            ("x.txt", b"\xff", "编码"),
            ("x.pdf", b"plain text", "无效|有效"),
            ("x.txt", b"x" * (MAX_BYTES + 1), "10 MiB"),
            ("x.txt", b"\f" * MAX_PAGES, "100 页"),
            ("x.txt", b"x" * MAX_CHARS + b"\fy", "15 万"),
        ]:
            with self.subTest(name=name, hint=hint):
                with self.assertRaisesRegex(ValueError, hint):
                    read_pages(name, data)

    def test_limits_are_inclusive(self) -> None:
        text = "文" * MAX_CHARS
        content = "\f" * (MAX_PAGES - 1) + text
        self.assertEqual(read_pages("x.txt", content.encode()), [(MAX_PAGES, text)])

    def test_optional_pdf_dependency(self) -> None:
        with patch.dict(sys.modules, {"pypdf": None}):
            with self.assertRaisesRegex(ValueError, "pypdf"):
                read_pages("x.pdf", b"%PDF-1.4")
            self.assertEqual(read_pages("x.txt", b"Hello"), [(1, "Hello")])


@unittest.skipUnless(find_spec("pypdf"), "未安装 pypdf")
class PdfTests(unittest.TestCase):
    def test_rejected_pdfs(self) -> None:
        from pypdf import PdfWriter

        for count, password, hint in [(1, "", "OCR"), (1, "pw", "加密"), (101, "", "100 页")]:
            with self.subTest(hint=hint):
                writer = PdfWriter()
                for _ in range(count):
                    writer.add_blank_page(width=100, height=100)
                if password:
                    writer.encrypt(password)
                stream = BytesIO()
                writer.write(stream)
                with self.assertRaisesRegex(ValueError, hint):
                    read_pages("x.pdf", stream.getvalue())

    def test_corrupt_pdf(self) -> None:
        with self.assertRaisesRegex(ValueError, "损坏"):
            read_pages("broken.pdf", b"%PDF-1.6\nbad\n%%EOF\n")

    @unittest.skipUnless(find_spec("reportlab"), "未安装 reportlab")
    def test_pdf_with_blank_middle_page(self) -> None:
        from reportlab.pdfgen.canvas import Canvas

        stream = BytesIO()
        canvas = Canvas(stream)
        for line in ("Alpha", "", "Gamma"):
            if line:
                canvas.drawString(20, 20, line)
            canvas.showPage()
        canvas.save()
        self.assertEqual(
            read_pages("notes.PDF", stream.getvalue()), [(1, "Alpha"), (3, "Gamma")]
        )
