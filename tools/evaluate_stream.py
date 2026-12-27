"""在本机复放 2026-12-27 的真实订阅和四份 PDF。只操作临时库，不联网。"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.evaluate_topics import load_articles, valid_snapshot
from tools.replay_minimal import button, isolated, layout

PAPERS = {
    "2612.41454v1": ("2e6c31299b70f132", 38),
    "2612.41448v1": ("b4e4b15d2dccdb5f", 26),
    "2612.41209v1": ("1ecc04b635fc20d0", 22),
    "2612.40788v1": ("ad68e3416c707150", 19),
}
AWKN = "2612.41209v1"
NEWS = ("https://www.ithome.com/1/048/206.htm", "https://spectrum.ieee.org/wheeled-humanoid-robot")
# 仅用于检验既有观点和引用的可达性，不参与来源匹配或模型评分。
NOTE = "评估人形机器人的长任务时，先分阶段核对拿起、搬运和放置。总成功率相同，失败环节仍可能不同。"


def seed(workspace, snapshot, folder):
    rows = {a["url"]: a for a in snapshot["articles"]}
    load_articles(workspace.news.ledger, snapshot["articles"])
    stream = workspace.get("/api/knowledge/stream", {})
    counts = {v["topic"]["id"]: len(v["candidates"]) for v in stream["views"]}
    unique = {a["id"]: a for v in stream["views"] for a in v["candidates"]}
    files = {}
    ids = {}
    for code, (prefix, total) in PAPERS.items():
        row = rows["https://arxiv.org/abs/" + code]
        pdf = folder / (code + ".pdf")
        content = pdf.read_bytes()
        if not sha256(content).hexdigest().startswith(prefix):
            raise ValueError("样本版本或内容有变化 " + code)
        item = workspace.upload(pdf.name, content, "默认空间")["item"]
        assert len(item["pages"]) == total
        # 与文件编辑页相同，仅补录元数据。保留原文件名和提取的所有页。
        files[code] = workspace.store.update(item["id"], title=row["title"], tags=[], space=item["space"],
                                             revision=item["revision"], published=row["published"][:10])
        ids[code] = row["id"]
    paper = files[AWKN]
    for url in NEWS:
        saved = workspace.post("/api/knowledge/topic/action", {
            "id": "embodied", "revision": 1, "action": "save", "article": rows[url]["id"]})["item"]
        workspace.store.link(paper["id"], saved["id"])
    page = paper["pages"][1]["text"]
    excerpt = page[page.index("One never lifts"):page.index(" [6, 27, 28]")]
    workspace.post("/api/knowledge/topic/memory", {
        "id": "embodied", "revision": 1, "impact": "initial", "statement": NOTE,
        "evidence": [{"id": paper["id"], "revision": paper["revision"], "page": 2, "excerpt": excerpt}]})
    after = workspace.get("/api/knowledge/stream", {})
    assert not after["failed"]
    for code, file in files.items():
        pair = {("item", file["id"]), ("candidate", ids[code])}
        assert any(pair == {(m["kind"], m["id"]) for m in group["members"]}
                   for group in after["groups"]), code
    metrics = dict(raw=len(rows), matched=counts, unique=len(unique), initial_groups=len(stream["groups"]),
                   preprints=sum(a["feed"] == "arxiv_ro" for a in unique.values()),
                   groups=len(after["groups"]), sources=sum(len(g["members"]) for g in after["groups"]),
                   pages=sum(len(f["pages"]) for f in files.values()))
    return paper, metrics


def replay(browser, snapshot, folder, width, previous):
    with ExitStack() as stack:
        if previous:
            assert (previous / "index.html").is_file()
            stack.enter_context(patch("lab.server.WEB", previous.resolve()))
        for module in ("lab.topics", "lab.newsroom", "lab.workspace", "lab.server"):
            stack.enter_context(patch(module + ".today", return_value=snapshot["asOf"]))
        page, base, w, _ = stack.enter_context(isolated(browser, width=width))
        paper, metrics = seed(w, snapshot, folder)
        requests = []
        page.on("request", lambda r: requests.append(r.url) if r.url.startswith(base + "api/") else None)
        page.add_init_script("window.clicks = 0; document.addEventListener('click', () => window.clicks++, true)")
        nav = page.get_by_role("navigation")
        page.goto(base + "#inbox", wait_until="networkidle")
        metrics.update(width=width, previous=bool(previous), startup_requests=len(requests))
        expect(page.get_by_text(paper["title"], exact=True).first).to_be_visible()
        row = page.locator("article").filter(has_text="AWKN-Mark")
        if previous:
            button(nav, "知识库").click()
            page.get_by_text(paper["title"], exact=True).first.click()
        else:
            expect(row).to_contain_text(NOTE)
            expect(row).to_contain_text("22 页")
            button(row, "查看相关文件").click()
        expect(page.get_by_label("跳到原文页码")).to_be_visible()
        expect(page.get_by_role("heading", name=paper["title"], exact=True)).to_be_visible()
        metrics["open_pdf_clicks"] = page.evaluate("window.clicks")
        page.goto(base + "?replay=evidence#inbox", wait_until="networkidle")
        # 已知正确方向，直接走旧版最短路径。两端均不计滚动和阅读。
        if previous:
            nav.get_by_role("button", name=re.compile("具身智能")).first.click()
            page.locator("summary").filter(has_text="依据与历史").first.click()
            target = page.locator("details[open]").filter(has_text="依据与历史").first
        else:
            button(row, "查看脉络").click()
            page.locator(".trace-judgment").filter(has_text=NOTE).click()
            target = page.locator(".trace-detail")
        expect(target).to_contain_text("One never lifts")
        expect(target).to_contain_text("第 2 页")
        metrics["evidence_clicks"] = page.evaluate("window.clicks")
        layout(page)
        if not previous:
            button(page, "返回").click()
            expect(row).to_be_in_viewport()
            first = page.locator("article").filter(has_text="川崎重工")
            button(first, "查看脉络").click()
            expect(page.locator(".trace-center")).to_contain_text("川崎重工")
            expect(page.locator(".trace-related").filter(has_text="AWKN-Mark")).to_contain_text("手动关联")
            expect(page.locator(".trace-judgment")).to_contain_text(NOTE)
            layout(page)
            button(nav, "物理 AI").click()
            expect(page.locator(".trace-scope")).to_contain_text("物理 AI")
            expect(page.locator(".trace-network")).not_to_contain_text("川崎重工")
            button(nav, "知识库").click()
            expect(page.get_by_role("main")).not_to_contain_text("川崎重工")
            button(nav, "具身智能").click()
            expect(page.get_by_role("main")).to_contain_text("川崎重工")
            layout(page)
        page.goto(base + "?replay=scope#inbox", wait_until="networkidle")
        with page.expect_response("**/api/knowledge/topic/action") as skipped:
            if previous:
                button(row.get_by_role("group", name="课题操作 物理 AI"), "跳过").click()
            else:
                button(row, "跳过").click()
                button(row.get_by_role("group", name="选择关注"), "物理 AI").click()
        assert skipped.value.ok
        # Both builds finish reloading their catalog before acknowledging the action.
        expect(page.get_by_role("status")).to_contain_text("已跳过")
        metrics["skip_one_scope_clicks"] = page.evaluate("window.clicks")
        views = w.get("/api/knowledge/stream", {})["views"]
        assert {v["topic"]["id"] for v in views if any(
            item["url"].endswith(AWKN) for item in v["dismissed"])} == {"physical"}
        assert {v["topic"]["id"] for v in views if any(
            item["url"].endswith(AWKN) for item in v["candidates"])} == {"embodied"}
        print(json.dumps(metrics, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("papers", type=Path)
    parser.add_argument("--previous", type=Path, help="可选，旧版 lab/workspace_static 副本")
    args = parser.parse_args()
    snapshot = valid_snapshot(json.loads(args.snapshot.read_text(encoding="utf-8-sig")))
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for width in (1440, 1280):
            for static in ([None, args.previous] if args.previous else [None]):
                replay(browser, snapshot, args.papers, width, static)
        browser.close()


if __name__ == "__main__":
    main()
