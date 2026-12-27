"""Constrained, single-call bridge to the locally installed Pi agent runtime."""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time


_MAX = 4 * 1024 * 1024
_TIMEOUT = 15.0


def environment():
    return {
        key: os.environ[key]
        for key in ("SystemRoot", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP")
        if key in os.environ
    }


def available(root, package):
    node = shutil.which("node")
    if not node or not (root / "node_modules" / package / "package.json").is_file():
        return False
    try:
        result = subprocess.run(
            [node, "--version"], capture_output=True, timeout=3, check=True, env=environment()
        )
        return tuple(map(int, result.stdout.decode("ascii").strip().lstrip("v").split(".")[:2])) >= (22, 19)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def complete(root, name, system, user, invoke, timeout=_TIMEOUT):
    if not isinstance(system, str) or not isinstance(user, str) or not callable(invoke):
        raise TypeError(f"Invalid {name} bridge arguments")

    def encode(obj):
        data = (json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(data) > _MAX:
            raise RuntimeError(f"{name} bridge message too large")
        return data

    initial = encode({"type": "start", "system": system, "user": user})
    proc = subprocess.Popen(
        [shutil.which("node"), str(root / "bridge.mjs")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=environment(),
        shell=False,
    )
    messages = queue.Queue()
    deadline = time.monotonic() + timeout

    def reader():
        try:
            while True:
                line = proc.stdout.readline(_MAX + 1)
                if not line:
                    messages.put(("eof", None))
                    return
                if len(line) > _MAX or not line.endswith(b"\n"):
                    messages.put(("invalid", None))
                    return
                try:
                    messages.put(("message", json.loads(line)))
                except (UnicodeError, ValueError):
                    messages.put(("invalid", None))
                    return
        except (OSError, ValueError):
            messages.put(("invalid", None))

    threading.Thread(target=reader, daemon=True).start()

    def next_message():
        try:
            kind, value = messages.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise TimeoutError(f"{name} bridge timed out") from None
        if kind != "message" or not isinstance(value, dict):
            raise RuntimeError(f"Invalid {name} bridge response")
        return value

    def write(data):
        finished = queue.Queue(maxsize=1)

        def worker():
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
                finished.put(True)
            except (OSError, ValueError):
                finished.put(False)

        threading.Thread(target=worker, daemon=True).start()
        try:
            ok = finished.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise TimeoutError(f"{name} bridge timed out") from None
        if not ok:
            raise RuntimeError(f"{name} bridge process failed")

    try:
        write(initial)
        msg = next_message()
        if msg != {"type": "invoke"}:
            raise RuntimeError(f"Invalid {name} bridge request")
        value = invoke(system, user)
        deadline = time.monotonic() + timeout
        if not isinstance(value, str):
            raise RuntimeError(f"Invalid {name} model response")
        write(encode({"type": "result", "text": value}))
        msg = next_message()
        if msg != {"type": "done", "text": value, "event": "agent_end"}:
            raise RuntimeError(f"Invalid {name} bridge result")
        proc.stdin.close()
        try:
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"{name} bridge timed out") from None
        if code != 0:
            raise RuntimeError(f"{name} bridge failed")
        try:
            kind, _ = messages.get(timeout=max(0.01, deadline - time.monotonic()))
        except queue.Empty:
            raise TimeoutError(f"{name} bridge timed out") from None
        if kind != "eof":
            raise RuntimeError(f"Unexpected {name} bridge output")
        return value
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for pipe in (proc.stdin, proc.stdout):
            if pipe and not pipe.closed:
                pipe.close()
