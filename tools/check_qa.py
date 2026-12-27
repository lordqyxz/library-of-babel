"""Offline desktop acceptance for versioned Q&A and explicit review.

The test uses isolated temporary databases and synthetic materials. Optional recordings
are compressed by record_page at completion and contain no user data.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import button, isolated, layout

TITLE = "合成百科：Atlas9 采样频率"
OLD = "Atlas9 试验的采样频率为 400 Hz。该数字只描述采样频率。"
NEW = "Atlas9 试验的采样频率修订为 500 Hz。该数字只描述采样频率。"
NEWS = "合成报道：Atlas9 设备开始试验"
QUESTION = "Atlas9 试验的采样频率是多少？"
FOLLOWUP = "Atlas9 试验采样频率的数字是多少？"


def run(browser, width, height, record_dir):
    video = record_dir / f"qa-{width}x{height}.mp4" if record_dir else None
    with isolated(browser, width=width, video=video) as (page, base, workspace, _):
        page.set_viewport_size({"width": width, "height": height})

        # Advertise a synthetic cloud model only to the UI. No credential or cloud
        # endpoint exists, and the browser is already restricted to localhost.
        def fake_library(route):
            response = route.fetch()
            data = response.json()
            data["generators"] = [*data.get("generators", []), "OpenAI · synthetic-test"]
            route.fulfill(response=response, json=data)

        page.route("**/api/library", fake_library)
        encyclopedia = workspace.store.create(kind="note", title=TITLE, tags=[], pages=[(1, OLD)])
        workspace.store.create(kind="news", title=NEWS, tags=[], pages=[(1, "合成报道：Atlas9 设备开始试验，条件仍待核查。")],
                               source="合成新闻", url="https://example.test/atlas9")
        page.goto(base + "#vault", wait_until="networkidle")
        layout(page)
        button(page, "向这些资料提问").click()
        expect(page.get_by_role("heading", name="知识问答")).to_be_visible()
        assert not workspace.get("/api/knowledge/qa", {})["threads"], "打开页面不得自动提问"
        first_input = page.get_by_label("输入问题", exact=True)
        first_input.fill(QUESTION)
        with page.expect_response("**/api/knowledge/qa/ask") as first:
            first_input.press("Enter")
        assert first.value.ok, first.value.text()
        first_thread = first.value.json()["thread"]
        assert first_thread["turns"][-1]["status"] == "answered", first_thread
        turn = first_thread["turns"][-1]
        # Reload the actual answer URL and verify that the same conversation and
        # frozen material versions are restored from this history entry.
        with page.expect_response(re.compile(r"/api/knowledge/qa\?id=")) as reloaded:
            page.reload(wait_until="networkidle")
        restored_thread = reloaded.value.json()["thread"]
        assert restored_thread["id"] == first_thread["id"]
        assert restored_thread["versions"] == first_thread["versions"]
        expect(page.get_by_role("heading", name=QUESTION, exact=True)).to_be_visible()
        assert any(ev["id"] == encyclopedia["id"] and ev["page"] == 1 and ev["excerpt"] in OLD
                   for claim in turn["claims"] for ev in claim["evidence"]), turn
        first_article = page.locator("article").filter(has=page.get_by_role("heading", name=QUESTION, exact=True))
        first_article.get_by_text("查看引用片段", exact=True).first.click()
        button(first_article, re.compile(re.escape(TITLE) + r".*v1.*第 1 页")).click()
        dialog = page.get_by_role("dialog", name=TITLE)
        expect(dialog).to_contain_text("第 1 版")
        expect(dialog).to_contain_text("第 1 页")
        expect(dialog).to_contain_text(OLD)
        layout(page)
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        followup_input = page.get_by_label("继续追问", exact=True)
        followup_input.fill(FOLLOWUP)
        with page.expect_response("**/api/knowledge/qa/ask") as second:
            followup_input.press("Enter")
        assert second.value.ok, second.value.text()
        second_thread = second.value.json()["thread"]
        assert len(second_thread["turns"]) == 2
        assert second.value.request.post_data_json["parentId"] == turn["id"]
        expect(first_article.get_by_role("button", name="确认此条")).to_have_count(0)
        assert not turn["claims"][0].get("confirmed"), turn
        changed = workspace.post("/api/knowledge/update", {"id": encyclopedia["id"], "revision": 1,
            "title": TITLE, "tags": [], "space": encyclopedia["space"], "text": NEW})["item"]
        assert changed["revision"] == 2
        # The page still holds version 1; a real stale submission must fail and be recoverable.
        followup_input.fill("Atlas9 采样频率有哪些变化？")
        with page.expect_response("**/api/knowledge/qa/ask") as stale:
            button(page, "提交问题").click()
        assert not stale.value.ok, "过期范围不应写入"
        expect(page.get_by_role("alert")).to_be_visible()
        button(page, "刷新后重试").click()
        expect(page.get_by_text("资料版本已变化", exact=False)).to_be_visible()
        expect(button(page, "提交问题")).to_be_disabled()
        followup_article = page.locator("article").filter(has=page.get_by_role("heading", name=FOLLOWUP, exact=True))
        expect(followup_article.get_by_role("button", name="确认此条")).to_have_count(0)
        # A reload simulates independently returning to the activity feed.
        page.goto(base + "#inbox", wait_until="networkidle")
        pending = page.get_by_role("region", name="待复核的回答")
        expect(pending).to_contain_text(QUESTION)
        button(pending, re.compile(re.escape(QUESTION))).click()
        review = page.get_by_role("region", name="待复核")
        expect(review).to_contain_text(OLD)
        expect(review).to_contain_text(TITLE)
        expect(review).to_contain_text("v2")
        with page.expect_response("**/api/knowledge/qa/review") as reviewed:
            button(review, "开始复核").click()
        assert reviewed.value.ok, reviewed.value.text()
        new_thread = reviewed.value.json()["thread"]
        assert new_thread["id"] != first_thread["id"]
        assert new_thread["turns"][0]["reviewSource"]["threadId"] == first_thread["id"]
        assert reviewed.value.request.post_data_json["autoReview"] is True
        assert new_thread["turns"][0]["reviewResolved"] is True
        assert not any(r["threadId"] == first_thread["id"] and r["turnId"] == turn["id"]
                       for r in workspace.get("/api/knowledge/qa", {})["reviews"])
        expect(page.get_by_text("原结论：" + OLD, exact=True)).to_be_visible()
        article = page.locator("article").filter(has=page.get_by_role("heading", name=QUESTION, exact=True))
        expect(article.get_by_role("button", name=re.compile("确认|采纳|保留原结论"))).to_have_count(0)
        assert not any(c.get("confirmed") for c in new_thread["turns"][0]["claims"]), new_thread
        button(page, "回到原对话").click()
        expect(page.get_by_role("heading", name=QUESTION, exact=True)).to_be_visible()
        first_article.get_by_text("查看引用片段", exact=True).first.click()
        button(first_article, re.compile(re.escape(TITLE) + r".*v1.*第 1 页")).click()
        dialog = page.get_by_role("dialog", name=TITLE)
        expect(dialog).to_contain_text(OLD)
        expect(dialog).not_to_contain_text(NEW)
        page.keyboard.press("Escape")
        layout(page)
        # Explicit history navigation should retain the new and original threads.
        page.locator("summary").filter(has_text="历史对话").click()
        expect(page.locator("summary").filter(has_text="历史对话")).to_contain_text("2")
        history = workspace.get("/api/knowledge/qa", {})["threads"]
        assert {first_thread["id"], new_thread["id"]} <= {t["id"] for t in history}
        history_menu = page.locator("details").filter(has=page.locator("summary").filter(has_text="历史对话"))
        expect(history_menu.get_by_text("复核", exact=True)).to_have_count(1)
        with page.expect_response(re.compile(r"/api/knowledge/qa\?id=")) as restored:
            history_menu.get_by_role("button").first.click()
        assert restored.value.ok and restored.value.json()["thread"]["id"] == new_thread["id"]
        expect(page.get_by_text("原结论：" + OLD, exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="确认复核结论")).to_have_count(0)
        layout(page)

        # Presentation of a conflicting review, with no write or inference.
        def fake_conflict(route):
            response = route.fetch()
            data = response.json()
            data["thread"]["turns"][0].update(assessment="conflict", status="conflict")
            route.fulfill(response=response, json=data)
        conflict_pattern = re.compile(r"/api/knowledge/qa\?id=")
        page.route(conflict_pattern, fake_conflict)
        page.reload(wait_until="networkidle")
        expect(page.get_by_text("来源有分歧", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("确认复核结论|保留原结论"))).to_have_count(0)
        page.unroute(conflict_pattern, fake_conflict)
        page.reload(wait_until="networkidle")

        # Cancel the cloud disclosure before sending: no /ask or /review request
        # may leave the page and no additional thread may be created.
        button(page, "设置").click()
        button(page.get_by_role("dialog"), "模型与检索").click()
        settings = page.get_by_role("dialog", name="模型与检索")
        settings.get_by_label("生成模型").click()
        page.get_by_role("option", name="OpenAI · synthetic-test").click()
        button(settings, "应用设置").click()
        expect(page.get_by_text("OpenAI · synthetic-test", exact=False)).to_be_visible()
        # Mock only the research endpoint, and use an isolated item absent from thread.keys.
        extra = workspace.store.create(kind="note", title="合成研究资料", tags=[], pages=[(1, "研究摘要引用原文。")])
        research_calls = []
        def fake_research(route):
            body = route.request.post_data_json
            research_calls.append(body)
            expect(page.get_by_role("button", name="主动研究 · 联网").first).to_be_disabled()
            if len(research_calls) == 1:
                route.fulfill(status=503, json={"error": "模拟研究超时"})
                return
            base_thread = workspace.get("/api/knowledge/qa", {"id": [body["threadId"]]})["thread"]
            source = {"key": "s1", "title": "合成研究资料", "url": "https://example.test/paper", "published": "2024-01-01", "authors": [], "institutions": [], "group": "", "independent": False, "id": extra["id"], "revision": 1, "page": 1}
            evidence = [{"key": "s1", "quote": "研究摘要引用原文。"}]
            study = {"version": 1, "created": "2024-01-01", "status": "uncertain", "summary": "新认识仍需核实。", "evidence": evidence, "changes": [{"kind": "limit", "text": "条件不足", "evidence": evidence}], "caveat": "仅为模拟结果。", "queries": ["Atlas9"], "sources": [source], "searched": 1, "warnings": [], "stale": False}
            latest = copy.deepcopy(study)
            latest.update(version=2, summary="第二版研究结论。")
            base_thread["turns"][0]["studies"] = [study, latest]
            route.fulfill(status=200, json={"thread": base_thread})
        page.route("**/api/knowledge/qa/research", fake_research)
        article = page.locator("article").filter(has=page.get_by_role("heading", name=QUESTION, exact=True))
        page.once("dialog", lambda dialog: dialog.dismiss())
        button(article, "主动研究 · 联网").click()
        assert not research_calls
        page.once("dialog", lambda dialog: dialog.accept())
        button(article, "主动研究 · 联网").click()
        expect(page.get_by_role("alert")).to_contain_text("主动研究未完成")
        page.once("dialog", lambda dialog: dialog.accept())
        button(article, "主动研究 · 联网").click()
        expect(article.get_by_text("第二版研究结论。", exact=True)).to_be_visible()
        assert research_calls[-1]["expectedVersion"] == 0 and research_calls[-1]["cloudConfirmed"] is True
        article.get_by_text("历史研究版本（1）", exact=True).click()
        article.get_by_text("查看当时引用与搜索", exact=True).click()
        button(article, re.compile("合成研究资料 · v1")).first.click()
        expect(page.get_by_role("dialog", name="合成研究资料")).to_contain_text("研究摘要引用原文。")
        page.keyboard.press("Escape")
        page.unroute("**/api/knowledge/qa/research", fake_research)
        page.reload(wait_until="networkidle")
        expect(page.get_by_role("heading", name=QUESTION, exact=True)).to_be_visible()
        expect(button(page.locator("article").filter(has=page.get_by_role("heading", name=QUESTION, exact=True)), "主动研究 · 联网")).to_be_enabled()
        # The temporary model selection is reset by reload; select it again.
        button(page, "设置").click()
        button(page.get_by_role("dialog"), "模型与检索").click()
        settings = page.get_by_role("dialog", name="模型与检索")
        settings.get_by_label("生成模型").click()
        page.get_by_role("option", name="OpenAI · synthetic-test").click()
        button(settings, "应用设置").click()
        requests = []
        page.on("request", lambda req: requests.append(req.url) if re.search(r"/api/knowledge/qa/(ask|review)$", req.url) else None)
        disclosures = []
        def cancel_disclosure(dialog):
            disclosures.append(dialog.message)
            dialog.dismiss()
        page.once("dialog", cancel_disclosure)
        page.get_by_label("继续追问", exact=True).fill("请继续核对 Atlas9 采样频率")
        before_cancel = workspace.get("/api/knowledge/qa", {})["threads"]
        button(page, "提交问题").click()
        assert len(disclosures) == 1 and all(word in disclosures[0] for word in ("问题", "历史问题", "所选资料", "全文", "新材料")), disclosures
        assert not requests, requests
        assert workspace.get("/api/knowledge/qa", {})["threads"] == before_cancel
        layout(page)
        print(json.dumps({"viewport": [width, height], "qa_review": "passed", "stale_recovery": "passed"}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-dir", type=Path, help="本机输出去重压缩后的验收视频目录")
    args = parser.parse_args()
    if args.record_dir:
        args.record_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for width, height in ((1440, 900), (1280, 800)):
                run(browser, width, height, args.record_dir)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
