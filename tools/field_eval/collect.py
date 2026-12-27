"""Acquire a bounded, read-only public field before any research calls."""

import argparse
import itertools
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

from lab import open_arxiv as arxiv
from lab import open_news as news
from lab.academic import identity
from tools.compare_open import get

from .protocol import ROOT, WINDOWS, folder, freeze, now, read, write

PAPERS = (
    (
        "all:warehouse AND all:picking AND all:robot",
        'all:"bin picking" AND all:robot',
        'all:"robotic picking" AND all:objects',
        'all:"order picking" AND all:robot',
        'all:"warehouse picking"',
    ),
    (
        'all:"object goal navigation"',
        'all:"open vocabulary" AND all:navigation AND all:robot',
        'all:"object navigation" AND all:language',
        'all:"objectnav" AND all:robot',
        'all:"language goal" AND all:navigation',
    ),
    (
        'all:"cross-embodiment" AND all:robot',
        'all:"cross embodiment" AND all:manipulation',
        'all:"cross-robot" AND all:manipulation',
        'all:"multi-embodiment" AND all:robot',
        'all:"different robots" AND all:transfer AND all:manipulation',
    ),
)
NEWS = (
    (
        "warehouse robots",
        "robotic picking",
        "picking robots",
        "robot grasp",
        "warehouse automation",
        "robots packing",
        "objects pile",
    ),
    (
        "robot navigation",
        "robot find objects",
        "language navigation",
        "household robots",
        "robot searching",
        "robot locating",
        "navigation unfamiliar",
    ),
    (
        "transfer robot skills",
        "learning multiple robots",
        "generalist robots",
        "robot training",
        "robot manipulation",
        "robot demonstrations",
        "robot learning",
    ),
)
RULES = (
    r"warehouse|grasp|pick(?:s|ing)?\b|sorting|sort objects|packaging|packing|clutter|unload|fulfillment|bin[\s-]",
    r"navigat|object[\s-]goal|object[\s-]nav|object search|find(?:ing|s)? .{0,35}(?:items?|objects?)|locat(?:e|ing|es) .{0,25}objects?|lost items?",
    r"embodiment|robot[\s-]to[\s-]robot|multiple robot|new robot|different robot|cross[\s-]robot|skills?|imitation learning|robot learning|manipulat|robot policy|robotic policies",
)
AR = re.compile(r"(?:arxiv[.:/ ]+(?:org/(?:abs|pdf|html)/)?|^)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)


def tags(item):
    result = set()
    if item.get("title"):
        result.add("t" + identity(item["title"]))
    for k in ("url", "origin", "source", "doi", "id", "title"):
        s = str(item.get(k, ""))
        result.update("a" + i for i in AR.findall(s))
        if s.startswith("https://") or s.startswith("http://"):
            result.add(
                "u" + s.split("?")[0].split("#")[0].rstrip("/").lower().replace("http://", "https://")
            )
    return {sha256(t.encode()).hexdigest() for t in result}


def exclusions(root):
    path = root / "exclusions.json"
    if not path.exists():
        prior = set()

        def walk(obj):
            if isinstance(obj, dict):
                prior.update(tags(obj))
                for v in obj.values():
                    if isinstance(v, (dict, list)):
                        walk(v)
            if isinstance(obj, list):
                for v in obj:
                    walk(v)

        lib = get("knowledge")
        for entry in lib["items"] + lib["archived"]:
            prior.update(tags(entry))
        for p in itertools.chain(
            (ROOT / "tmp").glob("open-terra-*/r*/*/sources.json"),
            (ROOT / "tmp").glob("loop-seven-*/candidates.json"),
        ):
            raw = read(p)
            walk(raw.get("catalog", raw) if isinstance(raw, dict) else raw)
        for p in (ROOT / "docs").rglob("*"):
            if p.suffix in {".json", ".md", ".jsonl", ".csv"}:
                for ident in AR.findall(p.read_text("utf-8-sig", errors="ignore")):
                    prior.update(tags({"id": ident}))
        write(path, dict(created=now(), marks=sorted(prior)))
    return set(read(path)["marks"])


def articles(query):
    params = {"search_query": query, "start": 0, "max_results": 45}
    data = arxiv._download(
        "https://export.arxiv.org/api/query?" + urlencode(params), "application/atom+xml", 3_000_000
    )
    items = []
    for x in ET.fromstring(data).findall(arxiv._ATOM + "entry"):

        def val(k):
            return " ".join(x.findtext(arxiv._ATOM + k, "").split())

        key = val("id").split("/abs/")[-1]
        if not re.fullmatch(r"\d{4}\.\d{4,5}v[1-9][0-9]*", key):
            continue
        first = date.fromisoformat(val("published")[:10]).isoformat()
        version = date.fromisoformat(val("updated")[:10]).isoformat()
        if val("title") and val("summary") and first <= version:
            items.append(
                dict(
                    title=val("title"),
                    url=arxiv._ABS + key,
                    text=val("summary"),
                    published=first,
                    version=version,
                    provider="arXiv",
                )
            )
    return items


def cached(root, group, key, fn):
    name = sha256(key.encode()).hexdigest()[:24]
    path = root / "cache" / group / (name + ".json")
    if path.exists():
        return read(path)["value"]
    for attempt in range(2):
        try:
            value = fn(key)
            write(path, dict(time=now(), key=key, value=value))
            return value
        except (ValueError, RuntimeError, OSError, ET.ParseError) as err:
            if attempt:
                print(group, "unavailable", name, type(err).__name__, flush=True)
            else:
                time.sleep(2)
    return []


def search(root, kind):
    queries, fn = (PAPERS, articles) if kind == "papers" else (NEWS, news.search)
    for q in itertools.chain(*zip(*queries)):
        result = cached(root, kind, q, fn)
        print(kind, q, len(result), flush=True)
        if kind == "news":
            time.sleep(0.4)


def window(row):
    for i, (low, high) in enumerate(WINDOWS):
        if low <= row["published"] <= row.get("version", row["published"]) <= high:
            return i
    return -1


def inventory(root, kind, topic, prior):
    from .archive import ARCHIVE, EXTRA

    queries = PAPERS[topic] + EXTRA[topic] if kind == "papers" else NEWS[topic] + ARCHIVE[topic]
    pools = {
        obj["key"]: obj["value"]
        for p in (root / "cache" / kind).glob("*.json")
        if (obj := read(p))["key"] in queries
    }
    buckets = [[], []]
    avoid = set(prior)
    for group in itertools.zip_longest(*(pools.get(q, []) for q in queries)):
        for row in group:
            if not row or window(row) < 0 or (avoid & tags(row)):
                continue
            text = (row["title"] + " " + row["text"]).casefold()
            if not re.search(RULES[topic], text) or not re.search(
                "robot|embodi|manipulat|gripper|navigat|grasp|warehouse", text
            ):
                continue
            avoid.update(tags(row))
            buckets[window(row)].append(row)
    return buckets


def status(root):
    prior = exclusions(root)
    for k in ("papers", "news"):
        for t in range(3):
            print(k, t, *map(len, inventory(root, k, t, prior)))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("action", nargs="?", default="search")
    a.add_argument("--run", required=True)
    args = a.parse_args()
    root = folder(args.run)
    freeze(root)
    exclusions(root)
    if args.action == "search":
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda k: search(root, k), ("news", "papers")))
    if args.action in ("search", "status"):
        status(root)
    else:
        build(root, args.action)


