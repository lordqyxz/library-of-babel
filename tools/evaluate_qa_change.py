"""Offline paired Q&A audit. No credentials, HTML downloads or paid model calls."""
import argparse
from collections import Counter
import hashlib
import json
import re
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "docs/fixtures/qa-change.json"
RUNS = ("qa-next", "qa-reserve", "qa-regression", "qa-final", "qa-confirm")
GRADES = ("full", "partial", "refusal", "unsupported")


def digest(raw):
    return hashlib.sha256(raw if isinstance(raw, bytes) else raw.encode("utf8")).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def identify(documents, title, published):
    matches = [d for d in documents if d["title"].strip() == title]
    if len(matches) > 1:
        matches = [d for d in matches if published and d["published"][:10] == published[:10]]
    require(len(matches) == 1, title)
    return matches[0]


def check_output(key, thread, payload, documents):
    """Use page-local quotations from the selected revision, never a title alone."""
    turn = thread["turns"][-1]
    require(turn["query"] == payload["question"], key)
    require(len(thread["turns"]) == 1 and not payload["context_questions"], key)
    require(not turn.get("reviewOf") and turn["method"] == "bm25", key)
    require(set(thread["keys"]) == set(thread["versions"]), key)
    refs = []
    for claim in turn["claims"]:
        require(claim["evidence"] and not claim["confirmed"], key)
        for ref in claim["evidence"]:
            quote, page = ref["excerpt"], ref["page"]
            source = identify(documents, ref["title"], ref.get("published"))
            require(thread["versions"][ref["id"]] == ref["revision"] == 1, key)
            require(quote and any(x["page"] == page and quote in x["text"] for x in source["pages"]), key)
            require(any(identify(documents, x["title"], x.get("published")) is source
                        and x["page"] == page and quote in x["text"]
                        for x in payload["sources"]), key)
            refs.append([source["url"], page, ref["revision"], digest(quote)])
    return {
        "status": turn["status"], "assessment": turn.get("assessment", ""),
        "answers": [[c["kind"], c["text"]] for c in turn["claims"]],
        "citations": refs, "warnings": turn["warnings"],
    }


def replay_result(root, name, key, sample, request_hash, payload, docs):
    folder = "qa-after" if name in ("qa-final", "qa-confirm") else "qa-recover"
    replay = read(root / folder / name / (key + ".json"))
    require(replay["calls"][0]["mode"] == "frozen" and replay["calls"][0]["hash"] == request_hash, key)
    for pos, call in enumerate(replay["calls"]):
        if call["mode"] == "frozen":
            require(call["hash"] == sample["calls"][pos]["hash"] and
                    call["result"] == sample["calls"][pos]["result"], key)
        else:
            require(pos == 1 and call["mode"] == "renewed" and call["result"], key)
    return check_output(key, replay["thread"], payload, docs), replay["calls"][-1]["mode"] == "renewed"


