"""离线验证文件解析和两个上传入口，不打开网络或真实资料库。"""

import unittest
from importlib.util import find_spec
from io import BytesIO
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

from lab.importer import MAX_BYTES, MAX_PDF_BYTES, check_upload_size, read_pages
from lab.server import Handler


def post(path, size, body=b"", kind="application/pdf"):
    handler = object.__new__(Handler)
    handler.path = path
    handler.headers = {"Host": "127.0.0.1:8766", "X-Lab": "1",
                       "Content-Type": kind, "Content-Length": str(size)}
    workspace = Mock()
    workspace.upload.side_effect = lambda name, data, space: {"pages": read_pages(name, data)}
    handler.server = SimpleNamespace(server_port=8766, lock=Lock(), workspace=workspace, library=Mock())
    handler.rfile = Mock(wraps=BytesIO(body))
    handler._json = Mock()
    handler.do_POST()
    handler._json.assert_called_once()
    data, *status = handler._json.call_args.args
    return (status[0] if status else 200), data, handler.rfile.read


class UploadLimitTests(unittest.TestCase):
    def test_inclusive_byte_limits(self):
        self.assertEqual((MAX_BYTES, MAX_PDF_BYTES), (10 << 20, 40 << 20))
        for name, limit in (("a.PDF", MAX_PDF_BYTES), ("a.MD", MAX_BYTES), ("a.txt", MAX_BYTES)):
            with self.subTest(name=name):
                check_upload_size(name, limit)
                for size in (0, limit + 1):
                    with self.assertRaises(ValueError):
                        check_upload_size(name, size)

    def test_http_limits_are_checked_before_reading(self):
        routes = [("/api/query?name=x.pdf", 65536), ("/api/knowledge/note", 650_000),
                  ("/api/knowledge/update", 650_000)]
        for route in ("/api/import", "/api/knowledge/import"):
            routes.extend([(route + "?name=x%2EPdF", MAX_PDF_BYTES),
                           (route + "?name=x.txt", MAX_BYTES), (route + "?name=x.pdf.md", MAX_BYTES)])
        for route, limit in routes:
            with self.subTest(route=route):
                status, _, read = post(route, limit + 1)
                self.assertEqual(status, 400)
                read.assert_not_called()
                status, data, read = post(route, limit)
                read.assert_called_once_with(limit)
                self.assertEqual(status, 400)
                self.assertIn("没有收到完整", data["error"])

    def test_spoofed_types_are_rejected(self):
        for name, body, hint in (("a.pdf", b"plain text", "有效的 PDF"),
                                 ("a.txt", b"%PDF-1.7", "二进制"),
                                 ("a.md", b"note\x00", "二进制"),
                                 ("a.zip", b"abc", "仅支持")):
            with self.subTest(name=name):
                status, data, _ = post("/api/import?name=" + name, len(body), body)
                self.assertEqual(status, 400)
                self.assertIn(hint, data["error"])
        renamed = b"a" * (MAX_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "有效的 PDF"):
            read_pages("a.pdf", renamed)
        with self.assertRaisesRegex(ValueError, "10 MiB"):
            read_pages("a.md", renamed)

    @unittest.skipUnless(find_spec("pypdf") and find_spec("reportlab"), "需要 pypdf 和 reportlab")
    def test_large_pdf_through_both_routes(self):
        from reportlab.pdfgen.canvas import Canvas

        output = BytesIO()
        canvas = Canvas(output)
        canvas.drawString(20, 20, "Synthetic page")
        canvas.save()
        # 在交叉引用表之后填充允许的空白，保持原始偏移和页面内容不变。
        pdf = output.getvalue()
        offset = pdf.rindex(b"startxref")
        pdf = pdf[:offset] + b" " * (MAX_PDF_BYTES - len(pdf) - 1) + b"\n" + pdf[offset:]
        self.assertEqual(len(pdf), MAX_PDF_BYTES)
        for route in ("/api/import", "/api/knowledge/import"):
            with self.subTest(route=route):
                status, data, _ = post(route + "?name=sample.PDF", len(pdf), pdf, "application/octet-stream")
                self.assertEqual((status, data), (200, {"pages": [(1, "Synthetic page")]}))
