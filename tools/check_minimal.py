"""拾页极简入口的桌面回归，用临时知识库、合成文件和模拟订阅，不需密钥。"""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.replay_minimal import button, isolated, layout, topic

NAME = "气候观测"
TITLE = "北部测站记录"
FILE = {"name": TITLE + ".md", "mimeType": "text/markdown",
        "buffer": "北部测站记录。观测站使用的采样频率为 50 Hz。标定记录编号 ZHZ-528。".encode()}
EMPTY = {"name": "空文件.txt", "mimeType": "text/plain", "buffer": b""}


def smoke(p, base, w):
    nav = p.get_by_role("navigation")
    p.goto(base, wait_until="networkidle")
    expect(p.get_by_role("heading", name="动态", exact=True)).to_be_visible()
    expect(button(nav, "预测追踪")).to_have_count(0)
    button(p, "收起侧边栏").focus()
    p.keyboard.press("Enter")
    expect(button(p, "展开侧边栏")).to_be_visible()
    layout(p)
    button(p, "展开侧边栏").click()
    button(nav, "添加资料").click()
    with p.expect_file_chooser() as fc:
        button(p, "导入文件").click()
    fc.value.set_files([EMPTY, FILE])
    dialog = p.get_by_role("dialog", name="添加资料")
    expect(dialog).to_contain_text("成功导入 1 份，失败 1 份")
    expect(dialog).to_contain_text(EMPTY["name"])
    p.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    button(nav, "知识库").click()
    expect(button(p, re.compile("^" + TITLE)).first).to_be_visible()
    doc, = w.store.list_items()
    assert doc["kind"] == "file"
    button(nav, "添加关注").click()
    name = p.get_by_label("关注名称", exact=True)
    name.fill("物理 ai")
    button(p, "创建关注").click()
    expect(p.get_by_role("dialog").get_by_role("alert")).to_be_visible()
    name.fill(NAME)
    button(p, "创建关注").click()
    expect(p.get_by_role("main").get_by_role("button", name="研究判断", exact=True)).to_be_visible()
    key = p.url.split("/")[-1]
    assert re.fullmatch(r"user-[a-f0-9]{32}", key)
    assert not topic(w, key)["materials"]
    button(nav, "知识库").click()
    button(nav, "清除关注筛选").click()
    button(p, re.compile("^" + TITLE)).first.click()
    button(p, "关联关注").click()
    with p.expect_response("**/api/knowledge/topic/link") as saved:
        button(p.get_by_role("dialog", name="关联关注"), NAME).click()
    assert saved.value.ok, saved.value.text()
    expect(p.get_by_role("dialog", name="关联关注")).not_to_be_visible()
    if button(p, "关闭面板").is_visible():
        button(p, "关闭面板").click()
    button(nav, NAME).click()
    expect(button(p, re.compile("^" + TITLE)).first).to_be_visible()
    p.wait_for_load_state("networkidle")
    p.reload(wait_until="networkidle")
    expect(p.get_by_role("main")).to_contain_text("关注：" + NAME)
    expect(button(p, re.compile("^" + TITLE)).first).to_be_visible()
    assert [row["item"]["id"] for row in topic(w, key)["materials"]] == [doc["id"]]
    assert len(w.store.list_items()) == 1
    # Cancel a selected follow, verify durable disappearance and old-link safety,
    # then restore the same ID with its explicitly linked material intact.
    p.once("dialog", lambda prompt: prompt.accept())
    cancel = button(nav, "取消关注 " + NAME)
    cancel.focus()
    with p.expect_response("**/api/knowledge/topic/follow") as unfollow:
        cancel.press("Enter")
    assert unfollow.value.ok
    expect(button(nav, NAME)).to_have_count(0)
    expect(p).to_have_url(re.compile(r"#vault$"))
    p.reload(wait_until="networkidle")
    expect(button(nav, NAME)).to_have_count(0)
    topic_requests = []
    def record(req):
        if "/api/knowledge/topic?" in req.url and "id=" + key in req.url:
            topic_requests.append(req.url)
    p.on("request", record)
    p.goto(base + "#space/" + key, wait_until="networkidle")
    expect(p.get_by_role("alert").filter(has_text="已取消关注")).to_be_visible()
    assert not topic_requests, "停用关注的旧地址触发了复核请求"
    button(nav, "添加关注").click()
    with p.expect_response("**/api/knowledge/topic/follow") as follow:
        button(p.get_by_role("dialog", name="添加关注"), "重新关注 " + NAME).click()
    assert follow.value.ok
    expect(p.get_by_role("dialog", name="添加关注")).not_to_be_visible()
    expect(button(nav, NAME)).to_be_visible()
    button(nav, "知识库").click()
    button(nav, NAME).click()
    expect(p).to_have_url(re.compile(r"#vault/" + key))
    expect(button(p, re.compile("^" + TITLE)).first).to_be_visible()
    assert [row["item"]["id"] for row in topic(w, key)["materials"]] == [doc["id"]]
    button(p.get_by_role("main"), "研究判断与关注设置").click()
    button(p, "关注设置").click()
    p.get_by_label("研究问题", exact=True).fill("测站的采样记录是否一致？")
    button(p, "保存设置").click()
    expect(p.get_by_text("测站的采样记录是否一致？", exact=True)).to_be_visible()
    button(p.get_by_role("main"), "返回知识库").click()
    button(nav, "动态").click()
    expect(p).to_have_url(re.compile(r"#inbox/" + key))
    button(p.get_by_role("main"), "更新").click()
    expect(p.get_by_role("alert").first).to_contain_text("订阅来源")
    p.go_back()
    expect(p).to_have_url(re.compile(r"#vault/" + key))
    layout(p)
    p.goto(base + "#topics/all", wait_until="networkidle")
    expect(p.get_by_role("heading", name="动态", exact=True)).to_be_visible()
    p.goto(base + "#topics/physical/materials", wait_until="networkidle")
    expect(p).to_have_url(re.compile(r"#topics/physical"))
    expect(p.get_by_role("main").get_by_role("button", name="研究判断", exact=True)).to_be_visible()
    p.route("**/api/knowledge/stream", lambda r: r.fulfill(status=503, json={"error": "模拟短暂故障"}), times=1)
    p.goto(base + "?test=retry#vault", wait_until="networkidle")
    expect(p.get_by_text("知识库暂不可用。", exact=False)).to_be_visible()
    button(p, "重试").first.click()
    expect(button(p, re.compile("^" + TITLE)).first).to_be_visible()
    layout(p)


