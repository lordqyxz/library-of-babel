"""Replay the two-stage active review evaluation using public, pinned arXiv v1 abstracts."""
import argparse
import hashlib
import html
import json
from email.utils import parsedate_to_datetime
from pathlib import Path
import re
import sys
import tempfile
import time
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server

TOPICS = ("physical", "embodied")
FILES = ("review.py", "active_review.py", "topic_memory.py", "workspace.py")


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def manifest(batch):
    data = read(ROOT / "docs" / "fixtures" / f"review-{batch}.json")
    raw = json.dumps(data["plan"], indent=2, ensure_ascii=False)
    assert any(sha(raw + suffix) == data["planSha256"] for suffix in ("", "\n", "\r\n"))
    return data


def download(code):
    def clean(txt):
        return " ".join(html.unescape(re.sub(r"<[^>]*>", "", txt)).split())

    url = "https://arxiv.org/abs/" + code + "v1"
    query = Request(url, headers={"User-Agent": "Shiye/1.0 (educational reading; abstract metadata)"})
    try:
        with urlopen(query, timeout=25) as response:
            if response.geturl() != url:
                raise ValueError("Expected the pinned v1 abstract page.")
            doc = response.read(1_000_000).decode()
    finally:
        time.sleep(3.1)
    title = clean(re.search(r'(?s)<h1 class="title[^"]*"[^>]*>(.*?)</h1>', doc)[1])
    abstract = clean(re.search(r'(?s)<blockquote class="abstract[^"]*?"[^>]*>(.*?)</blockquote>', doc)[1])
    history = re.search(r'(?s)<div class="submission-history">(.*?)</div>', doc)[1]
    stamp = re.search(r"\[v1\]\s*</strong>\s*([^<(]+?)\s*UTC", history)[1]
    return dict(id=code, title=title.removeprefix("Title:").strip(), version="v1", url=url,
                text=abstract.removeprefix("Abstract:").strip(),
                published=parsedate_to_datetime(stamp.strip() + " +0000").isoformat())


def sources(data, codes, cache, fetch=False):
    result = {}
    for code in codes:
        if not re.fullmatch(r"[0-9]{4}\.[0-9]{5}", code):
            raise ValueError(code)
        file = cache / (code + ".json")
        meta = data["sources"][code]
        if not file.exists() and not fetch:
            raise FileNotFoundError(f"{file} missing. Use --download to fetch pinned abstracts.")
        row = read(file) if file.exists() else download(code)
        if (row["id"] != code or row["version"] != "v1" or row["published"] != meta["date"]
                or row["url"] != meta["url"] or row["title"] != meta["title"]
                or sha(row["text"]) != meta["sha256"]):
            raise ValueError(f"Different source for {code}. Stopping without substitution.")
        if not file.exists():
            cache.mkdir(exist_ok=True, parents=True)
            file.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        result[code] = row
    return result


def ingest(w, key, records):
    for code, row in records.items():
        item = w.store.create(kind="news", title=row["title"], pages=[(1, row["text"])], tags=[],
                              space="公开文献", source="arXiv · " + code + "v1", url=row["url"],
                              origin="arxiv:" + code, published=row["published"])
        w.topics.associate(key, item["id"])


def view(w, key):
    return w.get("/api/knowledge/topic", {"id": [key], "compact": ["1"]})


def inspect(result, records):
    def checked(ev):
        code = ev["url"].split("/")[-1].removesuffix("v1")
        assert ev["page"] == ev["revision"] == 1 and ev["url"] == records[code]["url"]
        assert ev["excerpt"] and ev["excerpt"] in records[code]["text"]
        return code

    observed = {}
    for row in result["proposals"] + result["memories"]:
        if "history" in row:
            assert len(row["history"]) == row["revision"] == 1
            latest = row["history"][0]
            evidence = latest["evidence"][0]
        else:
            latest, evidence = row, row["evidence"]
        code = checked(evidence)
        assert code not in observed and latest["statement"] in records[code]["text"]
        alerts = {}
        for ev in row["pending"]:
            target = checked(ev)
            assert target not in alerts and records[target]["published"] > records[code]["published"]
            alerts[target] = {k: ev[k] for k in ("match", "signal", "priority", "excerpt")}
        observed[code] = {"statement": latest["statement"], "pending": alerts}
    return observed


