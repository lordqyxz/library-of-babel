"""桌面端领域研究验收。使用临时问答库，在浏览器内拦截研究请求，不连接模型或外部索引。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import button, isolated, layout

MODEL = "OpenAI · gpt-6.1-terra"
QUESTION = "Atlas9 试验的采样频率是多少？"
FOLLOWUP = "Atlas9 试验的采样频率能说明成功率吗？"
NOTE = "Atlas9 试验的采样频率为 400 Hz。该数字只描述采样频率。"
SECOND = "真机环境的试验结果仍待补充。"
TITLE = "模拟论文 " + "Atlas9-Motion" * 16
REGISTRY = "https://example.test/registration"


def study(version):
    status, label = [("retracted", "已撤稿"), ("mismatch", "标题不符"), ("notice", "有更正通知")][version - 1]
    first = {"page": 7, "excerpt": f"第 {version} 版原句。"}
    second = {"page": 9, "excerpt": SECOND}
    abstract = {"page": None, "excerpt": NOTE}
    concepts = {"text": "采样频率与成功率的单位不同。", "refs": ["S2"]}
    timeline = {"text": f"第 {version} 次回看采样试验。", "refs": ["S1"]}
    frontier = {"text": "尚未在真机环境中验证。", "refs": ["S1", "S2"]}
    if version > 1:  # 第一版只有来源级引文。
        first["level"] = second["level"] = "全文片段"
        abstract["level"] = "摘要"
        concepts.update(refs=["S1", "K1"], citations=[
            {"id": "S1", **abstract}, {"id": "K1", **abstract, "level": "知识库"}])
        timeline["citations"] = [{"id": "S1", **first}]
        frontier["citations"] = [{"id": "S1", **second}, {"id": "S2", **abstract}]
    result = {
        "version": version, "created": f"2026-01-0{version}T12:00:00Z", "model": MODEL, "kernel": "native",
        "sections": {
            "timeline": [timeline],
            "concepts": [concepts],
            "frontier": [frontier],
            "gaps": [{"text": "缺少对照组的实验次数。", "refs": []}],
        },
        "sources": [
            {"id": "S1", "title": TITLE, "url": "https://example.test/source", "published": "2025-01-01",
             "level": "全文片段", "provider": "模拟期刊", "quotes": [first, second],
             "integrity": {"status": "matched", "label": "题名相符", "reason": "登记记录一致。",
                           "links": [REGISTRY, "javascript:void(0)"], "registeredTitle": TITLE}},
            {"id": "S2", "title": "模拟来源 B", "url": "", "published": "", "level": "摘要", "provider": "模拟索引",
             "quotes": [abstract],
             "integrity": {"status": "unknown", "label": "未查到登记", "reason": "缺少标识。",
                           "links": [], "registeredTitle": ""}},
            {"id": "S3", "title": "模拟风险论文", "url": "https://example.test/risk", "published": "",
             "level": "摘要", "provider": "模拟索引", "quotes": [],
             "integrity": {"status": status, "label": label, "reason": "请核对登记记录。",
                           "links": [REGISTRY], "registeredTitle": "模拟登记标题"}},
        ],
        "warnings": ["一个模拟索引未返回结果。"], "metrics": {"calls": 4, "tools": 7},
    }
    if version > 1:
        source = result["sources"][0]
        source.update(sameWork=["K1"], quotes=[first, second, abstract])
        result["sources"].append({**source, "id": "K1", "level": "知识库", "provider": "拾页",
                                  "sameWork": ["S1"], "quotes": [{**abstract, "level": "知识库"}]})
    return result


def check_width(page, panel):
    layout(page)
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth"), "研究面板或引文弹窗横向溢出"


def run(browser, width, height):
    with isolated(browser, width=width) as (page, base, workspace, _):
        page.set_viewport_size({"width": width, "height": height})
        workspace.store.create(kind="note", title="合成采样试验", tags=[], pages=[(1, NOTE)])
        history = [study(1), study(2)]
        versions = {}
        reads, writes, pending = [], [], []

        def library(route):
            response = route.fetch()
            route.fulfill(response=response, json={**response.json(), "generators": [MODEL], "cloud": [MODEL]})

        def synthesis(route):
            req = route.request
            if req.method == "GET":
                params = parse_qs(urlsplit(req.url).query)
                reads.append(params)
                route.fulfill(json={"history": versions.get(params["turnId"][0], [])})
            else:
                writes.append(req.post_data_json)
                if len(writes) == 1:
                    route.fulfill(status=409, json={"error": "模拟版本冲突"})
                else:
                    pending.append(route)

        page.route(base + "api/library", library)
        page.route(base + "api/knowledge/synthesis**", synthesis)
        page.goto(base + "#vault", wait_until="networkidle")
        button(page, "向这些资料提问").click()
        question = page.get_by_label("输入问题", exact=True)
        question.fill(QUESTION)
        with page.expect_response("**/api/knowledge/qa/ask") as asked:
            question.press("Enter")
        assert asked.value.ok, asked.value.text()
        thread = asked.value.json()["thread"]
        ids = {"threadId": thread["id"], "turnId": thread["turns"][-1]["id"]}
        versions[ids["turnId"]] = history
        followup = page.get_by_label("继续追问", exact=True)
        followup.fill(FOLLOWUP)
        with page.expect_response("**/api/knowledge/qa/ask") as next_answer:
            followup.press("Enter")
        assert next_answer.value.ok, next_answer.value.text()
        next_turn = next_answer.value.json()["thread"]["turns"][-1]
        second = page.locator("article").filter(has=page.get_by_role("heading", name=FOLLOWUP, exact=True))
        expect(button(second, "领域研究")).to_be_visible()
        article = page.locator("article").filter(has=page.get_by_role("heading", name=QUESTION, exact=True))
        toggle = button(article, "领域研究")
        expect(toggle).to_have_attribute("aria-expanded", "false")
        assert not reads and not writes
        toggle.press("Enter")
        panel = article.get_by_role("region", name="领域研究")
        version = panel.get_by_label("领域研究版本")
        expect(version).to_have_value("2")
        assert reads == [{key: [value] for key, value in ids.items()}]
        submit = button(panel, "生成新版 · 联网")
        expect(submit).to_be_disabled()
        for heading in ("优先核查的论文", "历史脉络", "概念差异", "前沿与适用边界", "证据缺口"):
            expect(panel.get_by_role("heading", name=heading)).to_be_visible()
        scope = panel.get_by_text("研究范围与限制（1）", exact=True)
        scope.click()
        expect(panel.get_by_text("一个模拟索引未返回结果。", exact=True)).to_be_visible()
        scope.click()
        check_width(page, panel)

        dialog = page.get_by_role("dialog")
        timeline = panel.locator("p").filter(has_text="次回看采样试验")
        concepts = panel.locator("p").filter(has_text="采样频率与成功率的单位不同")
        frontier = panel.locator("p").filter(has_text="尚未在真机环境中验证")
        for n, risk in ((2, "标题不符"), (1, "已撤稿")):
            version.select_option(str(n))
            expect(panel).to_contain_text(f"第 {n} 次回看采样试验")
            button(panel, f"S3 · {risk} · 模拟风险论文").click()
            expect(dialog).to_contain_text("模拟登记标题")
            expect(dialog).to_contain_text("此来源没有保留引文")
            page.keyboard.press("Escape")
            ref = button(timeline, "[S1]")
            ref.press("Enter")
            expect(dialog).to_contain_text("第 7 页")
            expect(dialog).to_contain_text("引文 1 · 全文片段 · 第 7 页")
            expected_quotes = [f"第 {n} 版原句。"] if n == 2 else ["第 1 版原句。", SECOND]
            expect(dialog.locator("mark")).to_have_text(expected_quotes)
            expect(dialog.get_by_role("link", name="核查依据 1")).to_have_attribute("href", REGISTRY)
            expect(dialog.get_by_role("link")).to_have_count(2)
            check_width(page, dialog)
            page.keyboard.press("Escape")
            expect(ref).to_be_focused()
            if n == 2:
                button(frontier, "[S1]").click()
                expect(dialog.locator("mark")).to_have_text([SECOND])
                expect(dialog).to_contain_text("第 9 页")
                page.keyboard.press("Escape")
                button(frontier, "[S2]").click()
                expect(dialog.locator("mark")).to_have_text([NOTE])
                page.keyboard.press("Escape")
                button(concepts, "[S1]").click()
                expect(dialog.locator("mark")).to_have_text([NOTE])
                expect(dialog).to_contain_text("摘要 · 模拟期刊")
                expect(dialog).to_contain_text("引文 1 · 摘要")
                expect(dialog).not_to_contain_text("全文片段")
                expect(dialog).to_contain_text("与 K1 来自同一研究")
                page.keyboard.press("Escape")
                button(concepts, "[K1]").click()
                expect(dialog).to_contain_text("引文 1 · 知识库")
                expect(dialog).to_contain_text("与 S1 来自同一研究")
                page.keyboard.press("Escape")
                panel.get_by_text("来源与核查依据（4）", exact=True).click()
                button(panel, "S1 · " + TITLE).click()
                expect(dialog.locator("mark")).to_have_text(["第 2 版原句。", SECOND, NOTE])
                expect(dialog).to_contain_text("全文片段、摘要 · 模拟期刊")
                expect(dialog).to_contain_text("引文 3 · 摘要")
                page.keyboard.press("Escape")
                expect(panel.get_by_text("未查到登记", exact=True)).to_be_visible()
                check_width(page, panel)
        button(frontier, "[S2]").click()
        expect(dialog).to_contain_text("不能据此认定论文造假")
        expect(dialog.locator("mark")).to_have_text(NOTE)
        page.keyboard.press("Escape")
        check_width(page, panel)
        assert not writes

        button(page, "设置").click()
        button(page.get_by_role("dialog"), "模型与检索").click()
        settings = page.get_by_role("dialog", name="模型与检索")
        settings.get_by_label("生成模型").click()
        page.get_by_role("option", name=MODEL).click()
        button(settings, "应用设置").click()
        expect(submit).to_be_enabled()
        prompts = []

        def dismiss(dialog):
            prompts.append(dialog.message)
            dialog.dismiss()

        page.once("dialog", dismiss)
        submit.click()
        assert not writes and len(prompts) == 1
        assert all(part in prompts[0] for part in (MODEL, "公开检索词", "必要片段", "14 次", "保存在本机"))
        page.once("dialog", lambda dialog: dialog.accept())
        submit.click()
        expect(panel.get_by_role("alert")).to_contain_text("模拟版本冲突")
        expect(submit).to_be_disabled()
        expected = {**ids, "expectedVersion": 2, "generator": MODEL, "cloudConfirmed": True}
        assert writes == [expected], writes
        button(panel, "刷新本机记录").click()
        expect(submit).to_be_enabled()
        assert len(reads) == 2 and len(writes) == 1

        page.once("dialog", lambda dialog: dialog.accept())
        submit.click()
        expect(panel.get_by_role("status")).to_contain_text("正在研究")
        expect(submit).to_be_disabled()
        button(article, "收起领域研究").click()
        button(article, "领域研究 · 进行中").click()
        expect(submit).to_be_disabled()
        assert len(pending) == 1 and writes == [expected, expected] and len(reads) == 2
        history.append(study(3))
        pending.pop().fulfill(json={"history": history})
        expect(version).to_have_value("3")
        expect(button(panel, "S3 · 有更正通知 · 模拟风险论文")).to_be_visible()
        check_width(page, panel)

        button(second, "领域研究").click()
        empty = second.get_by_role("region", name="领域研究")
        expect(button(empty, "开始领域研究 · 联网")).to_be_enabled()
        expect(empty.get_by_label("领域研究版本")).to_have_count(0)
        expect(version).to_have_value("3")
        assert reads[-1] == {"threadId": [thread["id"]], "turnId": [next_turn["id"]]}
        assert len(writes) == 2
        check_width(page, empty)
        print(json.dumps({"viewport": [width, height], "domainStudy": "passed", "mockPosts": len(writes)}), flush=True)


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for width, height in ((1440, 900), (1280, 800)):
                run(browser, width, height)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