def feeds(browser):
    # Same fixed content used by the classic desktop regression, no request to publishers.
    from tools.check_topics import ROWS, RSS
    calls = []

    def download(feed):
        calls.append(feed)
        if feed == "qbitai":
            return RSS
        raise OSError("模拟不可用来源")

    with isolated(browser, feed=download) as (p, base, w, _):
        for key in ("physical", "embodied"):
            data = topic(w, key)["topic"]
            data["feeds"] = ["qbitai", "ithome"]
            w.post("/api/knowledge/topic/settings", data)
        p.goto(base + "#inbox/physical", wait_until="networkidle")
        assert calls == []
        with p.expect_response("**/api/knowledge/topic/refresh") as res:
            button(p, "更新").click()
        assert res.value.ok and sorted(calls) == ["ithome", "qbitai"]
        expect(p.get_by_role("status")).to_contain_text("1 个来源未完整更新")
        button(p.get_by_role("navigation"), "清除关注筛选").click()
        shared = p.locator("article").filter(has_text=ROWS[0][0])
        expect(shared).to_have_count(1)
        expect(shared.get_by_text(ROWS[0][1], exact=False)).to_be_visible()
        button(shared, "跳过").click()
        scope = shared.get_by_role("group", name="选择关注")
        with p.expect_response("**/api/knowledge/topic/action") as dismissed:
            button(scope, "物理 AI").click()
        assert dismissed.value.ok
        expect(shared).to_have_count(1)
        expect(shared.locator(".feed-follows, .feed-follow-names")).to_contain_text("具身智能")
        button(p.get_by_role("group", name="筛选动态"), "已跳过").click()
        skipped = p.locator("article").filter(has_text=ROWS[0][0])
        expect(skipped).to_have_count(1)
        button(skipped, "恢复").click()
        button(p.get_by_role("group", name="筛选动态"), "全部").click()
        shared = p.locator("article").filter(has_text=ROWS[0][0])
        button(shared, "收录").click()
        with p.expect_response("**/api/knowledge/topic/action") as saved:
            button(scope, "具身智能").click()
        assert saved.value.ok
        expect(p.get_by_role("status")).to_contain_text("已收录")
        doc, = w.store.list_items()
        assert doc["url"] == ROWS[0][2]
        assert all(topic(w, key)["materials"][0]["item"]["id"] == doc["id"]
                   for key in ("physical", "embodied"))
        layout(p)


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for width in (1280, 1440):
            with isolated(browser, width=width) as (p, base, w, _):
                smoke(p, base, w)
            print("PASS", width, "empty, keyboard, mixed import, create, link, edit, reload, routes, retry")
        feeds(browser)
        print("PASS manual refresh, partial failure, deduplication, skip, restore, save")
        browser.close()


if __name__ == "__main__":
    main()
