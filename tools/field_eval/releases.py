"""Publisher search results. Store only public URLs and terms, not prewritten answers."""

import re
import time
from datetime import datetime
from urllib.parse import urlsplit

from lab.open_news import _html

from .collect import exclusions, tags, window
from .protocol import folder, freeze, read, write

RESULTS = [
    [
        0,
        "site:aboutamazon.com/news/operations warehouse robot picking products items 2022 OR 2023 OR 2024",
        "https://www.aboutamazon.com/news/operations/amazon-introduces-sparrow-a-state-of-the-art-robot-that-handles-millions-of-diverse-products",
    ],
    [
        0,
        "site:aboutamazon.com/news/operations warehouse robot picking products items 2022 OR 2023 OR 2024",
        "https://www.aboutamazon.com/news/operations/amazon-unveils-titan-fulfillment-center-robot",
    ],
    [
        0,
        "site:aboutamazon.com/news/operations warehouse robot picking products items 2022 OR 2023 OR 2024",
        "https://www.aboutamazon.com/news/operations/amazon-robotics-cool-facts",
    ],
    [
        0,
        "site:aboutamazon.com/news/operations warehouse robot picking items 2025 OR 2026",
        "https://www.aboutamazon.com/news/operations/amazon-vulcan-robot-pick-stow-touch",
    ],
    [
        0,
        "site:aboutamazon.com/news/operations warehouse robot picking items 2025 OR 2026",
        "https://www.aboutamazon.com/news/operations/new-amazon-robots-delivery-station",
    ],
    [
        0,
        "site:aboutamazon.com/news/operations warehouse robot picking items 2025 OR 2026",
        "https://www.aboutamazon.com/news/operations/amazon-robotics-robots-fulfillment-center",
    ],
    [
        1,
        "site:ai.meta.com/blog robots navigate new rooms finding objects language navigation 2022 OR 2023 OR 2024",
        "https://ai.meta.com/blog/robots-learning-video-simulation-artificial-visual-cortex-vc-1/",
    ],
    [
        1,
        "site:ai.meta.com/blog robots navigate new rooms finding objects language navigation 2022 OR 2023 OR 2024",
        "https://ai.meta.com/blog/new-research-helps-ai-navigate-unfamiliar-indoor-3d-spaces/",
    ],
    [
        1,
        "site:ai.meta.com/blog robots navigate new rooms finding objects language navigation 2022 OR 2023 OR 2024",
        "https://ai.meta.com/blog/habitat-3-socially-intelligent-robots-siro/",
    ],
    [
        1,
        "site:ai.meta.com/blog home robots indoor navigation searching object robot language 2025 OR 2026",
        "https://ai.meta.com/blog/meta-fair-updates-perception-localization-reasoning/",
    ],
    [
        1,
        "site:ai.meta.com/blog home robots indoor navigation searching object robot language 2025 OR 2026",
        "https://ai.meta.com/blog/assistive-robotics-university-of-pittsburgh-sam-dino/",
    ],
    [
        1,
        "site:ai.meta.com/blog home robots indoor navigation searching object robot language 2025 OR 2026",
        "https://ai.meta.com/blog/machine-intelligence-research-new-models",
    ],
    [
        1,
        "site:research.google/blog robots navigation indoor find objects language quadruped 2024 OR 2025",
        "https://research.google/blog/label/",
    ],
    [
        1,
        "site:research.google/blog robots navigation indoor find objects language quadruped 2024 OR 2025",
        "https://research.google/blog/google-research-at-google-io-2025/",
    ],
    [
        1,
        "site:research.google/blog robots navigation indoor find objects language quadruped 2024 OR 2025",
        "https://research.google/blog/geospatial-reasoning-unlocking-insights-with-generative-ai-and-multiple-foundation-models/",
    ],
    [
        2,
        "site:deepmind.google/blog learning multiple robots cross embodiment different robots manipulation 2023 OR 2024",
        "https://deepmind.google/blog/scaling-up-learning-across-many-different-robot-types/",
    ],
    [
        2,
        "site:deepmind.google/blog learning multiple robots cross embodiment different robots manipulation 2023 OR 2024",
        "https://deepmind.google/blog/robocat-a-self-improving-robotic-agent/",
    ],
    [
        2,
        "site:deepmind.google/blog learning multiple robots cross embodiment different robots manipulation 2023 OR 2024",
        "https://deepmind.google/blog/advances-in-robot-dexterity/",
    ],
    [
        2,
        "site:deepmind.google/blog robots transfer across different embodiments manipulation 2025 OR 2026",
        "https://deepmind.google/blog/gemini-robotics-15-brings-ai-agents-into-the-physical-world/",
    ],
    [
        2,
        "site:deepmind.google/blog robots transfer across different embodiments manipulation 2025 OR 2026",
        "https://deepmind.google/blog/gemini-robotics-2-brings-whole-body-intelligence-to-robots/",
    ],
    [
        2,
        "site:deepmind.google/blog robots transfer across different embodiments manipulation 2025 OR 2026",
        "https://deepmind.google/blog/gemini-robotics-on-device-brings-ai-to-local-robotic-devices/",
    ],
]
SITES = {
    "www.aboutamazon.com": "Amazon",
    "ai.meta.com": "Meta AI",
    "deepmind.google": "Google DeepMind",
    "research.google": "Google Research",
}


