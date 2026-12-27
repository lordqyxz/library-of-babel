"""Check the final reader and collect descriptive length measures without changing any grades."""

from collections import defaultdict
from statistics import median

from playwright.sync_api import sync_playwright

from .analyze import NAMES, materialize
from .protocol import ROOT, folder, read, write
from .verify import navigate, normalize, verified


def check_reader(root):
    data = materialize(root)
    costs = verified(root)
    file = ROOT / "output" / "拾页验收" / "四内核匿名复评.html"
    stats = defaultdict(list)
    sizes = [(1280, 800), (1440, 900)]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for width, height in sizes:
            page = browser.new_page(viewport={"width": width, "height": height}, offline=True)
            page.set_default_timeout(3500)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(file.as_uri())
            if not page.locator("#brief").is_hidden():
                raise AssertionError()
            for r in data:
                key = r["key"]
                navigate(page, key)
                if page.locator("#label").inner_text() != "匿名答复 " + key:
                    raise AssertionError
                page.locator("#baseline summary").click()
                if not page.locator("#old").inner_text():
                    raise AssertionError("Missing old answer")
                page.locator("#baseline summary").click()
                if r["axes"]:
                    m = page.locator(
                        "#new"
                    ).evaluate("""(e)=>({visibleChars:e.innerText.replace(/\\s/g,'').length,
                        refs:e.querySelectorAll(".ref").length,
                        screens:+(e.getBoundingClientRect().height/e.parentElement.clientHeight).toFixed(2)})""")
                    stats[key].append(dict(width=width, **m))
            page.locator("#timer").click()
            page.locator("#timer").click()
            page.locator("#timer").click()
            if "资料操作" not in page.locator("#clock").inner_text():
                raise AssertionError
            page.locator("#reveal").click()
            for r in data:
                key = r["key"]
                navigate(page, key)
                if NAMES[r["engine"]] not in page.locator("#label").inner_text():
                    raise AssertionError("Unmask mismatch")
                if page.locator("#brief tbody tr").count() != 4:
                    raise AssertionError
                if r["axes"]:
                    page.locator("#inspect").click()
                    anchor = read(root / "probes" / (key + ".json"))
                    mark = page.locator("#passages mark")
                    if normalize(mark.inner_text()) != normalize(anchor["needle"]):
                        raise AssertionError("Wrong highlight")
                    if page.locator("#origin").get_attribute("href") != costs[key]["url"]:
                        raise AssertionError("Wrong link")
                    page.locator("#back").click()
                    page.locator("#brief summary").click()
                    if page.locator("#brief li").count() != 10:
                        raise AssertionError("Invalid grades")
                else:
                    if (
                        page.locator("#inspect").count()
                        or "未交出" not in page.locator("#new").inner_text()
                    ):
                        raise AssertionError("Incomplete pair not labelled")
                if page.evaluate(
                    "['body','article','aside'].some(k=>{let x=document.querySelector(k);return x.scrollWidth>x.clientWidth+1})"
                ):
                    raise AssertionError("Horizontal overflow " + key)
            page.locator("#brief tbody button").first.click()
            page.locator("#reveal").click()
            if page.locator("#brief").is_visible():
                raise AssertionError
            if errors:
                raise AssertionError(errors)
            page.close()
        browser.close()
    target = root / "display.json"
    if not target.exists():
        write(target, stats)
    if read(target) != stats:
        raise ValueError("Displayed content has changed")
    for name in NAMES:
        keys = [r["key"] for r in data if r["engine"] == name and r["axes"]]
        if not keys:
            continue
        print(
            name,
            "characters",
            [stats[k][0]["visibleChars"] for k in keys],
            "median",
            median(stats[k][0]["visibleChars"] for k in keys),
            "screens",
            [median(stats[k][i]["screens"] for k in keys) for i in range(2)],
            "actions",
            sum(costs[k]["actions"] for k in keys),
        )


if __name__ == "__main__":
    import sys

    check_reader(folder(sys.argv[1]))
