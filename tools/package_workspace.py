"""Create the explicitly scoped, reproducible 拾页 distribution archive."""

from __future__ import annotations

import hashlib
import re
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "拾页-个人知识工作台-v1.1.zip"
REQUIRED = (
    "README.md", "start.ps1", "requirements.txt", ".gitignore", "news.md",
    "frontend/components.json", "frontend/index.html", "frontend/package.json",
    "frontend/package-lock.json", "frontend/SHADCN-LICENSE.md", "frontend/tsconfig.json",
    "frontend/vite.config.ts", "tools/package_workspace.py", "tools/check_workspace.py",
    "tools/check_compare.py", "tools/evaluate_compare.py", "tools/check_topics.py", "docs/研究对照实验.md",
    "tools/evaluate_topics.py", "docs/长期专题实测.md", "docs/专题-物理AI.png",
    "tools/evaluate_documents.py", "tools/evaluate_transfer.py", "tools/check_concepts.py",
    "tools/evaluate_blind.py", "docs/检索盲测.md", "docs/fixtures/holdout.json",
    "docs/fixtures/reserve.json", "docs/fixtures/natural.json", "docs/fixtures/retrieval-results.tsv",
    "tools/check_stream.py", "tools/stream_ui.py", "tools/evaluate_stream.py", "docs/两入口实测.md",
    "tools/check_qa.py", "tools/evaluate_qa.py", "docs/可信问答实测.md", "docs/fixtures/qa-p0.json",
    "tools/evaluate_qa_change.py", "docs/跨来源问答盲测.md", "docs/fixtures/qa-change.json",
    "docs/主动研究实测.md",
    "tools/check_trace.py", "tools/evaluate_trace.py", "tools/demo_papers.py", "tools/benchmark_embedded.py",
    "tools/compress_walkthroughs.py", "tools/check_tracking.py",
    "tools/compare_open.py", "tools/audit_open.py", "tools/open_research.py", "tools/render_open.py", "tools/check_domain_study.py", "tools/check_paper_status.py",
    "docs/开放研究实测.md", "deep-runtime/loop.py", "deep-runtime/test_loop.py",
    "deep-runtime/requirements.in", "deep-runtime/requirements.lock",
    "tools/compare_loops.py", "tools/loop_browser.py", "tools/loop_ingest.py",
    "tools/benchmark_loop_overhead.py", "tools/render_loop_results.py", "docs/内核与追踪实测.md",
    *(f"{sdk}-runtime/{name}" for sdk in ("pi", "dsh")
      for name in ("package.json", "package-lock.json", "bridge.mjs", "loop.mjs", "loop.test.mjs", "open.mjs", "open.test.mjs")),
    "docs/自动脉络盲测.md", "docs/Agent架构.svg", "docs/知识底座与问答.md", "docs/嵌入式数据库评估.md",
    "docs/fixtures/trace-a.json", "docs/fixtures/trace-b.json",
    "examples/papers/manifest.json", "examples/papers/README.md",
    "examples/papers/2025-10-22-visuo-tactile-assembly.pdf",
    "examples/papers/2026-01-12-learning-from-demonstrations.pdf",
    "examples/papers/2026-12-08-sim-to-real-compliance.pdf",
    "tools/check_minimal.py", "tools/replay_minimal.py", "docs/极简版实测.md",
    "tools/check_review.py", "tools/evaluate_review.py", "docs/主动复核盲测.md",
    "docs/fixtures/review-a.json", "docs/fixtures/review-b.json",
    "docs/fixtures/review-c.json", "docs/fixtures/review-results.json",
    "tools/check_semantic.py", "tools/evaluate_semantic.py",
    "docs/语义复核盲测.md", "docs/语义复核实测.html",
    "tools/check_paper_review.py", "tools/check_saved_settings.py", "tools/evaluate_papers.py",
    "docs/全文预测盲测.md", "docs/全文预测实测.html", "docs/fixtures/papers-g-isolated.json",
    *(f"docs/fixtures/papers-{batch}{suffix}.json" for batch in "gh" for suffix in ("", "-results")),
    *(f"docs/fixtures/review-{batch}.json" for batch in "def"),
    *(f"docs/fixtures/semantic-{batch}-results.json" for batch in "def"),
    "tools/replay_memory.py", "docs/研究记忆与概念沿革.md", "docs/异构文档实测.md", "docs/跨领域自然提问.md",
    "docs/专题-具身智能.png", "docs/专题-检索分歧.png",
    "docs/产品与架构.md", "docs/作业要求.md", "docs/具身智能检索实验.md",
    "docs/检索对照实验.md", "docs/新闻场景实验.md",
    "docs/print_report.py", "docs/前沿动态.png", "docs/新闻排名.png", "docs/主动浏览.png",
    "docs/模型设置.png", "docs/研究日报.png", "docs/浏览核查.png",
    "lab/workspace_static/index.html",
    "lab/workspace_static/mark.svg", "lab/workspace_static/cover.png",
    "frontend/src/main.tsx", "lab/server.py", "lab/workspace.py",
)
TREES = {
    "frontend/src": {".ts", ".tsx", ".css", ".svg", ".png", ".jpg", ".jpeg", ".webp"},
    "frontend/public": {".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico"},
    "lab/workspace_static": {".html", ".js", ".css", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico"},
}
TEXT_EXTENSIONS = {".py", ".md", ".txt", ".ps1", ".json", ".html", ".ts", ".tsx", ".js", ".mjs", ".css", ".svg"}
SECRET = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}")


