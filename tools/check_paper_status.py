"""用隔离资料和模拟索引验收详情内的论文核查，不访问正式库或外部服务。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import button, isolated, layout

DOI = "10.1234/atlas"
REGISTERED = "Synthetic Motion Benchmark"
TITLE = "Distinct Sensor Analysis"


def registry(url):
    if "10.1234/unknown" in url:
        return b"{}"
    withdrawn = "10.1234/withdrawn" in url
    doi = "10.1234/withdrawn" if withdrawn else DOI
    if url == "https://api.crossref.org/works/" + doi:
        return json.dumps({"message": {"DOI": doi, "title": [REGISTERED]}}).encode()
    assert url == f"https://api.openalex.org/works/https://doi.org/{doi}?select=doi,title,type,is_retracted"
    return json.dumps({"doi": doi, "title": REGISTERED, "is_retracted": withdrawn}).encode()


def run(browser, width, height):
    with (
        isolated(browser, width=width) as (page, base, workspace, _),
        patch("lab.paper_integrity._read", side_effect=registry) as external,
    ):
        page.set_viewport_size({"width": width, "height": height})
        store = workspace.store
        store.create(kind="note", title="日常笔记", tags=[], pages=[(1, "没有关联论文。")])
        store.create(kind="file", title="缺少编号", tags=[],
                     pages=[(1, "首页\n参考文献\nDOI: 10.1234/not-this-paper"), (2, "arXiv:2402.56789")])
        store.create(kind="file", title="多个候选", tags=[],
                     pages=[(1, "试验记录\nDOI: 10.1234/first\nDOI: 10.1234/second")])
        linked = store.create(kind="news", title="来源链接优先", tags=[],
                              url="https://arxiv.org/pdf/2402.12345v2.pdf?download=1",
                              pages=[(1, "https://doi.org/10.1234/ignored")])
        file = store.create(kind="file", title=TITLE + ".pdf", tags=[],
                            pages=[(1, "合成试验\nDOI: " + DOI + "\nAbstract\n不能发出的本机正文。")])
        posts, delayed = [], []

        def intercept(route):
            posts.append(route.request.post_data_json)
            if len(posts) in (4, 5):
                delayed.append(route)
            else:
                route.continue_()

        api = base + "api/knowledge/paper-status"
        page.route(api, intercept)
        page.goto(base + "#vault", wait_until="networkidle")
        sheet = page.get_by_role("dialog")
        panel = sheet.get_by_role("region", name="核查论文")
        title = panel.get_by_label("论文题名")
        number = panel.get_by_label("DOI 或 arXiv 编号")
        submit = button(panel, "查询公开记录")

        def open_item(name):
            button(page.get_by_role("main"), re.compile("^" + re.escape(name))).click()
            expect(sheet.get_by_role("heading", name=name, exact=True)).to_be_visible()
            toggle = button(sheet, "核查论文")
            if name == "日常笔记":
                expect(toggle).to_have_count(0)
                return
            expect(toggle).to_have_attribute("aria-expanded", "false")
            toggle.press("Enter")
            expect(panel).to_contain_text("仅向公开索引发送编号")
            expect(panel.get_by_role("status")).to_have_count(0)

        for name in ("日常笔记", "缺少编号", "多个候选", linked["title"]):
            open_item(name)
            if name == linked["title"]:
                expect(number).to_have_value("2402.12345v2")
            elif name != "日常笔记":
                expect(number).to_have_value("")
                expect(submit).to_be_disabled()
            button(sheet, "关闭面板").click()
            expect(sheet).to_have_count(0)

        open_item(file["title"])
        expect(title).to_have_value(TITLE)
        expect(number).to_have_value(DOI)
        number.fill("https://doi.org.example.test/" + DOI)
        expect(submit).to_be_disabled()
        number.fill("https://doi.org/" + DOI + "?source=local")
        number.press("Enter")
        assert not posts and not external.called
        submit.click()
        expect(panel).to_contain_text("题名不符")
        expect(panel).to_contain_text(REGISTERED)
        expect(panel.get_by_role("link")).to_have_count(2)
        assert posts == [{"title": TITLE, "identifier": DOI}], posts
        assert external.call_count == 2
        layout(page)
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
        title.fill(REGISTERED)
        expect(panel.get_by_role("status")).to_have_count(0)
        number.fill("10.1234/withdrawn")
        submit.click()
        expect(panel).to_contain_text("有撤稿记录")
        number.fill("10.1234/unknown")
        expect(panel.get_by_role("status")).to_have_count(0)
        submit.click()
        expect(panel).to_contain_text("暂未核实")
        expect(panel).to_contain_text("不能认定论文造假")
        assert posts[2] == {"title": REGISTERED, "identifier": "10.1234/unknown"}

        # Release a previous request after editing, then another after leaving the item.
        for switch in (False, True):
            number.fill(DOI)
            with page.expect_request(api):
                submit.click()
            expect(button(panel, "正在核查…")).to_be_disabled()
            if switch:
                button(sheet, "关闭面板").click()
                expect(sheet).to_have_count(0)
                open_item(linked["title"])
            else:
                title.fill("New title")
            with page.expect_response(api) as response:
                delayed.pop().continue_()
            assert response.value.ok, response.value.text()
            response.value.finished()
            page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            expect(panel.get_by_role("status")).to_have_count(0)
        expect(number).to_have_value("2402.12345v2")
        number.fill(DOI)
        title.fill(REGISTERED)
        submit.click()
        expect(panel).to_contain_text("题名相符")
        expect(panel).to_contain_text("研究结论仍需查证")
        assert store.get(file["id"]) == file and store.get(linked["id"]) == linked
        layout(page)
        print(json.dumps({"viewport": [width, height], "paperStatus": "passed", "queries": len(posts)}), flush=True)


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for width, height in ((1440, 900), (1280, 800)):
                run(browser, width, height)
        finally:
            browser.close()
