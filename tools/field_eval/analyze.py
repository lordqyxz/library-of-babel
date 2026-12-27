"""Unmask only the sealed paired results. All scores are on the predeclared ordinal scale."""

import argparse
from collections import Counter, defaultdict
from itertools import combinations
from statistics import mean, median

from .blind import CODES, RATERS, check_seals, get_packet, seal
from .protocol import ROUNDS, RUBRIC, digest, folder, now, read, write
from .run import ENGINES, casepath, lock

NAMES = {"native": "拾页自研", "pi": "Pi", "dsh": "DSH", "deep": "Deep Agents"}
DIMENSIONS = tuple(RUBRIC)


def authorize(root):
    from .verify import verified

    check_seals(root)
    verified(root)
    if not all((root / f"sealed-{rater}.json").is_file() for rater in RATERS):
        raise ValueError("两组评阅尚未全部封存")
    grades = {rater: seal(root, rater) for rater in RATERS}
    manifest = dict(
        browser=digest(root / "browser.json"),
        grades=grades,
        contract=lock(root),
        stage=[digest(root / f"stage-{phase}.json") for phase in (0, 1)],
    )
    stamp = root / "reveal.json"
    if not stamp.exists():
        write(stamp, dict(time=now(), manifest=manifest))
    if read(stamp)["manifest"] != manifest:
        raise ValueError("审批记录发生变化")
    return read(root / "private" / "assignment.json")


def scores(grade):
    return grade["scores"] if not grade.get("missing") else None


def summarize(records):
    calls = [e for record in records for e in record["events"] if e["event"] == "model"]
    external = [e for record in records for e in record["events"] if e["event"] == "tool"]
    return dict(
        status=[r["status"] for r in records],
        seconds=round(sum(r["seconds"] for r in records), 2),
        calls=len(calls),
        requests=len(calls) + sum(len(r["failures"]) for r in records),
        input=sum(m["input"] or 0 for m in calls),
        output=sum(m["output"] or 0 for m in calls),
        cached=sum(m["cached"] or 0 for m in calls),
        models=sorted({m["model"] for m in calls}),
        retries=[f["code"] for r in records for f in r["failures"]],
        tools=dict(Counter(t["name"] for t in external)),
    )


def materialize(root):
    identities = authorize(root)
    result = []
    for key in CODES:
        records = [read(casepath(root, key, p)) for p in (0, 1)]
        item = get_packet(root, key)
        grades = [read(root / "ratings" / r / (key + ".json"))["grade"] for r in RATERS]
        axes = None if item.get("missing") else [mean(pair) for pair in zip(*[scores(g) for g in grades])]
        result.append(
            dict(
                key=key,
                engine=identities[key],
                topic=ROUNDS[int(key[0]) - 1],
                grades=grades,
                axes=axes,
                oldChars=len(item.get("old", "")),
                chars=len(item.get("new", "")),
                **summarize(records),
            )
        )
    return result


def balance(rows, metric, zero=False):
    by_topic = defaultdict(list)
    for row in rows:
        if row["axes"] is not None:
            by_topic[row["topic"]].append(metric(row))
        elif zero:
            by_topic[row["topic"]].append(0)
    return mean(mean(group) for group in by_topic.values()) if by_topic else None


def primary(r):
    return sum(r["axes"][:3])


def effort(r):
    return sum(r["axes"][3:])


def aggregate(rows):
    complete = [r for r in rows if r["axes"] is not None]
    return dict(
        delivered=len(complete),
        total=len(rows),
        primary=balance(rows, primary),
        secondary=balance(rows, effort),
        coverageAdjusted=balance(rows, primary, True),
        byJudge=[balance(rows, lambda r: sum(r["grades"][i]["scores"][:3])) for i in range(2)],
        byDimension=[balance(rows, lambda r: r["axes"][i]) for i in range(5)],
        byTopic=[balance([x for x in rows if x["topic"] == i], primary) for i in range(3)],
        omitTopic=[balance([x for x in rows if x["topic"] != i], primary) for i in range(3)],
        direct=[r["key"] for r in complete if r["grades"][0]["scores"][4] == 2],
        chars=median(r["chars"] for r in complete) if complete else None,
        attempts=sum(len(r["retries"]) for r in rows),
        **{key: sum(r[key] for r in rows) for key in ("input", "output", "cached", "seconds", "calls")},
    )


def comparisons(rows):
    groups = {engine: [r for r in rows if r["engine"] == engine] for engine in ENGINES}
    stats = {eng: aggregate(g) for eng, g in groups.items()}
    pairs = {}
    for a, b in combinations(ENGINES, 2):
        ranked = Counter()
        for r, s in zip(groups[a], groups[b]):
            if r["key"][0] != s["key"][0]:
                raise ValueError
            if r["axes"] is None or s["axes"] is None:
                ranked["missing"] += 1
            else:
                ranked[
                    "win" if primary(r) > primary(s) else "tie" if primary(r) == primary(s) else "loss"
                ] += 1
        pairs[a + "/" + b] = dict(ranked)
    agreement = []
    for i in range(len(DIMENSIONS)):
        diff = [
            abs(r["grades"][0]["scores"][i] - r["grades"][1]["scores"][i])
            for r in rows
            if r["axes"] is not None
        ]
        agreement.append(dict(same=diff.count(0), total=len(diff), opposite=diff.count(2)))
    return dict(engines=stats, paired=pairs, agreement=agreement)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("run")
    args = cli.parse_args()
    root = folder(args.run)
    rows = materialize(root)
    table = comparisons(rows)
    report = dict(rows=rows, **table)
    dest = root / "results.json"
    if not dest.exists():
        write(dest, report)
    if read(dest) != report:
        raise ValueError("Mismatch")
    for name, stat in table["engines"].items():
        print(name, stat)
    print("agreement", table["agreement"])


if __name__ == "__main__":
    main()
