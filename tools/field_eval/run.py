"""Execute paired, independent SDK sessions. Keep the identity key out of the review interface."""

import argparse
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from lab import kernel, open_loop
from lab.chat import backends
from lab.credential_store import windows_store
from lab.library import Library
from lab.ollama import Ollama
from lab.semantic_transport import TemporaryModelError
from tools.compare_open import ENGINES, INTERNAL, get

from .protocol import (
    EARLY,
    LATE,
    MODEL,
    PLAN,
    ROOT,
    ROUNDS,
    SYSTEM,
    TOPICS,
    digest,
    folder,
    freeze,
    now,
    pack,
    read,
    write,
)
from .shelf import PUBLIC, TOOLS, Shelf
from .snapshot import snapshot

SLOTS = "ABCD"
RAND = secrets.SystemRandom()


def connection():
    catalog = backends(11435, [], Library(Ollama(11435), credential_store=windows_store()).providers)
    backend = catalog.get(MODEL)
    if not backend or backend.model != "gpt-6.1-terra" or MODEL not in get("library")["generators"]:
        raise RuntimeError("拾页 Terra 未就绪，禁止替换模型。")
    return backend


def inference(backend, system, messages, tools, failures):
    for retry in range(PLAN["transient_retries"] + 1):
        try:
            r, u = open_loop.infer(backend, system, messages, tools)
            u["promptHash"] = sha256(
                pack(open_loop.request_body(backend.model, system, messages, tools)).encode()
            ).hexdigest()
            return r, u
        except TemporaryModelError as ex:
            status = re.search(r"HTTP (\d{3})", str(ex))
            failures.append(
                dict(
                    time=now(),
                    code=status[1] if status else ("timeout" if "超时" in str(ex) else "connection"),
                    retry=retry,
                )
            )
            if retry == PLAN["transient_retries"]:
                raise
            time.sleep(2 ** (retry + 1))


def assignment(root):
    key = root / "private" / "assignment.json"
    if not key.exists():
        mapping = {}
        for r in range(1, len(ROUNDS) + 1):
            for slot, engine in zip(SLOTS, RAND.sample(ENGINES, len(ENGINES))):
                mapping[str(r) + slot] = engine
        write(key, mapping)
    items = read(key)
    if any(set(items[str(r) + s] for s in SLOTS) != set(ENGINES) for r in range(1, len(ROUNDS) + 1)):
        raise ValueError
    return items


def lock(root):
    files = [
        "lab/open_loop.py",
        "lab/semantic_transport.py",
        "lab/agent_loop.py",
        "pi-runtime/open.mjs",
        "dsh-runtime/open.mjs",
        "deep-runtime/loop.py",
        "tools/compare_open.py",
        "lab/open_arxiv.py",
        "lab/open_news.py",
    ]
    files += [
        "tools/field_eval/" + name + ".py"
        for name in (
            "protocol",
            "run",
            "snapshot",
            "shelf",
            "collect",
            "archive",
            "more_news",
            "restore_pdf",
            "releases",
            "blind",
        )
    ]
    policy = dict(
        plan=freeze(root),
        source=digest(root / "source-lock.json"),
        key=digest(root / "private" / "assignment.json"),
        tools=TOOLS,
        program={k: digest(ROOT / k) for k in files},
    )
    path = root / "run-lock.json"
    if not path.exists():
        write(path, dict(time=now(), policy=policy))
    if read(path)["policy"] != policy:
        raise ValueError("Research conditions changed.")
    return digest(path)


def prompt(round_index, old=None):
    goal = TOPICS[ROUNDS[round_index - 1]]
    if old is None:
        return goal + "\n" + EARLY
    return goal + "\n" + LATE + "\n\n我上次得到的回答如下。\n" + old


def casepath(root, ident, phase):
    return root / "private" / ident / (str(phase) + ".json")


def stage(root, phase, ids, contract):
    contents = {key: digest(casepath(root, key, phase)) for key in sorted(ids)}
    target = root / f"stage-{phase}.json"
    if not target.exists():
        write(target, dict(time=now(), contract=contract, checks=contents))
    if read(target)["contract"] != contract or read(target)["checks"] != contents:
        raise ValueError("Answer drift.")
    return digest(target)


def case(root, ident, engine, phase, shelf, backend, contract):
    record = casepath(root, ident, phase)
    if record.exists():
        return read(record)["status"]
    baseline = read(casepath(root, ident, 0)) if phase else None
    if phase and baseline["status"] != "ok":
        write(
            record,
            dict(contract=contract, status="missing baseline", final="", events=[], failures=[], seconds=0),
        )
        return "missing baseline"
    task = prompt(int(ident[0]), baseline["final"] if phase else None)
    events = []
    failures = []
    begun = now()
    start = time.perf_counter()
    final = ""
    status = "ok"

    def model(system, messages, tools):
        names = {x["name"] for x in tools}
        allowed = PUBLIC | (INTERNAL if engine == "deep" else set())
        if names - allowed or (not events and not PUBLIC <= names):
            raise ValueError("Unexpected permissions")
        return inference(backend, system, messages, tools, failures)

    def log(event):
        events.append(event)
        with (record.parent / (str(phase) + ".jsonl")).open("a", encoding="utf8") as f:
            f.write(pack(event) + "\n")

    write(record.parent / f"{phase}-start.json", dict(begun=begun, contract=contract))
    try:
        final = open_loop.run(
            engine,
            task,
            SYSTEM,
            TOOLS,
            model,
            shelf,
            max_calls=PLAN["max_calls"],
            max_tools=PLAN["max_tools"],
            log=log,
            deep_python=kernel.deep_python(),
        )
        if not final or not final.strip():
            status = "no text"
    except Exception as e:
        status = type(e).__name__
        if "达到本次" in str(e):
            status = "model limit" if "模型" in str(e) else "tool limit"
        if match := re.search("HTTP ([0-9]{3})", str(e)):
            status += " " + match[1]
    write(
        record,
        dict(
            contract=contract,
            status=status,
            final=final,
            events=events,
            failures=failures,
            seconds=round(time.perf_counter() - start, 2),
            begun=begun,
            end=now(),
            taskHash=sha256(task.encode()).hexdigest(),
            previous=digest(casepath(root, ident, 0)) if phase else "",
        ),
    )
    return status


def run(root):
    backend = connection()
    if not all([kernel.pi_available(), kernel.dsh_available(), kernel.deep_available()]):
        raise RuntimeError("Missing SDK")
    rows = snapshot(root)
    mapping = assignment(root)
    contract = lock(root)
    print("Research contract", contract, flush=True)
    for phase in (0, 1):
        shelf = Shelf(rows, phase)
        if phase:
            stage(root, 0, mapping, contract)
        for rnd in range(1, len(ROUNDS) + 1):
            ids = [str(rnd) + s for s in SLOTS]
            RAND.shuffle(ids)
            with ThreadPoolExecutor(4) as pool:
                statuses = list(
                    pool.map(
                        lambda key: case(root, key, mapping[key], phase, shelf, backend, contract), ids
                    )
                )
            print(
                "period",
                phase,
                "round",
                rnd,
                "complete",
                statuses.count("ok"),
                "incomplete",
                sorted(s for s in statuses if s != "ok"),
                flush=True,
            )
        print("phase sealed", phase, stage(root, phase, mapping, contract), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--run", required=True)
    cli.add_argument("--confirm-live", action="store_true")
    args = cli.parse_args()
    if not args.confirm_live:
        cli.error("须明确同意复用拾页 Terra，并使用模型额度。")
    run(folder(args.run))
