"""Offline, no model: describe provenance coverage of completed open trials."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.render_open import Run, ENGINES, CITATION, has_text, recovery
from lab.domain_study import _group_works


def inspect(run):
    cited = set(CITATION.findall(run.result.get("text", "")))
    opened = {o.get("id") for n, o in run.tools if n in ("read_pdf", "read_source") and has_text(o)}
    checked = {o.get("id") for n, o in run.tools if n == "verify" and o.get("found")}
    hits = opened | checked
    counts = run.metrics()
    counts.update(
        answered=int(run.status == "已作答"),
        citations=len(cited),
        openedCitations=len(cited & hits),
        preview=len((cited & run.catalog.keys()) - hits),
        missing=len(cited - run.catalog.keys()),
        saves=sum(n == "save_source" and o.get("saved") is True for n, o in run.tools),
        asks=sum(n == "ask_library" and "status" in o for n, o in run.tools),
        news=sum(n == "news" for n, o in run.tools),
        articles=sum(n == "read_source" and o.get("type") == "新闻" for n, o in run.tools),
    )
    return dict(
        round=run.case,
        metrics=counts,
        model=sorted({e["model"] for e in run.models}),
        recovery=recovery(run.events, True) if run.case == 2 else None,
        citeWithoutRead=sorted(cited - hits),
        references=[
            dict(id=key, title=run.catalog[key]["title"], url=run.catalog[key]["url"])
            for key in sorted(cited & run.catalog.keys())
        ],
    )


def overlap(first, last):
    rows = [
        {**r, "id": prefix + r["id"]}
        for prefix, case in (("a", first), ("b", last))
        for r in case["references"]
    ]
    _group_works(rows)
    groups = {frozenset([r["id"], *r["sameWork"]]) for r in rows}
    shared = sum(len({key[0] for key in g}) == 2 for g in groups)
    return dict(shared=shared, union=len(groups))


def audit(root):
    engines = {}
    for engine in ENGINES:
        trials = [Run.read(root, i, engine) for i in range(1, 5)]
        results = [inspect(t) for t in trials if t.result]
        sums = Counter()
        for result in results:
            sums.update({k: v for k, v in result["metrics"].items() if v is not None})
        if "elapsed" in sums:
            sums["elapsed"] = round(sums["elapsed"], 2)
        engines[engine] = dict(
            totals=dict(sums),
            cases=results,
            repeat=overlap(results[0], results[3])
            if len(results) == 4 and all(results[i]["metrics"]["answered"] for i in (0, 3))
            else None,
        )
    return engines


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,56}", args.run):
        parser.error("请输入实验目录名。")
    folder = ROOT / "tmp" / args.run
    if not (folder / "contract.json").is_file():
        parser.error("未找到本机冻结的试验。")
    result = audit(folder)
    if not args.detail:
        for entry in result.values():
            entry.pop("cases")
    print(json.dumps(result, ensure_ascii=False, indent=2))
