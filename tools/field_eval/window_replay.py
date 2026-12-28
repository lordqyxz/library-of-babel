"""Offline projection of opened text, scored only against the previously sealed reader probes."""

import json
import sys

from lab.academic import normalize
from lab.native_evidence import select

from .blind import readings
from .protocol import folder, read
from .run import casepath


def projected(record):
    """Apply both selectors before opening the probe. Preserve the original field reader's paragraph boundaries."""
    receipts = {}
    for key, label, text in readings(record):
        quote = {"page": int(label[1:]) if label.startswith("p") else None, "excerpt": normalize(text)}
        if label.startswith("§"):
            quote["_paragraphs"] = [(int(label[1:]), 0)]
        quotes = receipts.setdefault(key, [])
        if quote not in quotes:
            quotes.append(quote)
    return {
        key: (
            quotes,
            [{**q, "excerpt": q["excerpt"][:2200]} for q in quotes[:4]],
            select({"id": key, "quotes": quotes}, record.get("final") or ""),
        )
        for key, quotes in receipts.items()
    }


def contains(quotes, label, text):
    def same_location(q):
        if label.startswith("p"):
            return q["page"] == int(label[1:])
        return any(n == int(label[1:]) for n, _ in q.get("_paragraphs", []))

    return any(same_location(q) and text in q["excerpt"] for q in quotes)


def evaluate(root):
    decisions = []
    for row in read(root / "results.json")["rows"]:
        key = row["key"]
        views = projected(read(casepath(root, key, 1)))
        probe = read(root / "probes" / (key + ".json"))
        if "needle" not in probe:
            decisions.append({"case": key, "missing": True})
            continue
        source, label, needle = probe["source"], probe["location"], normalize(probe["needle"])
        old, first, current = views.get(source, ([], [], []))
        decisions.append(
            dict(
                case=key,
                source=source,
                location=label,
                read=contains(old, label, needle),
                before=contains(first, label, needle),
                after=contains(current, label, needle),
            )
        )
    return decisions


if __name__ == "__main__":
    results = evaluate(folder(sys.argv[1]))
    print(json.dumps(results))
    for name in ("missing", "read", "before", "after"):
        print(name, sum(bool(x.get(name)) for x in results))
