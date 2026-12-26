"""从本地 HTML 生成 A4 报告，检查截图与页脚位置。需 Playwright 与 Edge。"""
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    source = Path(__file__).with_name("实验报告.html").resolve()
    target = source.parents[1] / "output" / "pdf" / "拾页-实验报告.pdf"
    target.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        page.emulate_media(media="print")
        page.goto(source.as_uri())
        page.evaluate("document.fonts.ready")
        assert page.evaluate("Array.from(document.images).every(i => i.naturalWidth > 0)")
        gaps = page.locator("section").evaluate_all("""pages => pages.map(p => {
          const footer = p.querySelector('footer')
          return Math.round(footer.getBoundingClientRect().top -
                footer.previousElementSibling.getBoundingClientRect().bottom)
        })""")
        print("页脚余量", gaps)
        page.pdf(path=target, prefer_css_page_size=True, print_background=True)
        browser.close()
    from pypdf import PdfReader
    pages = PdfReader(target).pages
    print("页数", len(pages), "每页文本长度", [len(p.extract_text()) for p in pages])
    if min(gaps) < 5 or len(pages) != 5:
        raise SystemExit("请调整版面。")


if __name__ == "__main__":
    main()
