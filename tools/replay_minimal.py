"""桌面端用同一份已验证的订阅快照回放两个版本。仅用临时库，禁用外网与生成。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server
from tools.compress_walkthroughs import record_page
from tools.evaluate_topics import load_articles
from tools.replay_memory import AS_OF, validate

OLD = "从视频学习灵巧操作，复测应先检查姿态估计的残余误差。"
NEW = "复测要分别检查姿态估计和真机接触、对齐误差。"
REASON = "COLD 补充了执行阶段的失效原因。两篇论文没有给出同一任务的可比增幅。"
CONCEPT = "灵巧操作"
FREQUENCY = "灵巧操作数据的采样频率是多少？"
SUCCESS = "灵巧操作数据的真机成功率是多少？"
NOTES = ("记录端的 400 Hz 是采样频率，不能直接推断真机成功率。",
         "从单目视频估计手和物体姿态，修正后仍可能有残余误差。",
         "执行时还要检查接触和对齐误差，仿真中的轨迹可能在真机上失败。")


def topic(w, key="physical"):
    return w.get("/api/knowledge/topic", {"id": [key]})


def seed(server, snapshot):
    rows = validate(snapshot)
    w = server.workspace
    assert not w.store.list_items() and not server.news.ledger.articles()
    load_articles(server.news.ledger, snapshot["articles"])

    def save(idx, key):
        return w.post("/api/knowledge/topic/action", {
            "id": key, "revision": 1, "action": "save", "article": rows[idx]["id"]})["item"]

    camera = save(0, "embodied")
    dex = save(1, "physical")
    assert save(1, "embodied")["id"] == dex["id"]
    w.post("/api/knowledge/topic/memory", {
        "id": "physical", "revision": 1, "impact": "initial", "statement": OLD,
        "evidence": [{"id": dex["id"], "revision": 1}]})
    cold = save(2, "physical")
    m = topic(w)["memories"][0]
    assert m["revision"] == 1 and any(e["id"] == cold["id"] for e in m["pending"])
    concepts = w.post("/api/knowledge/concept/save", {
        "name": CONCEPT, "aliases": ["dexterous manipulation", "dexterous trajectories"],
        "notes": [dict(id=it["id"], revision=1, text=note, date="")
                  for it, note in zip((camera, dex, cold), NOTES)]})
    assert [n["id"] for n in concepts["nodes"]] == [camera["id"], dex["id"], cold["id"]]
    return camera, dex, cold, rows[3]


@contextmanager
def isolated(browser, snapshot=None, width=1440, video=None, feed=None, local_port=None):
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="shiye-ui-")))
        (folder / "initialized").touch()
        stack.enter_context(patch.dict(os.environ))
        for name in ("OPENAI", "DEEPSEEK", "LOCAL"):
            for key in ("_API_KEY", "_MODEL"):
                os.environ.pop(name + key, None)
        if snapshot:
            for module in ("lab.topics", "lab.newsroom", "lab.workspace", "lab.server"):
                stack.enter_context(patch(module + ".today", return_value=AS_OF))
        download = stack.enter_context(patch("lab.feeds._download", side_effect=feed or AssertionError("offline")))
        generate = stack.enter_context(patch("lab.chat.ChatBackend.complete", side_effect=AssertionError("offline")))
        stack.enter_context(patch("lab.investigate.read_article", side_effect=AssertionError("offline")))
        client = Mock(spec=Ollama, port=11434)
        client.models.return_value = (None, [])
        if local_port:
            client = Ollama(local_port)
            if not client.models()[0]:
                raise RuntimeError("指定端口没有可用的 BGE-M3。")
        server = stack.enter_context(Server(0, Library(client), folder=folder))
        items = seed(server, snapshot) if snapshot else ()
        thread = Thread(target=server.serve_forever, args=(.03,), daemon=True)
        thread.start()
        stack.callback(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}/"
        size = {"width": width, "height": width * 5 // 8}
        if video and Path(video).suffix.lower() == ".mp4":
            p = stack.enter_context(record_page(browser, video, size=size))
            ctx = p.context
        else:
            # Directory inputs are retained for legacy capture scripts which add their own captions.
            opts = dict(record_video_dir=str(video), record_video_size=size) if video else {}
            ctx = browser.new_context(viewport=size, locale="zh-CN", **opts)
            stack.callback(ctx.close)
            p = ctx.new_page()
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
        ctx.add_init_script("""localStorage.setItem('shiye:prefs',
            JSON.stringify({auto:false,feeds:[],generator:'',method:'bm25',limit:3}))""".replace("bm25", "hybrid" if local_port else "bm25"))
        p.set_default_timeout(30000 if local_port else 6000)
        errors = []
        p.on("pageerror", lambda error: errors.append(str(error)))
        yield p, base, server.workspace, items
        p.wait_for_load_state("networkidle")
        assert not errors, errors
        generate.assert_not_called()
        if not feed:
            download.assert_not_called()


def button(page, name):
    return page.get_by_role("button", name=name, exact=isinstance(name, str))


def layout(page):
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), page.url


class Steps:
    def __init__(self, page):
        self.page = page
        self.actions = []
        self.start = time.perf_counter()

    def click(self, loc, name):
        self.actions.append(name)
        loc.click()

    def fill(self, loc, value, name):
        self.actions.append(name)
        loc.fill(value)

    def choose(self, loc, value):
        self.actions.append("复核结果")
        loc.select_option(value)

    def end(self):
        elapsed = time.perf_counter() - self.start
        layout(self.page)
        return {"actions": self.actions, "ms": round(elapsed * 1000)}


def confirm_revision(p, w, s, items):
    _, dex, cold, _ = items
    label = lambda t: p.get_by_label(t, exact=True)
    s.fill(label("研究判断"), NEW, "修改判断")
    s.choose(label("复核结果"), "limit")
    s.fill(label("修改理由"), REASON, "填写理由")
    for it in (dex, cold):
        box = label("选择证据 " + it["title"])
        if not box.is_checked():
            s.click(box, "选择 " + it["title"].split(":")[0])
    s.click(button(p, "检查并确认"), "检查")
    expect(button(p, "确认保存")).to_be_visible()
    assert topic(w)["memories"][0]["revision"] == 1
    s.click(button(p, "确认保存"), "确认保存")
    expect(p.get_by_text(NEW, exact=True).first).to_be_visible()
    s.click(p.locator("summary:visible").filter(has_text=re.compile(r"^(历史版本 2|依据与历史 · 2 版)$")), "历史版本")
    expect(p.locator("details[open] p:visible").filter(has_text=OLD).first).to_be_visible()
    result = s.end()
    if "#space/" in p.url:
        expect(button(p.get_by_role("navigation"), "物理 AI")).to_be_visible()
        expect(p.get_by_role("dialog")).to_have_count(0)
        expect(button(p, "复核并更新判断")).to_have_count(0)
    current, past = topic(w)["memories"][0]["history"]
    assert current["statement"] == NEW and past["statement"] == OLD
    assert {e["id"] for e in current["evidence"]} == {dex["id"], cold["id"]}
    assert [e["id"] for e in past["evidence"]] == [dex["id"]]
    return result


def classic(p, w, s, items, task):
    target = items[-1]
    if task == "concept":
        s.click(button(p, "概念沿革"), "概念沿革")
        s.click(button(p, re.compile("^灵巧操作")), "灵巧操作")
        return check_concept(p, s)
    s.click(button(p, "研究专题"), "研究专题")
    if task == "ask":
        s.click(p.get_by_role("tab", name="具身智能", exact=True), "具身智能")
        s.click(button(p, re.compile("^专题材料 ")), "专题材料")
        s.click(button(p, "向专题材料提问"), "向专题材料提问")
        return check_question(p, w, s, items, True)
    if task == "intake":
        article = p.locator("article").filter(has_text=target["title"])
        s.click(article.get_by_text("查看原始摘要"), "查看原始摘要")
        expect(article.get_by_text(target["summary"], exact=True).last).to_be_visible()
        with p.expect_response("**/api/knowledge/topic/action") as response:
            s.click(button(article.get_by_role("group", name="课题操作 物理 AI"), "收录"), "收录到物理 AI")
        expect(article).to_have_count(0)
        return check_intake(w, s, target, response.value)
    s.click(button(p, re.compile("^研究记忆 ")), "研究记忆")
    expect(p.get_by_text(OLD, exact=True).first).to_be_visible()
    s.click(p.get_by_text("待复核材料 1", exact=True), "待复核材料")
    expect(p.get_by_text(re.compile("contact and alignment errors")).first).to_be_visible()
    s.click(button(p, "更新判断"), "更新判断")
    return confirm_revision(p, w, s, items)


def minimal(p, w, s, items, task):
    nav = p.get_by_role("navigation")
    target = items[-1]
    if task == "ask":
        s.click(button(nav, "具身智能"), "具身智能")
        s.click(button(nav, "知识库"), "知识库")
        s.click(button(p, "向这些资料提问"), "向这些资料提问")
        return check_question(p, w, s, items, False)
    if task == "intake":
        s.click(button(nav, re.compile("^待阅读")), "待阅读")
        article = p.locator("article").filter(has_text=target["title"])
        s.click(article.get_by_text("查看原始摘要"), "查看原始摘要")
        expect(article.get_by_text(target["summary"], exact=True).last).to_be_visible()
        with p.expect_response("**/api/knowledge/topic/action") as response:
            s.click(button(article.get_by_role("group", name="课题操作 物理 AI"), "收录"), "收录到物理 AI")
        expect(article).to_have_count(0)
        return check_intake(w, s, target, response.value)
    s.click(button(nav, re.compile("^物理 AI")), "物理 AI")
    if task == "concept":
        s.click(button(p, CONCEPT), "灵巧操作")
        return check_concept(p, s)
    expect(p.get_by_text(OLD, exact=True).first).to_be_visible()
    # Original same-day snapshot. A shared field alone no longer triggers an alert.
    expect(p.get_by_text("暂无需要复核的新材料。", exact=True)).to_be_visible()
    s.click(button(p.locator(".rs-materials"), re.compile("^COLD:")), "主动查看 COLD 原文")
    expect(p.get_by_role("dialog").get_by_text(re.compile("contact and alignment errors"))).to_be_visible()
    s.click(button(p, "关闭面板"), "关闭面板")
    s.click(button(p, "更新判断"), "手动更新判断")
    return confirm_revision(p, w, s, items)


def check_question(p, w, s, items, legacy):
    if legacy:
        key = "输入问题" if legacy else "向专题材料提问"
        s.fill(p.get_by_label(key, exact=True), FREQUENCY, "填写问题")
        with p.expect_response("**/api/query") as answer:
            s.click(button(p, "提交问题" if legacy else "提问"), "提问")
        s.click(button(p, "查看出处 [1]"), "核实出处")
        dialog = p.get_by_role("dialog", name="报道摘要")
        expect(dialog).to_contain_text("400Hz")
        result = s.end()
        assert answer.value.ok
        assert answer.value.json()["method"] == answer.value.request.post_data_json["method"]
        assert set(answer.value.request.post_data_json["keys"]) == {
            row["item"]["id"] for row in topic(w, "embodied")["materials"]}
        assert answer.value.json()["evidenceStatus"] == "sufficient"
        assert any(x["url"] == items[0]["url"] for x in answer.value.json()["sources"].values())
        p.keyboard.press("Escape")
        p.get_by_label("输入问题", exact=True).fill(SUCCESS)
        with p.expect_response("**/api/query") as reject:
            button(p, "提交问题").click()
        expect(p.get_by_role("heading", name="证据不足", exact=True)).to_be_visible()
        assert reject.value.json()["evidenceStatus"] == "insufficient"
        return result
    s.fill(p.get_by_label("输入问题", exact=True), FREQUENCY, "填写问题")
    with p.expect_response("**/api/knowledge/qa/ask") as answer:
        s.click(button(p, "提交问题"), "提问")
    assert answer.value.ok, answer.value.text()
    payload = answer.value.json()["thread"]
    turn = payload["turns"][-1]
    submitted = answer.value.request.post_data_json
    assert set(submitted["keys"]) == {row["item"]["id"] for row in topic(w, "embodied")["materials"]}
    assert submitted["versions"] == payload["versions"]
    assert turn["status"] == "answered"
    assert turn["method"] == submitted["method"] or (turn["method"] == "bm25" and turn["warnings"]), turn
    evidence = [ev for claim in turn["claims"] for ev in claim["evidence"]]
    assert any(ev["id"] == items[0]["id"] and "400" in ev["excerpt"] for ev in evidence), evidence
    s.click(p.get_by_text("查看引用片段").first, "查看引用片段")
    cited = next(ev for ev in evidence if ev["id"] == items[0]["id"] and "400" in ev["excerpt"])
    s.click(button(p, re.compile(re.escape(cited["title"]) + r".*v" + str(cited["revision"]))), "核实出处")
    dialog = p.get_by_role("dialog", name=cited["title"])
    expect(dialog).to_contain_text("400")
    expect(dialog).to_contain_text("第 " + str(cited["page"]) + " 页")
    result = s.end()
    p.keyboard.press("Escape")
    p.get_by_label("继续追问", exact=True).fill(SUCCESS)
    with p.expect_response("**/api/knowledge/qa/ask") as reject:
        button(p, "提交问题").click()
    assert reject.value.ok, reject.value.text()
    refused = reject.value.json()["thread"]["turns"][-1]
    assert refused["status"] == "insufficient" and not refused["claims"], refused
    expect(p.get_by_text("依据不足", exact=False).last).to_be_visible()
    return result


def check_concept(p, s):
    for note in NOTES:
        expect(p.locator("article p").filter(has_text=note).first).to_be_visible()
    return s.end()


def check_intake(w, s, target, response):
    assert response.ok, response.text()
    result = s.end()
    matching = [it for it in w.store.list_items() if it["url"] == target["url"]]
    assert len(matching) == 1
    for key in ("physical", "embodied"):
        assert any(m["item"]["id"] == matching[0]["id"] for m in topic(w, key)["materials"]), key
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--classic", action="store_true", help="回放原版路径")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--local-port", type=int, help="另测本机 BGE-M3 混合检索，须指定 Ollama 端口")
    parser.add_argument("--width", type=int, choices=(1440, 1280), default=1440)
    tasks = ("intake", "review", "concept", "ask")
    parser.add_argument("--tasks", nargs="+", choices=tasks, default=tasks)
    args = parser.parse_args()
    raw = args.snapshot.read_bytes()
    data = json.loads(raw)
    print("snapshot", hashlib.sha256(raw).hexdigest(), "articles", len(data["articles"]), flush=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for task in args.tasks:
            runs = []
            for _ in range(args.runs):
                with isolated(browser, data, args.width, local_port=args.local_port) as (p, base, w, items):
                    p.goto(base + ("?classic=1" if args.classic else ""), wait_until="networkidle")
                    layout(p)
                    try:
                        result = (classic if args.classic else minimal)(p, w, Steps(p), items, task)
                    except Exception:
                        print(p.url, p.locator("body").inner_text()[:800], flush=True)
                        raise
                    runs.append(result)
            assert runs and all(r["actions"] == runs[0]["actions"] for r in runs)
            print(task, len(runs[0]["actions"]), runs[0]["actions"], [r["ms"] for r in runs],
                  "median", statistics.median(r["ms"] for r in runs), flush=True)
        browser.close()


if __name__ == "__main__":
    main()
