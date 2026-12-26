"""打印工作台课程报告。默认输出最终 PDF；--preview 允许缺少对照截图并输出临时预览。"""
from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright
from pypdf import PdfReader


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true", help="缺图时显示占位提示，不生成最终报告")
    args = parser.parse_args()
    source = Path(__file__).with_name("工作台报告.html").resolve()
    root = source.parent.parent
    screenshot = source.with_name("工作台研究对照.png")
    if not args.preview and not screenshot.is_file():
        raise SystemExit("缺少 docs/工作台研究对照.png，不能生成最终报告。")
    target = (root / "tmp/pdfs/shiye-workspace-preview.pdf" if args.preview
              else root / "output/pdf/拾页-个人研究助手实验报告.pdf")
    target.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        page.emulate_media(media="print")
        page.goto(source.as_uri(), wait_until="load")
        page.evaluate("document.fonts.ready")
        if args.preview and not screenshot.is_file():
            page.locator("body").evaluate("el => el.classList.add('preview')")
        missing = page.locator("img").evaluate_all("""imgs => imgs.filter(i => !i.naturalWidth)
          .map(i => i.getAttribute('src'))""")
        allowed = ["工作台研究对照.png"] if args.preview and not screenshot.is_file() else []
        if missing != allowed:
            raise SystemExit(f"图片未加载：{missing}")
        gaps = page.locator("section").evaluate_all("""sections => sections.map(s => {
          const main = s.querySelector('main').getBoundingClientRect();
          const footer = s.querySelector('footer').getBoundingClientRect();
          return Math.round(footer.top - main.bottom)
        })""")
        print("页脚间距（像素）:", gaps)
        if len(gaps) != 6 or min(gaps) < 8:
            raise SystemExit("正文距页脚过近，请调整版面。")
        page.pdf(path=str(target), prefer_css_page_size=True, print_background=True)
        browser.close()
    reader = PdfReader(target)
    lengths = [len(p.extract_text()) for p in reader.pages]
    print("页数:", len(reader.pages), "每页文字长度:", lengths, "输出:", target)
    if len(reader.pages) != 6 or min(lengths) < 150:
        raise SystemExit("页数或文字提取不符合预期。")


if __name__ == "__main__":
    main()