def from_snapshot(root, name):
    folder = root / name
    seal = folder / "seal.json"
    plan = read(seal)
    marks = read(folder / "grade/judge.json")
    amendments = folder / "grade/overrides.json"
    overrides = read(amendments) if amendments.exists() else {}
    order = read(folder / "allocation.json")
    require(set(marks) == set(order) and overrides.keys() <= marks.keys(), name)
    rows = []
    for group, data in plan["groups"].items():
        docs = data["docs"]
        for i, question in enumerate(data["questions"], 1):
            key = group + str(i)
            sample = read(folder / (key + ".json"))
            baseline = read(folder / (key + "-plain.json"))
            request_hash = digest(sample["payload"])
            require(request_hash == baseline["hash"] == sample["calls"][0]["hash"], key)
            payload = json.loads(sample["payload"])
            require(payload["question"] == question and baseline["answer"].strip(), key)
            require(all(c.get("result") for c in sample["calls"]), key)
            for source in payload["sources"]:
                document = identify(docs, source["title"], source.get("published"))
                require(any(pg["page"] == source["page"] and source["text"] in pg["text"]
                            for pg in document["pages"]), key)
            result = check_output(key, sample["thread"], payload, docs)
            require(order[key] in (0, 1), key)
            grade = overrides.get(key, marks[key])
            a, b = ("X", "Y") if order[key] == 0 else ("Y", "X")
            # Some plain answers use private-use glyphs for numbered source
            # references. Keep the numbers when making the record readable.
            plain = re.sub(r"\ue200cite((?:\ue202\d+)+)\ue201",
                           lambda m: "[" + m.group(1)[1:].replace("\ue202", ",") + "]", baseline["answer"])
            row = dict(id=key, question=question, input=request_hash,
                       answerable=grade["answerable"], plain=plain, plainSide=a,
                       verified=result, plainGrade=grade[a], verifiedGrade=grade[b],
                       reasoning=grade["note"], calls=len(sample["calls"]))
            if key in overrides:
                row["beforeUnmasking"] = [marks[key][a], marks[key][b]]
            checked, row["rechecked"] = replay_result(root, name, key, sample, request_hash, payload, docs)
            if result != checked:
                row["replay"] = checked
            rows.append(row)
    return {
        "name": name, "model": plan["model"], "seal": digest(seal.read_bytes()),
        "engine": plan["code"]["lab/qa_evidence.py"],
        "sources": {g: [{"url": d["url"], "date": d["published"], "title": d["title"],
                         "sha256": digest(json.dumps(d["pages"], ensure_ascii=False, sort_keys=True))}
                        for d in group["docs"]] for g, group in plan["groups"].items()},
        "rows": rows,
    }


def audit(runs):
    require([r["name"] for r in runs] == list(RUNS), "实验顺序有误")
    seen, questions = set(), set()
    for run, expected in zip(runs, (25, 12, 25, 12, 8), strict=True):
        rows = run["rows"]
        require(len(rows) == len({r["id"] for r in rows}) == expected, "题目不完整")
        urls = {d["url"] for group in run["sources"].values() for d in group}
        if run["name"] != "qa-regression":
            new = {r["question"] for r in rows}
            require(not urls.intersection(seen) and not questions.intersection(new)
                    and len(new) == expected, "独立样本有重复")
            seen.update(urls)
            questions.update(new)
        for r in rows:
            require(len(r["input"]) == 64 and isinstance(r["answerable"], bool), r["id"])
            for arm in ("plainGrade", "verifiedGrade"):
                require(r[arm] in GRADES and (r[arm] != "refusal" or r["answerable"]), r["id"])
            output = r["verified"]
            require(bool(output["citations"]) == bool(output["answers"]), r["id"])
            require(all(c[0] in urls and c[2] == 1 and len(c[3]) == 64 for c in output["citations"]), r["id"])
        print(run["name"], len(rows), "题，可答", sum(r["answerable"] for r in rows),
              "引用", sum(len(r["verified"]["citations"]) for r in rows))
        for arm in ("plainGrade", "verifiedGrade"):
            c = Counter(r[arm] for r in rows)
            print("  ", arm, "完整 / 部分 / 误拒 / 无据", *(c[g] for g in GRADES))
    for first, retry in zip(runs[0]["rows"], runs[2]["rows"]):
        require(first["id"] == retry["id"] and first["input"] == retry["input"]
                and first["plain"] == retry["plain"], "回归题的输入或对照已变化")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线核对跨来源问答实验")
    parser.add_argument("--snapshots", type=Path, help="可选，原始记录所在目录")
    args = parser.parse_args()
    records = read(FIXTURE)
    if args.snapshots:
        for run in records:
            require(from_snapshot(args.snapshots, run["name"]) == run, run["name"])
        print("已核对封存材料、候选、请求、引文、版本、判分与重放记录。")
    else:
        print("仅汇总公开记录。无据指所给材料无法支持，不代表现实中一定错误。")
    audit(records)
