"""Offline integration: grouped arXiv news, PDF, evidence and focus boundaries."""
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
import json
import sys

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import button, isolated, layout, topic

TITLE = "World Action Models for Robot Control"
PDF = "2612.00001.pdf"
EXCERPT = "合成实验记录：机器人在模拟条件下完成抓取。"
JUDGMENT = "这一合成实验只证明模拟条件下的抓取。"
RSS = ("<rss><channel><item><title>" + TITLE + "</title>"
       "<description>World action models support robot learning in simulated environments.</description>"
       "<link>https://arxiv.org/abs/2612.00001</link><pubDate>" +
       format_datetime(datetime.now(timezone.utc)) + "</pubDate></item></channel></rss>").encode()


def run(browser, width):
    def download(feed):
        assert feed == "arxiv_ro", feed
        return RSS

    with isolated(browser, width=width, feed=download) as (page, base, workspace, _):
        profile = topic(workspace, "physical")["topic"]
        profile["feeds"] = ["arxiv_ro"]
        workspace.post("/api/knowledge/topic/settings", profile)
        profile = topic(workspace, "physical")["topic"]
        workspace.post("/api/knowledge/topic/refresh", {"id": "physical", "revision": profile["revision"]})
        view = topic(workspace, "physical")
        assert any(c["title"] == TITLE for c in view["candidates"])
        pdf = workspace.store.create(kind="file", title=PDF, tags=[], pages=[(1, EXCERPT)], published="2024-01-01")
        workspace.post("/api/knowledge/topic/link", {"id": "physical", "revision": view["topic"]["revision"],
                                                    "item": pdf["id"], "itemRevision": pdf["revision"]})
        view = topic(workspace, "physical")
        workspace.post("/api/knowledge/topic/memory", {"id": "physical", "revision": view["topic"]["revision"],
            "impact": "initial", "statement": JUDGMENT,
            "evidence": [{"id": pdf["id"], "revision": pdf["revision"], "page": 1, "excerpt": EXCERPT}]})
        empty = workspace.post("/api/knowledge/topic/create", {"name": "海洋噪声独立范围"})["topic"]
        page.goto(base + "#inbox/physical", wait_until="networkidle")
        expect(page.get_by_role("heading", name="动态", exact=True)).to_be_visible()
        group = page.locator("article").filter(has_text=TITLE)
        expect(group).to_have_count(1)
        expect(group).to_contain_text(JUDGMENT)
        button(group, "查看 2 份相关来源").click()
        expect(group).to_contain_text(PDF)
        expect(group).to_contain_text("arXiv 文号相同")
        pdfrow = group.locator(".feed-related-row").filter(has_text=PDF)
        button(pdfrow, "查看脉络").click()
        expect(page.get_by_role("heading", name="研究脉络", exact=True)).to_be_visible()
        expect(page.get_by_label("关注范围")).to_contain_text("物理 AI")
        expect(page.locator(".trace-center")).to_contain_text(PDF)
        page.locator(".trace-judgment").filter(has_text=JUDGMENT).click()
        detail = page.locator(".trace-detail")
        expect(detail).to_contain_text(EXCERPT)
        expect(detail).to_contain_text("第 1 页")
        expect(detail).to_contain_text("版本 1")
        layout(page)
        button(page, "返回").click()
        expect(button(group, "收起来源")).to_be_visible()
        button(page.get_by_role("navigation"), "海洋噪声独立范围").click()
        expect(page).to_have_url(__import__("re").compile("#inbox/" + empty["id"]))
        expect(page.locator("article")).to_have_count(0)
        button(page.get_by_role("navigation"), "知识库").click()
        expect(page.get_by_role("main")).not_to_contain_text(PDF)
        button(page.get_by_role("navigation"), "动态").click()
        button(page.get_by_role("navigation"), "物理 AI").click()
        group = page.locator("article").filter(has_text=TITLE)
        expect(group).to_have_count(1)
        button(group, "查看 2 份相关来源").click()
        news = group.locator(".feed-related-row").filter(has_text=TITLE)
        with page.expect_response("**/api/knowledge/topic/action") as skipped:
            button(news, "跳过").click()
        assert skipped.value.ok
        button(page.get_by_role("group", name="筛选动态"), "已跳过").click()
        skipped_row = page.locator("article").filter(has_text=TITLE)
        expect(skipped_row).to_have_count(1)
        with page.expect_response("**/api/knowledge/topic/action") as restored:
            button(skipped_row, "恢复").click()
        assert restored.value.ok
        expect(skipped_row).to_have_count(0)
        layout(page)
        print(json.dumps({"viewport": [width, width * 5 // 8], "arxiv_pdf_trace": "passed", "evidence": "passed", "scope_and_restore": "passed"}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for size in (1440, 1280):
                run(browser, size)
        finally:
            browser.close()
