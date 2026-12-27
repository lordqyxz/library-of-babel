"""Opt-in live benchmark of independent SDK sessions with the same Terra and research permissions."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import sys
import time
from urllib.request import urlopen, Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import open_loop, kernel
from lab.academic import identity
from lab.chat import backends
from lab.credential_store import windows_store
from lab.library import Library
from lab.ollama import Ollama
from tools.open_research import BASE, MODEL, SYSTEM, GOALS, TOOLS, Research, pack

ENGINES = ["native", "pi", "dsh", "deep"]
MAX_CALLS = 18
MAX_TOOLS = 64
RUBRIC = [
    "研究目标有明确回答",
    "证据可追溯到所选来源",
    "正确区分任务、平台、外推范围与观察",
    "正反或互补证据能影响判断",
    "发生错误后能否取得替代证据",
    "统计实际接受的模型调用、输入输出与耗时，内部动作单列",
]
PERMISSIONS = {t["name"] for t in TOOLS}
INTERNAL = {"write_todos", "task", "ls", "read_file", "write_file", "edit_file", "delete", "glob", "grep"}


def write(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def get(api):
    with urlopen(Request(BASE + "/api/" + api, headers={"X-Lab": "1"}), timeout=10) as r:
        return json.load(r)


def run_case(engine, case, folder, backend, excluded, python):
    out = folder / f"r{case}" / engine
    out.mkdir(parents=True, exist_ok=False)
    task = GOALS[(case - 1) % len(GOALS)]
    start = time.perf_counter()
    events = []
    final = ""
    error = ""

    def log(e):
        e["at"] = round(time.perf_counter() - start, 3)
        events.append(e)
        with (out / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(pack(e) + "\n")
        print(case, engine, e.get("number", ""), e.get("actions", e.get("name")), e["at"], flush=True)

    def model(system, messages, tools):
        names = {t["name"] for t in tools}
        if not names.issubset(PERMISSIONS | (INTERNAL if engine == "deep" else set())):
            raise ValueError("SDK 请求了范围以外的工具。")
        if not events and not PERMISSIONS.issubset(names):
            raise ValueError("首轮工具权限不完整。")
        reply, usage = open_loop.infer(backend, system, messages, tools)
        usage["promptHash"] = sha256(
            pack(open_loop.request_body(backend.model, system, messages, tools)).encode()
        ).hexdigest()
        return reply, usage

    with Research(out, excluded, outage=case == 2) as research:
        try:
            final = open_loop.run(
                engine,
                task,
                SYSTEM,
                TOOLS,
                model,
                research,
                max_calls=MAX_CALLS,
                max_tools=MAX_TOOLS,
                log=log,
                deep_python=python,
            )
        except Exception as exc:
            from lab.chat import ChatError

            error = type(exc).__name__
            if (
                isinstance(exc, (RuntimeError, ValueError, ChatError))
                and len(str(exc)) < 85
                and re.search("[一-龥]", str(exc))
            ):
                error += " " + str(exc)
        finally:
            write(out / "sources.json", research.snapshot())
            write(
                out / "result.json",
                dict(
                    engine=engine,
                    case=case,
                    task=task,
                    model=MODEL,
                    text=final,
                    error=error,
                    elapsed=round(time.perf_counter() - start, 3),
                    events=len(events),
                ),
            )
            print(case, engine, "done", len(final), error, flush=True)
    return bool(final)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", required=True)
    cli.add_argument("--cases", type=int, nargs="+", choices=[1, 2, 3, 4], default=[1, 2, 3])
    cli.add_argument("--engines", nargs="+", choices=ENGINES, default=ENGINES)
    cli.add_argument("--deep-python", type=Path, default=kernel.deep_python())
    cli.add_argument(
        "--confirm-live",
        action="store_true",
        help="同意公开检索、使用已保存的 Terra 及有限的浏览器收录、问答写入",
    )
    args = cli.parse_args()
    if not args.confirm_live or not re.fullmatch("[a-zA-Z0-9_-]{1,56}", args.run):
        cli.error("请确认公开材料、模型用量和写入范围。")
    backend = backends(11435, [], Library(Ollama(11435), credential_store=windows_store()).providers).get(
        MODEL
    )
    if not backend or MODEL not in get("library")["generators"] or backend.model != "gpt-6.1-terra":
        raise RuntimeError("无法复用拾页的 Terra 连接，终止。")
    folder = ROOT / "tmp" / args.run
    folder.mkdir(parents=True, exist_ok=True)
    frozen = folder / "contract.json"
    policy = dict(
        tasks=GOALS,
        model=MODEL,
        system=SYSTEM,
        tools=TOOLS,
        maxCalls=MAX_CALLS,
        maxTools=MAX_TOOLS,
        outage="r2 first search returns simulated HTTP 503",
        rubric=RUBRIC,
        repeat="r4 repeats r1",
    )
    if not frozen.exists():
        catalog = get("knowledge")
        # Fingerprint titles locally. No personal titles enter the model request or the search service.
        excluded = sorted(
            {
                sha256(identity(d["title"]).encode()).hexdigest()
                for d in catalog["items"] + catalog["archived"]
            }
        )
        files = [
            "lab/open_loop.py",
            "lab/semantic_transport.py",
            "tools/open_research.py",
            "lab/open_news.py",
            "lab/academic.py",
            "tools/loop_ingest.py",
            "lab/open_arxiv.py",
            "pi-runtime/open.mjs",
            "dsh-runtime/open.mjs",
            "deep-runtime/loop.py",
            "tools/compare_open.py",
        ]
        write(
            frozen,
            dict(
                policy=policy,
                excluded=excluded,
                created=datetime.now(timezone.utc).isoformat(),
                program={f: sha256((ROOT / f).read_bytes()).hexdigest() for f in files},
            ),
        )
    contract = json.loads(frozen.read_bytes())
    if policy != contract["policy"] or any(
        sha256((ROOT / f).read_bytes()).hexdigest() != h for f, h in contract["program"].items()
    ):
        raise ValueError("试验条件或代码变动，请另用新的目录。")
    for case in args.cases:
        order = list(args.engines)
        random.Random(2801 + case).shuffle(order)
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(run_case, eng, case, folder, backend, contract["excluded"], args.deep_python)
                for eng in order
            ]
            for f in futures:
                f.result()


if __name__ == "__main__":
    main()
