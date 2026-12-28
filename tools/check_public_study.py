"""离线验收公开研究：真实 HTTP、运行器与临时 SQLite，研究资料和模型均为模拟。"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from threading import Event
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_domain_study import MODEL, study
from tools.replay_minimal import button, isolated, layout

QUESTION = "机器人在工厂能独立工作多久？"


def run(browser, width, height):
    entered, release = Event(), Event()
    calls, posts = [], []
    availability = {"enabled": True}

    def mock_study(reader, question, backend, engine, previous=None):
        calls.append((question, previous))
        if len(calls) in (1, 5):
            reader.progress("review")
            entered.set()
            if not release.wait(30):
                raise RuntimeError("测试等待释放超时")
        if len(calls) in (3, 5, 6):
            raise RuntimeError("模拟研究失败")
        result = study(min(len(calls), 3))
        if len(calls) == 1:
            result["sources"][0]["quotes"] = []
        if len(calls) == 2:
            result["comparison"] = "uncertain"
            result["sections"].update(concepts=[], change=[])
            result["sections"]["answer"][0]["refs"].append("S2")
            rate = dict(page=None, level="摘要", excerpt="The success rate was 80%.")
            result["sources"][1]["quotes"].append(rate)
            result["sections"]["answer"][0]["citations"].append(dict(id="S2", **rate))
            result["sections"]["frontier"] = [
                dict(text="摘要给出的成功率为 80%。", refs=["S2"], citations=[dict(id="S2", **rate)]),
                dict(text="分项只包括需要接手的尝试。", refs=["S1"]),
                dict(text="其余细节仅在展开后可见。", refs=["S1"]),
            ]
        if len(calls) == 4:
            result["comparison"] = "uncertain"
            result["sections"].update(
                change=[],
                concepts=[
                    dict(text="同一个例子的第一个观察角度。", refs=["S1"]),
                    dict(text="同一个例子的第二个观察角度。", refs=["S2"]),
                ],
            )
        if len(calls) == 8:
            result = study(2)
            result["comparison"] = "uncertain"
            result["sections"]["change"] = []
            result["sections"]["answer"][0]["text"] = "本次只核实了现场条件。"
        result["metrics"]["kept"] = 1
        return result

    with (
        patch("lab.domain_study.DomainStudy.backend", return_value=object()),
        patch("lab.public_study.Reader.study", new=mock_study),
        isolated(browser, width=width) as (page, base, workspace, _),
    ):
        page.set_viewport_size({"width": width, "height": height})

        def library(route):
            response = route.fetch()
            value = response.json()
            value.update(
                generators=[MODEL] if availability["enabled"] else [],
                cloud=[MODEL] if availability["enabled"] else [],
            )
            route.fulfill(response=response, json=value)

        def observe(req):
            if req.method == "POST" and req.url.split("?")[0].endswith("/api/knowledge/synthesis"):
                posts.append(req.post_data_json)

        page.route(base + "api/library", library)
        page.on("request", observe)
        try:
            page.goto(base + "#inbox", wait_until="networkidle")
            button(page, "从问题开始").click()
            expect(page.get_by_role("heading", name="你想弄懂什么？")).to_be_visible()
            button(page, "← 返回动态").click()
            button(page, "知识库").click()
            button(page, "从问题开始").click()
            question = page.get_by_label("你想弄懂什么？")
            question.fill(QUESTION)
            page.once("dialog", lambda d: d.dismiss())
            question.press("Enter")
            assert not posts and not calls
            page.once("dialog", lambda d: d.accept())
            question.press("Enter")
            expect(page.get_by_role("status")).to_contain_text("正在逐条核对引文", timeout=10000)
            assert entered.wait(2)
            assert len(posts) == 1 and set(posts[0]) == {
                "studyId",
                "question",
                "expectedVersion",
                "generator",
                "cloudConfirmed",
            }
            assert re.fullmatch(r"[0-9a-f]{32}", posts[0]["studyId"])
            assert posts[0] == {
                "studyId": posts[0]["studyId"],
                "question": QUESTION,
                "expectedVersion": 0,
                "generator": MODEL,
                "cloudConfirmed": True,
            }
            study_id = posts[0]["studyId"]
            layout(page)
            button(page, "← 返回知识库").click()
            button(page, "从问题开始").click()
            button(page, "一项研究正在进行，继续查看").click()
            expect(page.get_by_role("status")).to_contain_text("正在逐条核对引文", timeout=10000)
            page.reload(wait_until="networkidle")
            expect(page.get_by_role("status")).to_contain_text("正在逐条核对引文", timeout=10000)
            assert len(posts) == 1 and len(calls) == 1
            release.set()
            result = page.get_by_role("region", name="研究结果")
            expect(result.get_by_role("heading", name=QUESTION)).to_be_visible(timeout=15000)
            expect(result.get_by_label("研究版本")).to_have_value("1")
            reminder = result.get_by_text("请在原文核对样本量和分母。", exact=True).filter(visible=True)
            expect(reminder).to_have_count(0)
            button(result, re.compile(r"^\[S2\]")).first.press("Enter")
            dialog = page.get_by_role("dialog")
            expect(dialog.locator("mark")).to_contain_text("400 Hz")
            layout(page)
            page.keyboard.press("Escape")
            with workspace.store._db() as db:
                assert (
                    db.execute(
                        "SELECT count(*) FROM kb_syntheses WHERE thread_id='public' AND turn_id=?",
                        (study_id,),
                    ).fetchone()[0]
                    == 1
                )
            page.once("dialog", lambda d: d.dismiss())
            button(result, "查找新证据").click()
            assert len(posts) == 1 and len(calls) == 1
            page.once("dialog", lambda d: d.accept())
            button(result, "查找新证据").click()
            expect(result.get_by_label("研究版本")).to_have_value("2", timeout=15000)
            assert len(posts) == 2 and posts[-1]["expectedVersion"] == 1 and calls[-1][1]["version"] == 1
            expect(
                result.get_by_text("分项只包括需要接手的尝试。", exact=True).filter(visible=True)
            ).to_have_count(1)
            expect(reminder).to_have_count(1)
            expect(result.get_by_text("其余细节仅在展开后可见。", exact=True)).not_to_be_visible()
            expect(result.get_by_text(re.compile("上一版的外部引文只有摘要.*还不能判断"))).to_be_visible()
            result.get_by_label("研究版本").select_option("1")
            expect(result.get_by_label("研究版本")).to_have_value("1")
            expect(button(result, "查找新证据")).to_have_count(0)
            button(result, "回到最新版本").click()
            expect(result.get_by_label("研究版本")).to_have_value("2")
            result.get_by_label("研究版本").select_option("1")
            page.locator("summary").filter(has_text="研究记录").click()
            page.get_by_role("button", name=re.compile(QUESTION + ".*第 2 版")).click()
            expect(result.get_by_label("研究版本")).to_have_value("2")
            assert len(posts) == 2
            page.once("dialog", lambda d: d.accept())
            button(result, "查找新证据").click()
            expect(page.get_by_role("alert")).to_contain_text("本次研究未能完成", timeout=10000)
            expect(result.get_by_label("研究版本")).to_have_value("2")
            expect(button(result, "重试研究")).to_be_enabled()
            page.once("dialog", lambda d: d.dismiss())
            button(result, "重试研究").click()
            assert len(posts) == 3
            page.once("dialog", lambda d: d.accept())
            button(result, "重试研究").click()
            expect(result.get_by_label("研究版本")).to_have_value("3", timeout=15000)
            assert len(posts) == 4 and posts[-1]["expectedVersion"] == 2
            expect(result.get_by_role("region", name="主要回答")).to_have_count(0)
            old_answer = result.get_by_role("region", name="上版回答")
            expect(old_answer).to_contain_text("第 2 版的回答 · 本轮未核实")
            expect(old_answer).to_contain_text("第 2 版的直接回答。")
            expect(
                result.get_by_text(re.compile("同一个例子的第.个观察角度")).filter(visible=True)
            ).to_have_count(2)
            button(old_answer, "[S1] 第 7 页").click()
            expect(dialog.locator("mark")).to_have_text("第 2 版原句。")
            expect(dialog.get_by_role("link", name="打开 PDF 第 7 页")).to_have_attribute(
                "href", "https://arxiv.org/pdf/2401.12345v2#page=7"
            )
            page.keyboard.press("Escape")
            entered.clear()
            release.clear()
            prompts = []

            def accept_recheck(dialog):
                prompts.append(dialog.message)
                dialog.accept()

            page.once("dialog", accept_recheck)
            button(result, "查找新证据").click()
            expect(page.get_by_role("status")).to_contain_text("正在逐条核对引文", timeout=10000)
            assert "第 3 版" in prompts[0] and "第 2 版的主要回答" in prompts[0] and entered.wait(2)
            assert posts[-1]["compareVersion"] == 2 and calls[-1][1]["version"] == 2
            page.reload(wait_until="networkidle")
            expect(page.get_by_role("status")).to_contain_text("正在逐条核对引文", timeout=10000)
            release.set()
            expect(page.get_by_role("alert")).to_contain_text("没有保存新版，仍显示第 3 版", timeout=15000)
            expect(result.get_by_label("研究版本")).to_have_value("3")
            expect(button(result, "重试研究")).to_be_enabled()
            assert len(posts) == 5 and posts[-1]["expectedVersion"] == 3
            button(page, "新问题").click()
            draft = "我第一次研究这个领域，下一步读什么？"
            question.fill(draft)
            page.once("dialog", lambda d: d.accept())
            button(page, "联网研究").click()
            expect(page.get_by_role("alert")).to_contain_text("本次研究未能完成")
            expect(question).to_have_value(draft)
            expect(button(page, "重试研究")).to_be_enabled()
            assert len(posts) == 6

            def lose_response(route):
                response = route.fetch()
                assert response.ok
                # The server committed, but the browser didn't receive the POST result.
                route.abort("failed")

            page.route(base + "api/knowledge/synthesis", lose_response, times=1)
            page.once("dialog", lambda d: d.accept())
            button(page, "重试研究").click()
            expect(result.get_by_role("heading", name=draft)).to_be_visible(timeout=15000)
            expect(result.get_by_label("研究版本")).to_have_value("1")
            expect(page.get_by_role("alert")).to_have_count(0)
            assert len(posts) == 7 and posts[-1] == posts[-2]
            assert len(calls) == 7
            page.goto(base + "#answer//public/" + study_id, wait_until="networkidle")
            expect(result.get_by_label("研究版本")).to_have_value("3")
            page.once("dialog", lambda dialog: dialog.accept())
            button(result, "查找新证据").click()
            expect(result.get_by_label("研究版本")).to_have_value("4", timeout=15000)
            assert posts[-1]["expectedVersion"] == 3 and posts[-1]["compareVersion"] == 2
            baseline = result.get_by_role("region", name="第 2 版回答")
            expect(baseline).to_contain_text("第 3 版没有短答")
            expect(baseline).to_contain_text("第 2 版的直接回答。")
            expect(result.get_by_role("region", name="主要回答")).to_contain_text("本次只核实了现场条件。")
            expect(result.get_by_text("对照第 2 版的回答", exact=True)).to_be_visible()
            button(baseline, "[S1] 第 7 页").click()
            expect(dialog.locator("mark")).to_have_text("第 2 版原句。")
            page.keyboard.press("Escape")
            availability["enabled"] = False
            page.reload(wait_until="networkidle")
            expect(page.get_by_role("heading", name=QUESTION)).to_be_visible()
            expect(button(page, "查找新证据")).to_have_count(0)
            button(page, "打开模型设置").click()
            expect(page.get_by_role("dialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.get_by_role("heading", name=QUESTION)).to_be_visible()
            layout(page)
            assert len(posts) == 8 and len(calls) == 8
            print(
                json.dumps({"viewport": [width, height], "publicStudy": "passed", "posts": len(posts)}),
                flush=True,
            )
        finally:
            release.set()


def main():
    static = os.environ.get("DOMAIN_STUDY_STATIC")
    with (
        patch("lab.server.WEB", Path(static) if static else ROOT / "lab" / "workspace_static"),
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for width, height in ((1440, 900), (1280, 800)):
                run(browser, width, height)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
