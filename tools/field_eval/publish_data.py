"""Produce a compact experiment record without text corpora, keys, request traces, or local paths."""

import argparse
import json

from .analyze import comparisons, materialize
from .audit_run import audit_inputs
from .protocol import PLAN, ROOT, digest, folder, read
from .snapshot import snapshot
from .verify import verified


def export(root, dest):
    stats = audit_inputs(root)
    details = materialize(root)
    costs = verified(root)
    catalog = snapshot(root)
    display = read(root / "display.json")
    papers = []
    for record in sorted(catalog, key=lambda v: int(v["id"][1:])):
        meta = {
            k: record[k] for k in ("id", "period", "provider", "url", "published", "version") if k in record
        }
        if record["kind"] == "papers":
            meta["pages"] = len(record.get("pages", []))
        papers.append(meta)
    pairs = []
    for row in details:
        key = row["key"]
        item = {
            k: row[k]
            for k in (
                "key",
                "engine",
                "topic",
                "status",
                "models",
                "chars",
                "oldChars",
                "axes",
                "calls",
                "input",
                "cached",
                "output",
                "seconds",
                "retries",
            )
        }
        item["desktop"] = display.get(key, [])
        item["scores"] = [g.get("scores") for g in row["grades"]]
        item["audit"] = {k: row["grades"][0].get(k) for k in ("source", "locator", "claim")}
        item["lookup"] = {
            k: costs[key][k]
            for k in ("direct", "actions", "found", "position", "url", "precedingChars")
            if k in costs[key]
        }
        pairs.append(item)
    files = [
        "plan",
        "field",
        "run-lock",
        "stage-0",
        "stage-1",
        "blind-lock",
        "sealed-audit",
        "sealed-terra",
        "browser",
        "reveal",
        "display",
    ]
    hashes = {s: digest(root / (s + ".json")) for s in files}
    info = dict(
        plan=PLAN,
        hashes=hashes,
        timeline={
            s: read(root / (s + ".json")).get("time", read(root / (s + ".json")).get("created"))
            for s in files
            if s not in {"field", "display"}
        },
        checks=stats,
        sources=papers,
        cases=pairs,
        stats=comparisons(details),
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(info, ensure_ascii=False, indent=2) + "\n"
    if dest.exists() and dest.read_text("utf8") != content:
        raise ValueError("Refusing to change an existing public record")
    if not dest.exists():
        dest.write_text(content, encoding="utf8")
    return dest


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("run")
    cli.add_argument("--name")
    args = cli.parse_args()
    root = folder(args.run)
    name = folder(args.name or args.run).name
    print(export(root, ROOT / "docs" / "fixtures" / (name + ".json")))
