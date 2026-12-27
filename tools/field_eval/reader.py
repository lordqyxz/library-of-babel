"""Standalone, offline evidence reader. Do not commit the generated files or full texts."""

import argparse
from pathlib import Path

from .blind import CODES, get_packet, hide
from .protocol import ROOT, ROUNDS, RUBRIC, TOPICS, folder, pack, read
from .run import casepath
from .snapshot import snapshot


def html(path, items, sources, report=None):
    template = Path(__file__).with_name("reader.html").read_text("utf-8-sig")
    data = pack(dict(cases=items, sources=sources, report=report, labels=list(RUBRIC)))
    data = data.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(template.replace("__FIELD_DATA__", data), encoding="utf8")
    return path


def render(root, summary=""):
    if not summary and (root / "browser.json").exists():
        from .verify import verified

        verified(root)
        return root / "anonymous.html"
    items = {}
    for k in CODES:
        obj = get_packet(root, k)
        items[k] = dict(goal=TOPICS[ROUNDS[int(k[0]) - 1]], old=obj.get("old", ""), new=obj.get("new", ""))
    rows = snapshot(root)
    report = None
    dest = root / "anonymous.html"
    if summary:
        from .analyze import NAMES, comparisons, materialize
        from .verify import verified

        details = materialize(root)
        costs = verified(root)
        stats = comparisons(details)["engines"]
        for r in details:
            key = r["key"]
            if not r["axes"]:
                items[key]["old"] = hide(read(casepath(root, key, 0))["final"])
                items[key]["why"] = (
                    "第二次研究用满 52 次外部工具调用，未交出更新稿。"
                    if "tool limit" in r["status"]
                    else "没有交付完整的新旧对照。"
                )
            else:
                probe = read(root / "probes" / (key + ".json"))
                if costs[key]["found"]:
                    items[key]["proof"] = probe
            items[key].update(
                name=NAMES[r["engine"]], axes=r["axes"], grades=r["grades"], cost=costs[key]["text"]
            )
        full = []
        for eng, t in stats.items():
            direct = sum(bool(costs[r["key"]]["direct"]) for r in details if r["engine"] == eng)
            full.append(
                dict(
                    name=NAMES[eng],
                    quality=t["primary"],
                    ease=t["secondary"],
                    delivered=t["delivered"],
                    direct=direct,
                )
            )
        full.sort(key=lambda row: -(row["quality"] or 0))
        report = dict(
            summary=summary,
            summaryRows=full,
            footer="完整原文与计时仅留在本机。表中为成稿均分。"
            + "".join(
                f"缺稿计零时，{NAMES[engine]} 为 {metric['coverageAdjusted']:.2f}/6。"
                for engine, metric in stats.items()
                if metric["delivered"] < metric["total"]
            ),
        )
        dest = ROOT / "output" / "拾页验收" / "四内核匿名复评.html"
    return html(dest, items, rows, report)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("run")
    cli.add_argument("--summary", default="")
    args = cli.parse_args()
    print(render(folder(args.run), args.summary))
