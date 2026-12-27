"""Verify every sealed tool receipt, task boundary and response model, with no identity output."""

import re
from collections import Counter
from hashlib import sha256

from .blind import CODES, check_seals
from .protocol import digest, folder, read
from .run import PUBLIC, casepath, prompt
from .shelf import Shelf
from .snapshot import snapshot


def audit_inputs(root):
    check_seals(root)
    rows = snapshot(root)
    totals = Counter()
    for row in rows:
        if row.get("pages"):
            key = row["url"].split("/")[-1]
            if not re.search(r"arXiv:\s*" + re.escape(key) + r"\b", row["pages"][0]):
                raise ValueError("PDF version stamp")
            totals["pdf"] += 1
            totals["pages"] += len(row["pages"])
    for phase in (0, 1):
        shelf = Shelf(rows, phase)
        for row in rows:
            code = row["id"]
            if row["period"] > phase:
                for name, arg in [("read_source", ""), ("read_pdf", "|1"), ("verify", "|a")]:
                    if "error" not in shelf.answer(name, code + arg):
                        raise ValueError("Exposure before cutoff")
                continue
            parts = []
            result = shelf.answer("read_source", code)
            while True:
                parts.extend(r["text"] for r in result["parts"])
                if not result["nextSection"]:
                    break
                result = shelf.answer("read_source", code + "|" + str(result["nextSection"]))
            if parts != row["body"]:
                raise ValueError("Source drift")
            for i, text in enumerate(row.get("pages", []), 1):
                if text != shelf.answer("read_pdf", code + "|" + str(i))["text"]:
                    raise ValueError("PDF drift")
        for code in CODES:
            rec = read(casepath(root, code, phase))
            if rec["contract"] != digest(root / "run-lock.json"):
                raise ValueError("Wrong run")
            totals["status " + rec["status"]] += 1
            if rec["status"] == "missing baseline":
                continue
            baseline = casepath(root, code, 0)
            if phase and rec["previous"] != digest(baseline):
                raise ValueError("Wrong baseline")
            message = prompt(int(code[0]), read(baseline)["final"] if phase else None)
            if sha256(message.encode()).hexdigest() != rec["taskHash"]:
                raise ValueError("Question drift")
            for event in rec["events"]:
                if event["event"] == "model":
                    if not re.fullmatch(r"gpt-6\.1-terra(?:-\d{4}-\d{2}-\d{2})?", event["model"]):
                        raise ValueError("Wrong backend")
                    if event["number"] == 1 and not PUBLIC.issubset(event["available"]):
                        raise ValueError("Permission drift")
                    totals["responses"] += 1
                elif event["event"] == "tool":
                    name = event["name"]
                    if name not in PUBLIC or shelf(name, event["query"]) != event["observation"]:
                        raise ValueError("Tool receipt differs from frozen snapshot")
                    totals["receipts"] += 1
                else:
                    raise ValueError("Unknown event")
            totals["network_errors"] += len(rec["failures"])
    return dict(totals)


if __name__ == "__main__":
    import sys

    print(audit_inputs(folder(sys.argv[1])))
