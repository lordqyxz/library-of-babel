"""从内存中的资料提取带原始页码的文本。"""

import re
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
MAX_PDF_BYTES = 40 * 1024 * 1024
MAX_PAGES = 100
MAX_CHARS = 150_000


def check_upload_size(filename: str, size: int) -> None:
    """在接收前和解析前使用同一上限。文件内容仍由对应的解析器验证。"""
    maximum = MAX_PDF_BYTES if Path(filename).suffix.lower() == ".pdf" else MAX_BYTES
    if not 0 < size <= maximum:
        raise ValueError(f"单个文件须非空且不超过 {maximum // (1024 * 1024)} MiB。")


def _read_text(content: bytes) -> list[str]:
    if content.startswith(b"%PDF-") or re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", content):
        raise ValueError("文件含二进制数据，请上传纯文本，或使用正确的 PDF 扩展名。")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("gb18030")
        except UnicodeDecodeError:
            raise ValueError("无法读取文本，请另存为 UTF-8 或 GB18030 编码。") from None
    if text.count("\f") >= MAX_PAGES:
        raise ValueError(f"单份资料不能超过 {MAX_PAGES} 页。")
    return text.split("\f")


def _read_pdf(content: bytes) -> Iterator[str]:
    if not content.startswith(b"%PDF-"):
        raise ValueError("文件不是有效的 PDF，请检查格式。")
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("读取 PDF 需要 pypdf，请安装依赖或改用 TXT 文件。") from None
    try:
        reader = PdfReader(BytesIO(content), strict=True)
        encrypted = reader.is_encrypted
        count = 0 if encrypted else len(reader.pages)
    except Exception:
        raise ValueError("PDF 已损坏或格式不受支持，请重新导出。") from None
    if encrypted:
        raise ValueError("不支持加密 PDF，请先移除密码。")
    if count > MAX_PAGES:
        raise ValueError(f"单份资料不能超过 {MAX_PAGES} 页。")
    for index in range(count):
        try:
            text = reader.pages[index].extract_text()
        except Exception:
            raise ValueError(f"PDF 第 {index + 1} 页读取失败，请重新导出。") from None
        # PDF text extraction may produce control characters from font mappings.
        # Keep layout whitespace, but replace characters the knowledge store rejects.
        yield re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]", " ", text or "")


def read_pages(filename: str, content: bytes) -> list[tuple[int, str]]:
    """提取非空页，页码从 1 开始。输入无法识别或超限时抛出 ValueError。"""
    if not isinstance(filename, str) or not isinstance(content, bytes) or not content:
        raise ValueError("文件为空或上传数据无效，请重新选择。")
    check_upload_size(filename, len(content))
    suffix = Path(filename).suffix.lower()
    if suffix not in {".md", ".txt", ".pdf"}:
        raise ValueError("仅支持 PDF、TXT 和 Markdown（.md）文件。")
    pdf = suffix == ".pdf"
    texts = _read_pdf(content) if pdf else _read_text(content)
    pages = []
    total = 0
    for number, text in enumerate(texts, 1):
        total += len(text)
        if total > MAX_CHARS:
            raise ValueError("单份资料不能超过 15 万字符，请拆分后导入。")
        if clean := text.strip():
            pages.append((number, clean))
    if not pages:
        if pdf:
            raise ValueError("PDF 没有可提取的文字。如为扫描件，请先进行 OCR 识别。")
        raise ValueError("文件中没有可读取的文字。")
    return pages
