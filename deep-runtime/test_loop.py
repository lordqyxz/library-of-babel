"""Offline integration with the real SDK and a scripted parent process."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest


SCRIPT = Path(__file__).with_name("loop.py").resolve()
COMMAND = [sys.executable, "-I", "-B", str(SCRIPT)]
ENV = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if k in os.environ}
SEARCH = {
    "name": "search_papers",
    "description": "检索论文摘要",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
}
START = {"type": "start", "task": "核实试验条件", "system": "标明出处", "tools": [SEARCH], "maxCalls": 8}


def line(data):
    return json.dumps(data, ensure_ascii=False).encode() + b"\n"


def call(cid, name, **kwargs):
    return {"id": cid, "name": name, "arguments": kwargs}


def reply(*calls, text=""):
    return {"type": "reply", "text": text, "calls": list(calls)}


class LoopTests(unittest.TestCase):
    def drive(self, *replies, budget=8, fail=False, bad_observation=False):
        events = []
        responses = iter(replies)
        with subprocess.Popen(
            COMMAND, env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as child:
            deadline = threading.Timer(45, child.kill)
            deadline.start()
            try:
                child.stdin.write(line({**START, "maxCalls": budget}))
                child.stdin.flush()
                for raw in child.stdout:
                    self.assertLessEqual(len(raw), 4 * 1024 * 1024 + 1)
                    event = json.loads(raw)
                    events.append(event)
                    if event["type"] == "model":
                        response = next(responses)
                    elif event["type"] == "tool":
                        self.assertEqual(event["name"], SEARCH["name"])
                        response = {"type": "observation", "text": "证据 " + event["query"]}
                        if bad_observation:
                            response = {"type": "unexpected", "text": "private data"}
                    else:
                        break
                    child.stdin.write(line(response))
                    child.stdin.flush()
                self.assertEqual(child.stdout.read(), b"")
                self.assertEqual(child.stderr.read(), b"")
                self.assertEqual(child.wait(), 1 if fail else 0)
            finally:
                deadline.cancel()
                if child.poll() is None:
                    child.kill()
        self.assertEqual(list(responses), [])
        if fail:
            self.assertEqual(events[-1], {"type": "error"})
        else:
            self.assertEqual(events[-1], {"type": "done", "text": replies[-1]["text"]})
        return events[:-1]

    def test_native_memory_plans_and_isolated_child(self):
        plan = call("p", "write_todos", todos=[{"content": "核对", "status": "in_progress"}])
        write = call("w", "write_file", file_path="/memo.md", content="虚拟文件内容")
        read = call("r", "read_file", file_path="/memo.md")
        task = call("t", "task", description="查找真机试验", subagent_type="general-purpose")
        search = call("s", SEARCH["name"], query="真机\n论文")
        first, saved, written, loaded, child, tool, found, parent = self.drive(
            reply(plan, text="先计划"), reply(write), reply(read), reply(task),
            reply(search), reply(text="找到一篇"), reply(text="复核完成"), budget=7,
        )
        self.assertIn(START["system"], first["system"])
        self.assertIn("write_todos", first["system"])
        self.assertEqual(first["messages"], [{"role": "user", "text": START["task"]}])
        self.assertEqual(
            {t["name"] for t in first["tools"]},
            {"ls", "read_file", "write_file", "edit_file", "delete", "glob", "grep", "task", "write_todos", SEARCH["name"]},
        )
        self.assertEqual(saved["messages"][-2], {"role": "assistant", "text": "先计划", "calls": [plan]})
        self.assertIn("核对", saved["messages"][-1]["text"])
        self.assertEqual(written["messages"][-1]["callId"], "w")
        self.assertIn("虚拟文件内容", loaded["messages"][-1]["text"])
        self.assertEqual(child["messages"], [{"role": "user", "text": "查找真机试验"}])
        self.assertTrue(child["system"])
        self.assertNotEqual(child["system"], first["system"])
        self.assertNotIn("task", {t["name"] for t in child["tools"]})
        for request in (first, child, parent):
            self.assertIn(SEARCH, request["tools"])
            self.assertNotIn("execute", {t["name"] for t in request["tools"]})
        self.assertEqual(tool, {"type": "tool", "name": SEARCH["name"], "query": "真机\n论文"})
        self.assertEqual(found["messages"][-1], {"role": "tool", "callId": "s", "text": "证据 真机\n论文"})
        self.assertEqual(parent["messages"][-1], {"role": "tool", "callId": "t", "text": "找到一篇"})
        self.assertNotIn(found["messages"][-1], parent["messages"])

    def test_parallel_tools_keep_their_own_observations(self):
        calls = [call(str(i), SEARCH["name"], query=f"资料{i}") for i in range(4)]
        first, *tools, last = self.drive(reply(*calls), reply(text="汇总"), budget=2)
        self.assertCountEqual([t["query"] for t in tools], [f"资料{i}" for i in range(4)])
        self.assertEqual(last["messages"][:1], first["messages"])
        self.assertEqual(last["messages"][1]["calls"], calls)
        results = {m["callId"]: m["text"] for m in last["messages"][2:]}
        self.assertEqual(results, {str(i): f"证据 资料{i}" for i in range(4)})

    def test_child_counts_against_parent_budget(self):
        task = call("t", "task", description="核对", subagent_type="general-purpose")
        events = self.drive(reply(task), reply(text="完成"), budget=2, fail=True)
        self.assertEqual([e["type"] for e in events], ["model", "model"])

    def test_disallowed_and_malformed_calls_stop_before_dispatch(self):
        for bad in (
            call("1", "execute", command="private data"),
            call("1", SEARCH["name"], query="paper", extra="private data"),
        ):
            with self.subTest(name=bad["name"]):
                events = self.drive(reply(bad), fail=True)
                self.assertEqual([e["type"] for e in events], ["model"])

    def test_protocol_error_does_not_turn_into_a_tool_result(self):
        events = self.drive(reply(call("x", SEARCH["name"], query="论文")), fail=True, bad_observation=True)
        self.assertEqual([e["type"] for e in events], ["model", "tool"])

    def test_invalid_start_and_oversize_fail_without_echoing_input(self):
        for data in (
            line({**START, "maxCalls": True}),
            line({**START, "tools": [SEARCH, SEARCH]}),
            line({**START, "tools": [{**SEARCH, "name": "execute"}]}),
            line({**START, "tools": [{**SEARCH, "parameters": {}}]}),
            b"\xffprivate data\n",
            line({**START, "task": "x" * (4 * 1024 * 1024)}),
        ):
            result = subprocess.run(COMMAND, env=ENV, input=data, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(result.stdout, b'{"type":"error"}\n')


if __name__ == "__main__":
    unittest.main()
