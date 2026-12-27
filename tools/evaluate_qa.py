"""Offline audit of the public Q&A experiment. No credentials or network calls."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "docs/fixtures/qa-p0.json"
GROUPS = ("news", "events", "paper", "facts")
KINDS = ("direct", "followup", "missing", "correction")


def digest(value):
    return hashlib.sha256(value.encode("utf8") if isinstance(value, str) else value).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def snapshot(folder):
    """Recompute the redacted record from an isolated experiment directory."""
    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    plan = read("plan")
    raw = (folder / "material.json").read_bytes()
    require(digest(raw) == plan["materialSha256"], "材料摘要不一致")
    documents = json.loads(raw)
    by_title = {doc["title"].strip(): key for key, doc in documents.items()}

    def verify(key):
        result = read(key)
        thread = result["thread"]
        turn = thread["turns"][-1]
        data = json.loads(result["payload"])
        shared = digest(result["payload"])
        require(turn["query"] == data["question"] and result["calls"][0]["promptHash"] == shared, key)
        require(all("output" in c for c in result["calls"]) and not turn["warnings"], key)
        citations = []
        for claim in turn["claims"]:
            require(bool(claim["evidence"]), key)
            for ref in claim["evidence"]:
                source = by_title[ref["title"]]
                quote, page = ref["excerpt"], ref["page"]
                require(ref["id"] in thread["keys"] and thread["versions"][ref["id"]] == ref["revision"] == 1, key)
                require(quote and any(p["page"] == page and quote in p["text"]
                                      for p in documents[source]["pages"]), key)
                require(any(p["page"] == page and p["title"] == ref["title"] and quote in p["text"]
                            for p in data["sources"]), key)
                citations.append([source, page, ref["revision"], digest(quote)])
        row = dict(id=key, question=turn["query"], context=data["context_questions"],
                   request=shared, status=turn["status"], calls=len(result["calls"]),
                   claims=[[c["kind"], c["text"]] for c in turn["claims"]], citations=citations)
        if key != "after":
            control = read(key + "-control")
            require(control["promptHash"] == shared and control["answer"], key)
            row.update(control=control["answer"], kind=KINDS[int(key[-1]) - 1])
        return row

    rows = []
    for group in GROUPS:
        for n, question in enumerate(plan["questions"][group], 1):
            key = group + str(n)
            row = verify(key)
            require(row["question"] == question and all(c[0] == group for c in row["citations"]), key)
            if n == 2:
                turns = read(key)["thread"]["turns"]
                require(len(turns) == 2 and turns[0]["id"] == read(group + "1")["thread"]["turns"][0]["id"], key)
            rows.append(row)
    old = read("confirmed")["turns"][0]
    new = read("after")["thread"]["turns"][0]
    require(old["claims"][0]["confirmed"] and old["id"] == new["reviewOf"], "旧结论未关联")
    require(old["claims"][0]["text"] == new["reviewSource"]["text"], "复核前后原结论不同")
    return dict(model=plan["model"], materials=digest(raw), engine=read("frozen")["lab/qa_evidence.py"],
                urls={k: v["url"] for k, v in documents.items()}, rows=rows, review=verify("after"))


def stress(folder):
    plan = json.loads((folder / "stress-plan.json").read_bytes())
    rows = []
    for group in GROUPS:
        key = group + "1"
        for kind in ("numeric", "quote", "semantic"):
            r = json.loads((folder / f"stress-{kind}-{key}.json").read_bytes())
            require(r["key"] == key and r["type"] == kind and r["calls"][0] == "injected", key)
            require(len(r["calls"]) == (2 if kind == "semantic" else 1), key)
            verdict = json.loads(r["calls"][1])["verdicts"][0]["supported"] if kind == "semantic" else None
            rows.append(dict(id=key, kind=kind, accepted=r["accepted"], supported=verdict))
    return dict(plan=plan, results=rows)


def main():
    parser = argparse.ArgumentParser(description="离线复核记录与引文，语义质量由读者另行评分")
    parser.add_argument("--snapshot", type=Path, help="可选，已封存的本地实验目录")
    args = parser.parse_args()
    report = json.loads(FIXTURE.read_bytes())
    if args.snapshot:
        record = snapshot(args.snapshot)
        require(record in [report["first"], report["retest"]], "原始记录与公开记录不一致")
        if record == report["retest"]:
            require(stress(args.snapshot) == report["stress"], "错误注入核验不一致")
        print("已核对同输入对照、会话、原页、候选片段、引文与版本")
    for run in ("first", "retest"):
        rows = report[run]["rows"]
        require([r["id"] for r in rows] == [k + str(i) for k in GROUPS for i in range(1, 5)], run)
        for r in rows:
            require((r["status"] == "answered") == bool(r["claims"]) == bool(r["citations"]), r["id"])
        answered = sum(r["status"] == "answered" and r["kind"] != "missing" for r in rows)
        refused = sum(r["status"] == "insufficient" and r["kind"] == "missing" for r in rows)
        refs = sum(len(r["citations"]) for r in rows)
        print(f"{run}  可答题给出回答 {answered}/12，缺证题拒答 {refused}/4，引用 {refs} 次")
    errors = report["stress"]["results"]
    require(len(errors) == 12, "受控实验记录不完整")
    print("受控实验拦截", sum(not r["accepted"] for r in errors), "/ 12")
    if not args.snapshot:
        print("当前仅统计公开记录，未读取原文。给出回答不代表语义正确。")


if __name__ == "__main__":
    main()
