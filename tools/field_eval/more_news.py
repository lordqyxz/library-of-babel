"""Supplement the site index with the top results from dated web queries."""

import re
from html import unescape

from lab import open_news as news

from .collect import cached, exclusions, tags, window
from .protocol import folder, freeze, read, write

RESULTS = [
    [
        1,
        "site:news.mit.edu after:2024-12-31 indoor objects finding everyday items AI system robot home find misplaced objects navigation",
        "https://news.mit.edu/2026/design-software-reimagines-everyday-objects-as-self-aware-devices-1022",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 indoor objects finding everyday items AI system robot home find misplaced objects navigation",
        "https://news.mit.edu/2026/cartesian-helps-retailers-track-their-products-in-real-time-0605",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 indoor objects finding everyday items AI system robot home find misplaced objects navigation",
        "https://news.mit.edu/2021/robot-finds-items-camera-antenna-1005",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 indoor objects finding everyday items AI system robot home find misplaced objects navigation",
        "https://news.mit.edu/2023/augmented-reality-headset-enables-users-see-hidden-objects-0227",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 indoor objects finding everyday items AI system robot home find misplaced objects navigation",
        "https://news.mit.edu/2026/could-ai-tell-you-where-you-left-your-keys-0617",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 robot natural language navigating unfamiliar indoor environments robot navigation language object search",
        "https://news.mit.edu/2023/using-language-give-robots-better-grasp-open-ended-world-1102",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 robot natural language navigating unfamiliar indoor environments robot navigation language object search",
        "https://news.mit.edu/2026/ai-assisted-learning-platform-helps-robots-reason-beyond-literal-commands-1109",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 robot natural language navigating unfamiliar indoor environments robot navigation language object search",
        "https://news.mit.edu/2018/mit-csail-robots-can-pick-any-object-after-inspection-0910",
    ],
    [
        1,
        "site:news.mit.edu after:2024-12-31 robot natural language navigating unfamiliar indoor environments robot navigation language object search",
        "https://news.mit.edu/2019/technique-helps-robots-find-front-door-1104",
    ],
    [
        2,
        "site:news.mit.edu before:2025-01-01 different robots skills robot train multiple robots new robot transfer operations",
        "https://news.mit.edu/2017/mit-csail-teaching-robots-to-teach-other-robots-0510",
    ],
    [
        2,
        "site:news.mit.edu before:2025-01-01 different robots skills robot train multiple robots new robot transfer operations",
        "https://news.mit.edu/2014/robot-101-learning-work-humans",
    ],
    [
        2,
        "site:news.mit.edu before:2025-01-01 different robots skills robot train multiple robots new robot transfer operations",
        "https://news.mit.edu/2025/simulation-based-pipeline-tailors-training-data-dexterous-robots-0711",
    ],
    [
        2,
        "site:news.mit.edu before:2025-01-01 different robots skills robot train multiple robots new robot transfer operations",
        "https://news.mit.edu/2025/new-tool-gives-anyone-ability-to-train-robot-0717",
    ],
    [
        2,
        "site:news.mit.edu before:2025-01-01 different robots skills robot train multiple robots new robot transfer operations",
        "https://news.mit.edu/2022/robotic-deformable-object-0331",
    ],
]


def article(url):
    if not news._ARTICLE.fullmatch(url):
        raise ValueError()
    html = news._html(url)
    title = unescape(re.search(r'property="og:title" content="([^"]+)"', html)[1])
    pub = re.search(r'itemprop="datePublished".{0,260}?datetime="([0-9-]{10})', html, re.S)[1]
    story = news._Story()
    story.feed(html)
    story.close()
    if story.stack or len(story.paragraphs) < 4:
        raise ValueError
    return dict(
        title=title,
        url=url,
        text=" ".join(story.paragraphs)[:600],
        body=story.paragraphs,
        published=pub,
        provider="MIT News",
    )


def expand(root):
    deny = exclusions(root)
    path = root / "more.json"
    if path.exists():
        return read(path)
    for g in read(root / "news-candidates.json"):
        for row in g["items"]:
            deny.update(tags(row))
    results = []
    for t, q, url in RESULTS:
        if not ("2018" <= url.split("/")[3] <= "2026") or tags(dict(url=url)) & deny:
            continue
        row = cached(root, "supplement", url, article)
        if not row or window(row) < 0 or tags(row) & deny:
            continue
        if ("before:" in q) != (window(row) == 0):
            continue
        results.append(dict(topic=t, period=window(row), items=[row]))
        deny.update(tags(row))
    write(path, results)
    return results


if __name__ == "__main__":
    import sys

    root = folder(sys.argv[1])
    freeze(root)
    print("additional", len(expand(root)))
