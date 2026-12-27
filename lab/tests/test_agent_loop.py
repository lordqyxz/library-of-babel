"""Offline loop conformance tests. SDK fixtures never access a model or the workspace."""

from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from lab import agent_loop


def finish(_):
    return {"action": "finish", "argument": "done"}


def search(_):
    return {"action": "search", "argument": "term"}


class ResearchLoopTests(unittest.TestCase):
    def replay(self, engine):
        caller = threading.get_ident()
        steps = []

        def decide(history):
            self.assertEqual(threading.get_ident(), caller)
            self.assertEqual(history, steps)
            if not history:
                return {"action": "search", "argument": "多行\n内容"}
            if len(history) == 1:
                value = history[0]["observation"]
                history[0]["observation"] = "tampered"
                return {"action": "read", "argument": value}
            return {"action": "finish", "argument": history[-1]["observation"]}

        def execute(action, argument):
            self.assertEqual(threading.get_ident(), caller)
            text = action + " · " + argument
            steps.append({"action": action, "argument": argument, "observation": text})
            return text

        result = agent_loop.run(engine, "检索后阅读原文", ["search", "read"], decide, execute, 3)
        self.assertEqual(
            result, {"text": "read · search · 多行\n内容", "turns": 3, "tools": 2, "history": steps}
        )

    def test_native(self):
        self.replay("native")

    def test_pi_sdk(self):
        self.real_replay("pi")

    def test_dsh_sdk(self):
        self.real_replay("dsh")

    def real_replay(self, engine):
        if not agent_loop._SDKS[engine].available():
            self.skipTest(f"Local {engine} SDK unavailable")
        self.replay(engine)

    def test_budget_includes_finish_and_blocks_unreviewable_write(self):
        execute = Mock(return_value="ok")
        with self.assertRaisesRegex(RuntimeError, "轮次上限"):
            agent_loop.run("native", "test", ["search"], search, execute, 2)
        execute.assert_called_once_with("search", "term")
        result = agent_loop.run("native", "test", ["search"], finish, execute, 1)
        self.assertEqual(result, {"text": "done", "turns": 1, "tools": 0, "history": []})
        execute.assert_called_once()

    def test_inputs_and_decisions_are_bounded(self):
        execute = Mock()
        for engine, actions, max_turns in [
            ("external", ["ok"], 1),
            ("native", ["finish"], 2),
            ("native", [], 1),
            ("native", ["a", "a"], 2),
            ("native", ["a"], True),
            ("native", ["a"], 65),
        ]:
            with self.subTest(engine=engine, actions=actions, limit=max_turns), self.assertRaises(ValueError):
                agent_loop.run(engine, "test", actions, finish, execute, max_turns)
        for choice in [
            None,
            {"action": "delete", "argument": "secret"},
            {"action": "search", "argument": {}},
            {"action": "search", "argument": "query", "extra": "ignored"},
            {"action": "search"},
        ]:
            with self.subTest(choice=choice), self.assertRaises(ValueError):
                agent_loop.run("native", "test", ["search"], lambda _: choice, execute)
        with patch.object(agent_loop, "_LIMIT", 128), self.assertRaises(ValueError):
            agent_loop.run(
                "native", "test", ["search"], lambda _: {"action": "search", "argument": "x" * 129}, execute
            )
        execute.assert_not_called()
        with self.assertRaises(ValueError):
            agent_loop.run("native", "test", ["search"], search, lambda *_: None)

    def test_sdk_unavailable_never_falls_back(self):
        decide = Mock()
        with (
            patch.object(agent_loop.pi_bridge, "available", return_value=False),
            self.assertRaises(RuntimeError),
        ):
            agent_loop.run("pi", "test", ["search"], decide, Mock())
        decide.assert_not_called()


@contextmanager
def fake_sdk(script):
    """Substitute a temporary stdio peer even on hosts without Node."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "pi-runtime" / "loop.mjs"
        path.parent.mkdir()
        path.write_text('import json, time, sys\ninput()\n' + script + '\n', encoding="utf-8")
        original = subprocess.Popen
        children = []

        def spawn(*args, **kwargs):
            child = original(*args, **kwargs)
            children.append(child)
            return child

        with (
            patch.object(agent_loop, "_ROOT", root),
            patch.object(agent_loop.pi_bridge, "available", return_value=True),
            patch.object(agent_loop.shutil, "which", return_value=sys.executable),
            patch.object(agent_loop.subprocess, "Popen", side_effect=spawn),
        ):
            yield children


_MODEL = """print('{"type":"model"}', flush=True)
choice = json.loads(input())
"""
_DONE = """print('{"type":"done","text":"done","turns":1,"tools":0}', flush=True)
"""
_TOOL = """print('{"type":"tool","action":"search","argument":"term"}', flush=True)
"""


class ProtocolTests(unittest.TestCase):
    def test_nonmatching_tool_payload_cannot_execute(self):
        for body in [
            '{"type":"tool","action":"search","argument":"secret"}',
            '{"type":"tool","action":"other","argument":"term"}',
            '{"type":"tool","action":"other","action":"search","argument":"term"}',
            '{"type":"model"}',
            'secret',
            '["secret"]',
        ]:
            execute = Mock()
            with self.subTest(body=body), fake_sdk(_MODEL + f"print({body!r}, flush=True)"):
                with self.assertRaises(RuntimeError) as caught:
                    agent_loop.run("pi", "test", ["search", "other"], search, execute)
                self.assertNotIn("secret", str(caught.exception))
                execute.assert_not_called()

    def test_duplicate_tool_cannot_repeat_write(self):
        execute = Mock(return_value="ok")
        with fake_sdk(_MODEL + _TOOL + "input()\n" + _TOOL), self.assertRaises(RuntimeError):
            agent_loop.run("pi", "test", ["search"], search, execute)
        execute.assert_called_once_with("search", "term")

    def test_bad_counts_extra_output_failure_or_oversized_response_rejected(self):
        for response in [
            _DONE.replace('"turns":1', '"turns":true'),
            _DONE.replace('"tools":0', '"tools":1'),
            _DONE.replace('"text":"done"', '"text":"other"'),
            _DONE + "print('secret')",
            _DONE + "sys.exit(1)",
            "print('x' * 513)",
        ]:
            with (
                self.subTest(response=response),
                fake_sdk(_MODEL + response),
                patch.object(agent_loop, "_LIMIT", 512),
                self.assertRaises(RuntimeError),
            ):
                agent_loop.run("pi", "test", ["search"], finish, Mock())

    def test_callback_failure_kills_child_and_preserves_original_exception(self):
        with fake_sdk(_MODEL + _TOOL + "time.sleep(60)") as children:
            with self.assertRaisesRegex(LookupError, "callback"):
                agent_loop.run("pi", "test", ["search"], search, Mock(side_effect=LookupError("callback")))
            self.assertIsNotNone(children[0].poll())

    def test_unresponsive_peer_killed(self):
        with fake_sdk("time.sleep(60)") as children, patch.object(agent_loop, "_TIMEOUT", 0.1):
            with self.assertRaises(TimeoutError):
                agent_loop.run("pi", "test", ["search"], finish, Mock())
            self.assertIsNotNone(children[0].poll())

    def test_model_callback_not_charged_against_next_pipe_read(self):
        def slow(history):
            time.sleep(0.6)
            return finish(history)

        with fake_sdk(_MODEL + _DONE), patch.object(agent_loop, "_TIMEOUT", 0.5):
            result = agent_loop.run("pi", "test", ["search"], slow, Mock())
        self.assertEqual(result["text"], "done")


if __name__ == "__main__":
    unittest.main()
