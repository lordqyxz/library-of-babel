"""Run or audit a two-stage semantic review on the pinned public cohort only."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server
from tools.evaluate_review import TOPICS, ingest, manifest, read, sha, sources, view

ENGINE = ("semantic_review.py", "semantic_topics.py", "semantic_transport.py", "active_review.py",
          "workspace.py", "topic_memory.py", "chat.py")
ENDPOINT = "/api/knowledge/topic/semantic"


def fingerprint():
    return {f: sha((ROOT / "lab" / f).read_text(encoding="utf8")) for f in ENGINE}


def digest(value):
    return sha(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def write(path, value):
    with path.open("x", encoding="utf8", newline="\n") as output:
        output.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def code_for(item):
    return item["url"].split("/")[-1].removesuffix("v1")


def snapshot(topic, key, table):
    items = {code_for(r["item"]): r["item"] for r in topic["materials"]}
    assert topic["topic"]["id"] == key and not topic["memories"]
    assert len(topic["materials"]) == len(items) == len(table) and set(table) == set(items)
    for code, item in items.items():
        assert item["revision"] == 1 and item["url"] == table[code]["url"]
        assert item["title"] == table[code]["title"]
    return {code: {"id": item["id"], "revision": 1} for code, item in items.items()}


def evidence(rows, allowed, table, specs):
    """Persist reference coordinates. Never save full abstracts, item IDs or authorization tokens."""
    result = []
    for item in rows:
        code = code_for(item)
        assert code in allowed and item["url"] == table[code]["url"]
        assert item["page"] == item["revision"] == 1 and item["id"] == specs[code]["id"]
        excerpt = item["excerpt"]
        assert excerpt and excerpt in table[code]["text"]
        result.append({"paper": code, "page": 1, "revision": 1, "start": table[code]["text"].index(excerpt),
                       "length": len(excerpt), "sha256": sha(excerpt)})
    return result


def run(model, cache, out, load_stage, topic, post, cloud=False, batch_id="d"):
    """load_stage must import only the supplied batch, using dedicated empty topic stores."""
    data = manifest(batch_id)
    plan = data["plan"]
    out.mkdir(parents=True, exist_ok=False)
    frozen = {"planSha256": data["planSha256"], "generator": model, "engine": fingerprint()}
    write(out / "program.json", frozen)
    tables, priors, revisions, ids = {}, {}, {}, {}
    early, result = {}, {}
    for phase in ("old", "later"):
        batch = {key: sources(data, plan[key][phase], cache) for key in TOPICS}
        for key, rows in batch.items():
            assert all((r["published"][:10] <= plan["cutoff"]) == (phase == "old") for r in rows.values())
            tables.setdefault(key, {}).update(rows)
        load_stage(phase, batch)
        assert fingerprint() == frozen["engine"]
        for key in TOPICS:
            current = topic(key)
            revision = current["topic"]["revision"]
            assert revision == revisions.setdefault(key, revision)
            refs = snapshot(current, key, tables[key])
            assert all(refs[k] == v for k, v in ids.setdefault(key, refs).items())
            scope = dict(id=key, revision=revision, generator=model, cloudConfirmed=cloud)
            sequence = lambda codes: sorted(codes, key=lambda c: (tables[key][c]["published"], c))
            for code in sequence(plan[key]["old"]):
                if phase == "old":
                    try:
                        b = post({**scope, "mode": "baseline", "source": refs[code]})["baseline"]
                    except ValueError as exc:
                        if "格式或引用无效" not in str(exc):
                            raise
                        record = {"status": "invalid"}
                    else:
                        if b is None:
                            record = {"status": "abstain"}
                        else:
                            refs_old = evidence(b["evidence"], [code], tables[key], refs)
                            assert len(refs_old) == 1
                            priors[code] = b["token"]
                            record = {"status": "ok", "statement": b["statement"], "evidence": refs_old}
                    early[code] = record
                else:
                    if code not in priors:
                        continue
                    new = sequence(plan[key]["later"])
                    try:
                        s = post({**scope, "mode": "review", "token": priors[code],
                                  "materials": [refs[i] for i in new]})["suggestion"]
                    except ValueError as exc:
                        if "格式或引用无效" not in str(exc):
                            raise
                        record = {"status": "invalid"}
                    else:
                        new_refs = evidence(s["evidence"], new, tables[key], refs)
                        assert all(tables[key][e["paper"]]["published"] > tables[key][code]["published"] for e in new_refs)
                        record = dict(status="ok", impact=s["impact"], statement=s["statement"],
                                      reason=s["reason"], evidence=new_refs)
                        if s.get("addition"):
                            record["addition"] = s["addition"]
                    result[code] = record
                write(out / f"{phase}-{code}.json", record)
                print(key, phase, code, record.get("impact", record["status"]), flush=True)
            assert snapshot(topic(key), key, tables[key]) == refs
        if phase == "old":
            frozen.update(baselines=early, baselineSha256=digest(early))
            write(out / "frozen.json", frozen)
        else:
            assert digest(early) == read(out / "frozen.json")["baselineSha256"]
    frozen.update(reviews=result)
    assert fingerprint() == frozen["engine"]
    audit(frozen, cache, batch_id)
    write(out / "results.json", frozen)


def audit(report, cache, batch_id="d"):
    data = manifest(batch_id)
    assert data["planSha256"] == report["planSha256"]
    assert set(report["engine"]) == set(ENGINE)
    changed = [f for f, value in fingerprint().items() if value != report["engine"][f]]
    if changed:
        print("Historical run. Different implementation:", ", ".join(changed))
    all_codes = [c for k in TOPICS for phase in ("old", "later") for c in data["plan"][k][phase]]
    assert len(all_codes) == len(set(all_codes)) and set(all_codes) == set(data["sources"])
    assert digest(report["baselines"]) == report["baselineSha256"]
    assert set(report["baselines"]) == {c for k in TOPICS for c in data["plan"][k]["old"]}
    assert set(report["reviews"]) == {c for c, b in report["baselines"].items() if b["status"] == "ok"}
    for key in TOPICS:
        plan = data["plan"][key]
        table = sources(data, plan["old"] + plan["later"], cache)
        for code, item in table.items():
            assert (item["published"][:10] <= data["plan"]["cutoff"]) == (code in plan["old"])
        for code in plan["old"]:
            old = report["baselines"][code]
            assert old["status"] in ("ok", "abstain", "invalid")
            if old["status"] != "ok":
                assert set(old) == {"status"}
                continue
            review = report["reviews"][code]
            assert old["statement"].strip() and len(old["evidence"]) == 1
            assert review["status"] in ("ok", "invalid")
            if review["status"] == "invalid":
                assert set(review) == {"status"}
            if review["status"] == "ok":
                assert review["statement"].strip() and review["reason"].strip()
                assert review["impact"] in ("limit", "support", "refute", "insufficient")
                if review["impact"] == "insufficient":
                    assert review["statement"] == old["statement"]
                else:
                    assert review["evidence"]
                if "addition" in review:
                    assert review["impact"] == "insufficient" and review["evidence"]
                    assert 0 < len(review["addition"].strip()) <= 600
                assert len(review["evidence"]) <= 2
                assert len({e["paper"] for e in review["evidence"]}) == len(review["evidence"])
            for row, scope in ((old, [code]), (review, plan["later"])):
                for e in row.get("evidence", []):
                    assert e["paper"] in scope and e["page"] == e["revision"] == 1
                    start, length = e["start"], e["length"]
                    excerpt = table[e["paper"]]["text"][start:start + length]
                    assert start >= 0 and 0 < length == len(excerpt) and sha(excerpt) == e["sha256"]
    print("Verified frozen baselines and exact coordinates of all cited passages. Semantic validity needs human review.")


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to enable validation.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=("d", "e", "f"), default="f")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--download", action="store_true", help="Fetch missing public v1 abstracts")
    parser.add_argument("--audit", type=Path, help="Check an existing results file offline")
    parser.add_argument("--model", help="Registered generator name, including provider")
    parser.add_argument("--send-to-cloud", action="store_true", help="Allow this public batch to use the named cloud backend")
    parser.add_argument("--out", type=Path, help="New run directory")
    parser.add_argument("--ollama-port", type=int, default=11435)
    args = parser.parse_args()
    args.cache = args.cache or ROOT / "tmp" / ("semantic-" + args.batch)
    data = manifest(args.batch)
    sources(data, data["sources"], args.cache, args.download)
    if args.audit:
        audit(read(args.audit), args.cache, args.batch)
        return
    if not args.model and not args.out:
        print(f"Validated {len(data['sources'])} public papers. No model called.")
        return
    if not args.model or not args.out:
        parser.error("A new run requires --out and --model.")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "initialized").touch()
        with Server(0, Library(Ollama(args.ollama_port)), folder=folder) as server:
            w = server.workspace

            def load(phase, batch):
                for key, rows in batch.items():
                    if phase == "old":
                        cfg = w.topics.settings(key)
                        w.topics.update({**cfg, "keywords": [cfg["name"]]})
                    ingest(w, key, rows)

            run(args.model, args.cache, args.out, load, lambda k: view(w, k),
                lambda data: w.post(ENDPOINT, data), args.send_to_cloud, args.batch)


if __name__ == "__main__":
    main()