def replay(key, data, cache, fetch, adopt):
    plan = data["plan"][key]
    with tempfile.TemporaryDirectory() as tmp, patch("lab.topics.today", return_value="2026-12-27"):
        folder = Path(tmp)
        (folder / "initialized").touch()
        with Server(0, Library(Mock(spec=Ollama, port=11434)), folder=folder) as server:
            w = server.workspace
            records = sources(data, plan["old"], cache, fetch)
            assert all(r["published"][:10] <= data["plan"]["cutoff"] for r in records.values())
            ingest(w, key, records)
            first = view(w, key)
            assert not first["memories"]
            old = inspect(first, records)
            frozen = {code: sha(r["statement"]) for code, r in old.items()}
            if adopt:
                # This is a separate simulation. Preserve every extracted statement verbatim.
                for p in first["proposals"]:
                    ev = {k: p["evidence"][k] for k in ("id", "revision", "page", "excerpt")}
                    w.post("/api/knowledge/topic/memory", {
                        "id": key, "revision": first["topic"]["revision"], "impact": "initial",
                        "statement": p["statement"], "evidence": [ev]})
            history = {m["id"]: m["history"] for m in view(w, key)["memories"]}
            assert len(history) == (len(old) if adopt else 0)
            later = sources(data, plan["later"], cache, fetch)
            assert all(r["published"][:10] > data["plan"]["cutoff"] for r in later.values())
            ingest(w, key, later)
            records.update(later)
            final = view(w, key)
            assert len(w.store.list_items()) == len(final["materials"]) == len(records)
            assert history == {m["id"]: m["history"] for m in final["memories"]}
            current = inspect(final, records)
            assert frozen == {code: sha(r["statement"]) for code, r in current.items() if code in plan["old"]}
            return old, current


def score(plan, before, after):
    old, later = plan["old"], plan["later"]
    reference = {(old[i], later[j]) for i, j in plan["links"]}
    alerts = {(a, b): ev for a, item in after.items() for b, ev in item["pending"].items()}
    cross = {(a, b) for a, b in alerts if a in old and b in later}
    return {
        "oldStatementSha256": {code: sha(before[code]["statement"]) for code in sorted(before)},
        "hits": sorted(cross & reference), "misses": sorted(reference - cross),
        "unlisted": sorted(cross - reference), "sameBatch": sorted(set(alerts) - cross),
        "control": sorted(pair for pair in alerts if later[plan["control"]] in pair),
        "alerts": [dict(source=a, target=b, signal=ev["signal"], priority=ev["priority"],
                        excerptSha256=sha(ev["excerpt"])) for (a, b), ev in sorted(alerts.items())],
    }


def main():
    if not __debug__:
        raise RuntimeError("This evaluation requires Python assertions. Run without -O.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=("a", "b", "c"), default="c")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--download", action="store_true", help="Fetch missing v1 abstract pages from arxiv.org")
    parser.add_argument("--verify", action="store_true", help="Compare the whole result with the recorded v4 run")
    parser.add_argument("--verify-results", action="store_true",
                        help="Compare every output and report changes to implementation hashes separately")
    args = parser.parse_args()
    data = manifest(args.batch)
    cache = args.cache or ROOT / "tmp" / ("review-" + args.batch)
    output = {"planSha256": data["planSha256"],
              "engine": {f: sha((ROOT / "lab" / f).read_text(encoding="utf8")) for f in FILES}}
    for key in TOPICS:
        baseline = replay(key, data, cache, args.download, False)
        confirmed = replay(key, data, cache, False, True)
        assert baseline == confirmed, "Automatic adoption simulation produced different alerts"
        output[key] = score(data["plan"][key], *baseline)
    if args.verify or args.verify_results:
        saved = read(ROOT / "docs" / "fixtures" / "review-results.json")[args.batch + "-v4"]
        current = json.loads(json.dumps(output))
        if args.verify_results and not args.verify:
            old_hashes, new_hashes = saved.pop("engine"), current.pop("engine")
            print("Changed modules:", [f for f in FILES if old_hashes[f] != new_hashes[f]])
        if saved != current:
            raise ValueError("Code or results differ from the recorded v4 run. Omit --verify to inspect output.")
        for key in TOPICS:
            row = output[key]
            print(f"{key}: {len(row['oldStatementSha256'])} earlier quotes, {len(row['hits'])} hits, "
                  f"{len(row['misses'])} misses, {len(row['unlisted'])} unlisted, "
                  f"{len(row['sameBatch'])} within batch, {len(row['control'])} controls triggered")
        print("Verified both read-only and verbatim adoption runs against the v4 record.")
        return
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