def fail(message: str) -> None:
    raise ValueError(message)


def validate_path(path: Path) -> str:
    relative = path.relative_to(ROOT)
    for part in (ROOT, *(ROOT / Path(*relative.parts[:i]) for i in range(1, len(relative.parts) + 1))):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            fail(f"拒绝链接或目录联接：{relative.as_posix()}")
    if not path.is_file():
        fail(f"缺少必需文件：{relative.as_posix()}")
    return relative.as_posix()


def collect() -> dict[str, bytes]:
    paths = {ROOT / name for name in REQUIRED}
    for pattern in ("lab/*.py", "lab/tests/*.py"):
        found = list(ROOT.glob(pattern))
        if not found:
            fail(f"缺少必需文件组：{pattern}")
        paths.update(found)
    paths.update(ROOT.glob("docs/工作台*.png"))
    for name, extensions in TREES.items():
        base = ROOT / name
        if not base.is_dir() or base.is_symlink():
            fail(f"缺少目录或目录为链接：{name}")
        found = list(base.rglob("*"))
        if not any(p.is_file() for p in found):
            fail(f"目录为空：{name}")
        for path in found:
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                fail(f"拒绝链接或目录联接：{path.relative_to(ROOT).as_posix()}")
            if path.is_file():
                if path.name.startswith(".") or path.suffix.lower() not in extensions:
                    fail(f"发现未允许的文件，请检查是否含个人配置：{path.relative_to(ROOT).as_posix()}")
                paths.add(path)
    files = {}
    for path in sorted(paths):
        name = validate_path(path)
        data = path.read_bytes()
        if not data:
            fail(f"文件为空：{name}")
        if (path.suffix.lower() in TEXT_EXTENSIONS or path.name == ".gitignore") and SECRET.search(data):
            fail(f"文件可能含密钥，请检查：{name}")
        files[name] = data
    check_static(files)
    return files


def check_static(files: dict[str, bytes]) -> None:
    try:
        index = files["lab/workspace_static/index.html"].decode("utf-8")
    except UnicodeDecodeError:
        fail("前端首页不是有效的 UTF-8。")
    refs = re.findall(r'''(?:src|href)\s*=\s*["'](/[^"']+)["']''', index)
    assets = [ref for ref in refs if ref.startswith("/assets/")]
    if not any(ref.endswith(".js") for ref in assets) or not any(ref.endswith(".css") for ref in assets):
        fail("前端首页缺少构建后的脚本或样式。")
    for ref in refs:
        if ".." in ref.split("/") or "lab/workspace_static" + ref not in files:
            fail(f"前端首页引用的文件缺失或路径无效：{ref}")


def main() -> None:
    files = collect()
    # Fixed ordering, timestamp and permissions make identical inputs byte-for-byte reproducible.
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(dir=ROOT, prefix=".workspace-package-", suffix=".tmp", delete=False) as temp:
            temp_name = Path(temp.name)
        with ZipFile(temp_name, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in sorted(files.items()):
                info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = ZIP_DEFLATED
                archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(temp_name) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != set(files):
                fail("压缩包结构或 CRC 校验失败。")
            for name, data in files.items():
                if hashlib.sha256(archive.read(name)).digest() != hashlib.sha256(data).digest():
                    fail(f"压缩包内容校验失败：{name}")
        temp_name.replace(OUTPUT)
        print(f"已生成 {OUTPUT}（{len(files)} 个文件）")
    finally:
        if temp_name is not None:
            temp_name.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        print(f"打包失败：{exc}", file=sys.stderr)
        sys.exit(1)
