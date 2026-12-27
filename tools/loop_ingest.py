"""Browser tools for a research-loop comparison on one local 拾页 workspace."""

from __future__ import annotations

from datetime import date
from hashlib import sha256
import re
from urllib.parse import quote


def _origin(base):
    base = base.rstrip("/")
    if not re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}", base):
        raise ValueError("只允许本机拾页工作区。")
    return base


def _api(page, base, path="", data=None):
    response = page.request.fetch(
        base + "/api/knowledge" + path,
        method="GET" if data is None else "POST",
        data=data,
        headers={"X-Lab": "1", "Origin": base},
        max_redirects=0,
        timeout=60_000,
    )
    try:
        result = response.json()
        if not response.ok:
            raise ValueError(result.get("error", "拾页请求失败。"))
        return result
    finally:
        response.dispose()


def _text(item):
    return "\n".join(p["text"].strip() for p in item["pages"]).replace("\r\n", "\n")


def _summary(item, created):
    return {k: item[k] for k in ("id", "revision", "title")} | {"created": created}


def _existing(page, base, catalog, title, name, text):
    # Only fetch details for matching names or matching catalog excerpts.
    excerpt = " ".join(text.split())[:180]
    match = None
    for row in catalog["items"] + catalog["archived"]:
        named = row["title"] in (name, title) or row["source"] == name
        if not named and (row["kind"] != "file" or row["excerpt"] != excerpt):
            continue
        item = _api(page, base, "/item?id=" + quote(row["id"], safe=""))["item"]
        if _text(item) != text:
            if named:
                raise ValueError("同名资料内容不同，已停止导入。")
            continue
        if item["archived"]:
            raise ValueError("相同内容已归档，请先检查原资料。")
        match = _summary(item, False)
    return match


def import_paper(page, base: str, title: str, body: str, published: str) -> dict:
    """Use the desktop file chooser. Only a proven new upload may be edited."""
    base = _origin(base)
    title = title.strip()
    if not title or len(title) > 400 or re.search(r"[\x00-\x1f\x7f]", title):
        raise ValueError("请提供有效的单行标题。")
    if published and date.fromisoformat(published).isoformat() != published:
        raise ValueError("发表日期应为 YYYY-MM-DD。")
    text = body.removeprefix("\ufeff").strip().replace("\r\n", "\n")
    if not text or "\f" in text:
        raise ValueError("请提供非空的单页 Markdown。")
    name = "paper-" + sha256(title.encode()).hexdigest()[:24] + ".md"
    page.goto(base + "/#vault", wait_until="domcontentloaded")
    catalog = _api(page, base)
    if existing := _existing(page, base, catalog, title, name, text):
        return existing

    page.get_by_role("navigation").get_by_role("button", name="添加资料", exact=True).click()
    dialog = page.get_by_role("dialog", name="添加资料")
    with page.expect_file_chooser() as chooser:
        dialog.get_by_role("button", name="导入文件", exact=True).click()
    target = base + "/api/knowledge/import?name=" + name + "&"
    # The UI only consumes error bodies. Forward the genuine upload once, keeping
    # the server's receipt before the browser can discard the unread success body.
    receipt = {}

    def forward(route):
        response = route.fetch(max_redirects=0, timeout=60_000)
        try:
            receipt.update(response.json())
            route.fulfill(response=response)
        finally:
            response.dispose()

    pattern = re.compile("^" + re.escape(target))
    page.route(pattern, forward)
    try:
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.startswith(target)) as upload:
            chooser.value.set_files({"name": name, "mimeType": "text/markdown", "buffer": body.encode()})
    finally:
        page.unroute(pattern, forward)
    result = receipt
    if not upload.value.ok:
        # Another run can win the database's atomic content uniqueness check.
        if existing := _existing(page, base, _api(page, base), title, name, text):
            return existing
        raise ValueError(result.get("error", "导入失败。"))
    item = result["item"]
    previous = {r["id"] for r in catalog["items"] + catalog["archived"]}
    if (
        result.get("added") != 1
        or item["id"] in previous
        or item["revision"] != 1
        or item["kind"] != "file"
        or item["source"] != name
        or item["title"] != name
        or _text(item) != text
    ):
        raise RuntimeError("导入回执不匹配，未更新资料。")
    updated = _api(
        page,
        base,
        "/update",
        {
            "id": item["id"],
            "revision": 1,
            "title": title,
            "published": published,
            "space": item["space"],
            "tags": item["tags"],
        },
    )["item"]
    if (
        updated["id"] != item["id"]
        or updated["title"] != title
        or updated["published"][:10] != published
        or _text(updated) != text
    ):
        raise RuntimeError("资料保存后未通过复查。")
    # The page keeps this dialog locked while refreshing its catalog.
    dialog.get_by_text("成功导入 1 份", exact=False).wait_for(state="visible")
    page.keyboard.press("Escape")
    dialog.wait_for(state="detached")
    return _summary(updated, True)


def ask(page, base: str, item: dict, question: str, generator: str, thread_id: str = "") -> dict:
    """Submit the same version-bound request as Conversation, then show its answer."""
    base = _origin(base)
    if not isinstance(generator, str) or not generator.strip():
        raise ValueError("必须指定模型。")
    keys = [item["id"]]
    versions = {item["id"]: item["revision"]}
    payload = {
        "keys": keys,
        "versions": versions,
        "generator": generator,
        "cloudConfirmed": True,
        "method": "hybrid",
        "limit": 5,
        "query": question.strip(),
    }

    def check(thread):
        if (
            thread["keys"] != keys
            or thread["versions"] != versions
            or thread.get("stale")
            or (thread_id and thread["id"] != thread_id)
            or not thread["turns"]
            or any(turn["generator"] != generator for turn in thread["turns"])
        ):
            raise ValueError("会话范围、版本或模型不匹配。")

    previous = []
    if thread_id:
        prior = _api(page, base, "/qa?id=" + quote(thread_id, safe=""))["thread"]
        check(prior)
        previous = prior["turns"]
        payload.update(threadId=thread_id, parentId=previous[-1]["id"])
    if not page.url.startswith(base + "/"):
        page.goto(base + "/#vault", wait_until="domcontentloaded")
    result = page.evaluate(
        """async data => {
        const response = await fetch('/api/knowledge/qa/ask', {
            method: 'POST', mode: 'same-origin', redirect: 'error',
            headers: {'Content-Type': 'application/json', 'X-Lab': '1'},
            body: JSON.stringify(data), signal: AbortSignal.timeout(540000)
        })
        return await response.json()
    }""",
        payload,
    )
    if "thread" not in result:
        raise ValueError(result.get("error", "问答失败。"))
    thread = result["thread"]
    check(thread)
    if len(thread["turns"]) != len(previous) + 1 or thread["turns"][-1]["query"] != payload["query"]:
        raise RuntimeError("未找到本轮回答。")
    target = base + "/#answer//" + quote(thread["id"], safe="")
    if page.url != target:
        page.goto(target, wait_until="domcontentloaded")
    # Subsequent turns use the same hash and the UI has no change event.
    page.reload(wait_until="domcontentloaded")
    page.get_by_text(payload["query"], exact=True).first.wait_for(state="visible", timeout=20_000)
    return thread
