"""Verify one decisive receipt per anonymous pair using the same desktop browser reader."""

import argparse
import re

from playwright.sync_api import sync_playwright

from .blind import CODES, get_packet, seal
from .protocol import digest, folder, now, read, write
from .reader import render


def normalize(text):
    return " ".join(text.split()).casefold()


def route(root, key, method, location="", hint="", needle="", occurrence=1):
    packet = get_packet(root, key)
    grade = read(root / "ratings" / "audit" / (key + ".json"))["grade"]
    if grade.get("missing"):
        if method != "missing":
            raise ValueError
        return dict(method="missing")
    code = grade["source"]
    if method not in ("open", "jump", "search", "manual", "wrong"):
        raise ValueError
    data = dict(
        method=method, source=code, location=location, hint=hint, needle=needle, occurrence=occurrence
    )
    if method in ("manual", "wrong"):
        if grade["scores"][4] == 2:
            raise ValueError("Unverified direct result.")
        return data
    row = packet["sources"][code]
    label = location.replace("s", "§")
    if not needle or not any(
        normalize(needle) in normalize(p["text"]) for p in row["passages"].get(label, [])
    ):
        raise ValueError("The probe must be contained in the original reading receipt.")
    if method == "open" and (location != "s1" or row["kind"] != "摘要" or row["length"] > 2000):
        raise ValueError("Not a short abstract.")
    if method in ("jump", "search") and (not hint or hint not in packet["new"]):
        raise ValueError("The position or search phrase must actually occur in the update.")
    if not code or code not in packet["new"]:
        raise ValueError("No reference ID in update.")
    return data


def save_probe(root, key, *args):
    proof = route(root, key, *args)
    write(root / "probes" / (key + ".json"), proof)


def navigate(page, key):
    page.locator("#round").select_option(key[0])
    page.locator('[data-slot="' + key[1] + '"]').click()
    if key not in page.locator("#label").inner_text():
        raise AssertionError


def measure(page, key, proof, grade):
    navigate(page, key)
    method = proof["method"]
    if method == "missing":
        return dict(direct=False, actions=0, found=False, text="未交付，无法回查。")
    code = proof["source"]
    buttons = page.locator('#new .ref[data-id="' + code + '"]')
    actions = []
    if buttons.count() > 0:
        buttons.nth(proof["occurrence"] - 1).click()
        actions.append("打开 " + code)
    if method in ("manual", "wrong"):
        note = "原回答缺乏可直达的位置，仍需人工查找。" if method == "manual" else "引文或位置无法核实。"
        return dict(
            direct=False, actions=len(actions), found=False, text="，".join(actions + [note]), path=actions
        )
    if not actions:
        raise ValueError("Missing ID in reader")
    pos = proof["location"]
    scan = 0
    if method == "jump":
        # Traverse a cited range from its first page. Never jump directly to an answer key.
        hint = proof["hint"]
        numbers = [int(n) for n in re.findall(r"\d+", hint)]
        if len(numbers) == 2 and re.search(r"[—–~-]", hint):
            numbers = list(range(numbers[0], numbers[1] + 1))
        if int(pos[1:]) not in numbers:
            raise ValueError("Target outside cited range " + key)
        for number in numbers:
            target = pos[0] + str(number)
            page.locator("#position").select_option(target)
            actions.append("选择第 " + str(number) + (" 页" if pos.startswith("p") else " 段"))
            if target == pos:
                break
            if target.startswith("s"):
                # News is a continuous article, and the next sections are rendered below.
                section = page.locator('#passages section[data-loc="' + pos + '"]')
                scan += section.evaluate(
                    "(n)=>{let i=0;while(n.previousElementSibling){n=n.previousElementSibling;i+=n.innerText.length}return i}"
                )
                section.scroll_into_view_if_needed()
                break
            scan += len(page.locator("#passages section").first.inner_text())
    if method == "search":
        page.locator("#find").fill(proof["hint"])
        page.locator("#find").press("Enter")
        actions += ["填入原答检索词", "查找"]
        for _ in range(20):
            if not page.locator("#passages mark").count():
                break
            if page.locator("#position").input_value() == pos:
                break
            page.locator("#find").press("Enter")
            actions += ["下一处"]
    loc = page.locator('#passages section[data-loc="' + pos + '"]')
    loc.scroll_into_view_if_needed()
    if loc.get_attribute("data-loc") != pos or normalize(proof["needle"]) not in normalize(
        loc.inner_text()
    ):
        raise ValueError("Browser failed to reach recorded receipt for " + key)
    if method == "search" and not page.locator("#passages mark").count():
        raise ValueError("No actual hit")
    direct = grade["scores"][4] == 2 and len(actions) <= 3
    url = page.locator("#origin").get_attribute("href")
    text = (
        " → ".join(actions)
        + "。"
        + ("原答给出的线索可直达证据。" if direct else "需要额外检索或判断位置。")
    )
    return dict(
        direct=direct,
        actions=len(actions),
        found=True,
        text=text,
        path=actions,
        url=url,
        position=pos,
        precedingChars=scan,
        source=code,
    )


def audit(root):
    if (root / "reveal.json").exists():
        raise ValueError("Do not modify probes after unblinding.")
    sealed = seal(root, "audit")
    reader = render(root)
    path = root / "browser.json"
    result = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for width, height in [(1440, 900), (1280, 800)]:
            page = browser.new_page(viewport={"width": width, "height": height}, offline=True)
            page.set_default_timeout(3800)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(reader.as_uri())
            if not page.locator("#reveal").is_hidden():
                raise AssertionError
            for k in CODES:
                grade = read(root / "ratings" / "audit" / (k + ".json"))["grade"]
                evidence = read(root / "probes" / (k + ".json"))
                observed = measure(page, k, evidence, grade)
                if k in result and result[k] != observed:
                    raise AssertionError("Desktop size mismatch")
                result[k] = observed
                if page.evaluate(
                    "['body','article','aside'].some(k=>{let x=document.querySelector(k);return x.scrollWidth>x.clientWidth+1})"
                ):
                    raise AssertionError("Horizontal overflow " + k)
            if errors:
                raise AssertionError(errors)
            page.close()
        browser.close()
    info = dict(
        results=result,
        audit=sealed,
        probes={k: digest(root / "probes" / (k + ".json")) for k in CODES},
        reader=digest(reader),
    )
    if not path.exists():
        write(path, dict(time=now(), info=info))
    if read(path)["info"] != info:
        raise ValueError("Browser drift")
    print("Browser checks", len(result) * 2, "sealed", digest(path))


def verified(root):
    path = root / "browser.json"
    stored = read(path)
    info = stored["info"]
    if (root / "reveal.json").exists() and stored["time"] > read(root / "reveal.json")["time"]:
        raise ValueError("Late browser evidence")
    if info["audit"] != seal(root, "audit") or info["probes"] != {
        k: digest(root / "probes" / (k + ".json")) for k in CODES
    }:
        raise ValueError("Changed receipt")
    if info["reader"] != digest(root / "anonymous.html"):
        raise ValueError("Reader changed")
    return info["results"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("run")
    args = cli.parse_args()
    audit(folder(args.run))
