"""Bounded research loops. The host owns model access, permissions and tool I/O."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from . import dsh_bridge, pi_bridge, sdk_bridge


_ROOT = Path(__file__).resolve().parents[1]
_LIMIT = 4 * 1024 * 1024
_TIMEOUT = 15.0
_SDKS = {"pi": pi_bridge, "dsh": dsh_bridge}


def _encode(message):
    try:
        line = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    except UnicodeError:
        raise ValueError("研究任务含无效字符。") from None
    if len(line) > _LIMIT:
        raise ValueError("研究任务的单条消息过长。")
    return line


def _object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError
    return value


class _Channel:
    """Only pipe I/O runs off-thread. Model and browser time is outside the SDK timeout."""

    def __init__(self, process, pool):
        self.process = process
        self.pool = pool

    def _io(self, operation, *args):
        try:
            return self.pool.submit(operation, *args).result(timeout=_TIMEOUT)
        except TimeoutError:
            raise TimeoutError("等待研究内核响应超时。") from None
        except (OSError, ValueError):
            raise RuntimeError("研究内核通信失败。") from None

    def send(self, line):
        self._io(self.process.stdin.write, line)
        self._io(self.process.stdin.flush)

    def receive(self):
        line = self._io(self.process.stdout.readline, _LIMIT + 1)
        if len(line) > _LIMIT or not line.endswith(b"\n"):
            raise RuntimeError("研究内核的消息不完整或过长。")
        try:
            message = json.loads(line.decode("utf-8"), object_pairs_hook=_object)
        except (ValueError, RecursionError):
            raise RuntimeError("研究内核的消息格式无效。") from None
        if not isinstance(message, dict):
            raise RuntimeError("研究内核没有返回对象。")
        return message

    def expect(self, expected):
        message = self.receive()
        # JSON booleans and floats can compare equal to integers in Python.
        if message != expected or any(type(message[key]) is not type(value) for key, value in expected.items()):
            raise RuntimeError("研究内核的动作或结果与任务记录不符。")

    def finish(self):
        self._io(self.process.stdin.close)
        if self._io(self.process.stdout.read, 1) or self._io(self.process.wait) != 0:
            raise RuntimeError("研究内核未正常结束。")


@contextmanager
def _sdk(engine):
    node = shutil.which("node")
    script = _ROOT / f"{engine}-runtime" / "loop.mjs"
    if not node or not script.is_file() or not _SDKS[engine].available():
        raise RuntimeError(f"{engine} 研究内核不可用，请检查本机依赖。")
    with _process([node, str(script)]) as channel:
        yield channel


@contextmanager
def _process(command):
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=sdk_bridge.environment(),
            shell=False,
        )
    except OSError:
        raise RuntimeError("无法启动研究内核。") from None
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            yield _Channel(process, pool)
        finally:
            # Kill before joining the I/O worker. It might still be waiting on a pipe.
            if process.poll() is None:
                process.kill()
            process.wait()
            for stream in (process.stdin, process.stdout):
                if not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass


def run(
    engine: str,
    task: str,
    actions: list[str],
    decide: Callable[[list[dict]], dict],
    execute: Callable[[str, str], str],
    max_turns: int = 12,
) -> dict:
    """Run a sequence of approved actions, reserving the last turn for finish.

    The decision callback receives a snapshot of completed steps only. The tool
    callback must validate action-specific arguments before making any changes.
    No SDK failure causes a retry or a fallback to a different runtime.
    """
    if not isinstance(engine, str) or engine not in ("native", *_SDKS):
        raise ValueError("未知的研究内核。")
    if not isinstance(task, str) or not task.strip() or not callable(decide) or not callable(execute):
        raise ValueError("请提供研究任务与模型、操作回调。")
    if type(max_turns) is not int or not 1 <= max_turns <= 64:
        raise ValueError("研究任务轮次应在 1 至 64 之间。")
    if (
        not isinstance(actions, list)
        or not actions
        or any(not isinstance(a, str) or not a.strip() or a == "finish" for a in actions)
        or len(set(actions)) != len(actions)
    ):
        raise ValueError("研究操作列表无效。")
    allowed = frozenset(actions)
    start = _encode({"type": "start", "task": task, "actions": actions, "maxTurns": max_turns})
    history = []

    def decision():
        choice = decide([step.copy() for step in history])
        if (
            not isinstance(choice, dict)
            or set(choice) != {"action", "argument"}
            or not isinstance(choice["action"], str)
            or not isinstance(choice["argument"], str)
        ):
            raise ValueError("研究决策格式无效。")
        action, argument = choice["action"], choice["argument"]
        if action != "finish":
            if action not in allowed:
                raise ValueError("研究操作未获授权。")
            if len(history) + 1 >= max_turns:
                raise RuntimeError("已达到研究任务轮次上限。")
        line = _encode({"type": "decision", "action": action, "argument": argument})
        return action, argument, line

    def observe(action, argument):
        text = execute(action, argument)
        if not isinstance(text, str):
            raise ValueError("研究操作须返回文本。")
        line = _encode({"type": "observation", "text": text})
        history.append({"action": action, "argument": argument, "observation": text})
        return line

    def result(text):
        return {"text": text, "turns": len(history) + 1, "tools": len(history)}

    if engine == "native":
        while True:
            action, argument, _ = decision()
            if action == "finish":
                return {**result(argument), "history": history}
            observe(action, argument)

    with _sdk(engine) as channel:
        channel.send(start)
        while True:
            channel.expect({"type": "model"})
            action, argument, line = decision()
            channel.send(line)
            if action == "finish":
                final = result(argument)
                channel.expect({"type": "done", **final})
                channel.finish()
                return {**final, "history": history}
            channel.expect({"type": "tool", "action": action, "argument": argument})
            channel.send(observe(action, argument))
