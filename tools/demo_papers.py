"""Start the isolated, persistent open-papers demonstration library."""
import argparse
import hashlib
import json
import re
import sys
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lab.credential_store import windows_store
from lab.importer import read_pages
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server

EXAMPLES = ROOT / 'examples' / 'papers'
DEMO = ROOT / 'tmp' / 'open-papers-demo'
_DOI = re.compile(r'^10\.\d{4,9}/\S+$', re.I)


def _manifest(folder):
    folder = Path(folder).resolve()
    try:
        entries = json.loads((folder / 'manifest.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise ValueError('无法读取示例清单，请检查 manifest.json。') from error
    if not isinstance(entries, list):
        raise ValueError('示例清单必须是数组。')
    result, seen = [], set()
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError('示例清单条目无效。')
        filename, doi = row.get('file'), row.get('doi')
        title, published, digest = row.get('title'), row.get('published'), row.get('sha256')
        authors, count = row.get('authors'), row.get('pages')
        if (not isinstance(filename, str) or not filename or '/' in filename or '\\' in filename
                or Path(filename).name != filename or Path(filename).suffix.lower() != '.pdf'
                or not isinstance(title, str) or not title.strip()
                or not isinstance(doi, str) or not _DOI.fullmatch(doi)
                or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', digest)
                or type(count) is not int or not 1 <= count <= 100
                or not isinstance(authors, list) or not all(isinstance(a, str) and a.strip() for a in authors)):
            raise ValueError('示例清单字段无效。')
        try:
            if not isinstance(published, str) or date.fromisoformat(published).isoformat() != published:
                raise ValueError
        except ValueError:
            raise ValueError('示例发表日期无效。') from None
        normalized = doi.casefold()
        if normalized in seen:
            raise ValueError('示例清单 DOI 重复。')
        seen.add(normalized)
        path = (folder / filename).resolve()
        if path.parent != folder:
            raise ValueError('示例文件必须位于清单目录。')
        result.append((row, path))
    return result


def seed(workspace, folder=EXAMPLES):
    """Import missing manifest DOIs; archived or edited examples remain untouched."""
    entries = _manifest(folder)
    existing = workspace.store.list_items() + workspace.store.list_items(archived=True)
    origins = {item.get('origin', '').casefold() for item in existing}
    # Validate every input before writing, so malformed files can be repaired safely.
    pending = []
    for row, path in entries:
        origin = 'doi:' + row['doi'].casefold()
        if origin in origins:
            continue
        try:
            content = path.read_bytes()
        except OSError as error:
            raise ValueError(f"无法读取示例文件 {row['file']}。") from error
        if hashlib.sha256(content).hexdigest() != row['sha256'].lower():
            raise ValueError(f"示例文件 {row['file']} 的 SHA256 不匹配。")
        pages = read_pages(row['file'], content)
        from pypdf import PdfReader
        try:
            count = len(PdfReader(BytesIO(content), strict=True).pages)
        except Exception:
            raise ValueError(f"无法核对示例文件 {row['file']} 的页数。") from None
        if count != row['pages']:
            raise ValueError(f"示例文件 {row['file']} 的页数不匹配。")
        pending.append((row, origin, pages))
    for row, origin, pages in pending:
        workspace.store.create(kind='file', title=row['title'], pages=pages, tags=[],
                               source=', '.join(row['authors']),
                               url='https://doi.org/' + quote(row['doi'], safe='/'),
                               origin=origin, published=row['published'])
    return len(pending)


def main():
    parser = argparse.ArgumentParser(description='启动隔离的开放论文示例库')
    parser.add_argument('--port', type=int, default=8777)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('端口必须在 0 到 65535 之间。')
    DEMO.mkdir(parents=True, exist_ok=True)
    (DEMO / 'initialized').touch(exist_ok=True)
    with Server(args.port, Library(Ollama(11434), credential_store=windows_store()), folder=DEMO) as server:
        count = seed(server.workspace)
        print(f"示例库已就绪（本次导入 {count} 篇）：http://127.0.0.1:{server.server_port}/#graph", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