FOCUS = (
    (
        r"bin[- ]pick|robotic pick|warehouse|order[- ]pick",
        r"grasp|manipulat|pick[- ]and[- ]place|suction|gripper|retriev",
        r"item|object|product|package|sku\b",
        r"novel|unseen|previously unknown|unfamiliar|unknown|variety|diverse|new object",
    ),
    (
        r"object[- ]?nav|object[ -]goal|goal[ -]navigation|object search|finding objects|find objects",
        r"language|textual|open[- ]vocab|vocabulary|description",
        r"indoor|house|home|room|habitat|building|unseen environment",
        r"robot|agent|navigat",
    ),
    (
        r"cross[- ](?:embodiment|robot)|multiple robots|different robot|across robot|multi[- ]embodiment|different embodiment|between robot",
        r"manipulat|grasp|reach|pick|robot arm|dexter|gripper",
        r"transfer|generaliz|generalis|adapt|imitation",
        r"robot|morpholog|embodiment|hardware",
    ),
)


def relevance(t, row):
    text = (row["title"] + " " + row["text"]).lower()
    return sum(
        2 * bool(re.search(pat, text)) + bool(re.search(pat, row["title"].lower())) for pat in FOCUS[t]
    )


def choose(root, kind):
    path = root / (kind + "-candidates.json")
    if path.exists():
        return read(path)
    denied = exclusions(root)
    pools = []
    for t in range(3):
        groups = inventory(root, kind, t, denied)
        for s, group in enumerate(groups):
            ranked = sorted(group, key=lambda r: -relevance(t, r))
            count = 11 if kind == "papers" else 5
            take = []
            for row in ranked:
                if tags(row) & denied:
                    continue
                if kind == "news" and relevance(t, row) < 2:
                    continue
                take.append(row)
                denied.update(tags(row))
                if len(take) == count:
                    break
            if not take:
                raise ValueError(f"Empty field {kind} {t}/{s}")
            pools.append(dict(topic=t, period=s, items=take))
    write(path, pools)
    return pools


def fetch(root, kind):
    from .archive import EXTRA

    if kind == "papers" and not all(
        (root / "cache" / kind / (sha256(q.encode()).hexdigest()[:24] + ".json")).exists()
        for qs in PAPERS + EXTRA
        for q in qs
    ):
        raise ValueError("Paper queries incomplete.")
    groups = choose(root, kind)
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    for group in sorted(groups, key=lambda g: (g["period"], g["topic"])):
        n = 0
        for row in group["items"]:
            fn = arxiv.pages if kind == "papers" else news.read
            val = cached(root, kind + "-text", row["url"], fn)
            if val:
                n += 1
            if kind == "news":
                time.sleep(0.4)
            print(kind, group["topic"], group["period"], n, len(val), flush=True)


def build(root, action):
    if action in ("papers", "news"):
        fetch(root, action)
    else:
        raise ValueError("Unknown action")


if __name__ == "__main__":
    main()