def retrieve(root):
    for i, (topic, q, url) in enumerate(RESULTS):
        target = root / "cache" / "publishers" / f"{i}.json"
        if target.exists():
            continue
        if urlsplit(url).hostname not in SITES:
            raise ValueError
        try:
            data = _html(url)
            write(target, dict(index=i, url=url, html=data))
            print(i, len(data), flush=True)
        except ValueError as ex:
            print(i, str(ex), flush=True)
        time.sleep(0.6)


def extract(root):
    from playwright.sync_api import sync_playwright

    from .collect import relevance

    out = root / "press.json"
    if out.exists():
        return read(out)
    result = []
    seen = exclusions(root)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        context = browser.new_context(java_script_enabled=False, offline=True, service_workers="block")
        page = context.new_page()
        page.route("**/*", lambda route: route.abort())
        for i, (topic, q, url) in enumerate(RESULTS):
            pub = SITES[urlsplit(url).hostname]
            src = root / "cache" / "publishers" / f"{i}.json"
            if pub == "Google Research" or not src.exists():
                continue
            if read(src)["url"] != url:
                raise ValueError
            h = read(src)["html"]
            page.set_content(h, wait_until="domcontentloaded")
            title = page.title().strip()
            dates = []
            if pub == "Amazon":
                selector = ".ArticlePage-articleBody article .contentItem-role-text, .ArticlePage-articleBody article li"
                dates = [
                    s[:10]
                    for s in page.locator(".published__date time").evaluate_all(
                        "items=>items.map(e=>e.getAttribute('datetime'))"
                    )
                ]
            if pub == "Meta AI":
                selector = "p:not(footer p):not(nav p)"
                m = re.search(r">([A-Za-z]+ \d{1,2}, 20\d\d)<", h)
                if m:
                    dates = [datetime.strptime(m[1], "%B %d, %Y").date().isoformat()]
            if pub == "Google DeepMind":
                selector = "main .rich-text p[data-block-key],main .rich-text li"
                dates = re.findall(r'"date(?:Published|Modified)":\s*"([0-9-]{10})', h)
            if not dates or dates[0] > dates[-1] or not title:
                continue
            body = []
            for raw in page.locator(selector).all_text_contents():
                s = " ".join(raw.split())
                if len(s) >= 45 and s not in body:
                    body.append(s)
            row = dict(
                title=title,
                url=url,
                text=" ".join(body)[:900],
                body=body,
                published=dates[0],
                version=dates[-1],
                provider=pub,
            )
            if window(row) < 0 or len(body) < 4 or relevance(topic, row) < 2 or seen & tags(row):
                continue
            result.append(dict(topic=topic, period=window(row), items=[row]))
            seen.update(tags(row))
        browser.close()
    write(out, result)
    return result


if __name__ == "__main__":
    import sys

    root = folder(sys.argv[1])
    freeze(root)
    retrieve(root)
    print("retained", len(extract(root)))
