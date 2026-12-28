"""Offline, scripted hosts for native, Pi, DSH and Deep Agents research loops."""

from contextlib import nullcontext
import json
import unittest
from unittest.mock import Mock, patch

from lab import kernel, open_loop
from lab.chat import ChatBackend, ChatError


TASK = "核对两份摘要"
SYSTEM = "仅使用允许的资料。"
TOOLS = [open_loop.tool("read_source", "按编号读取摘要")]
BACKEND = ChatBackend("gpt-6.1-terra", True, _key="synthetic-test-marker")
USER = {"role": "user", "text": TASK}


def call(cid="a", query="S1", name="read_source"):
    return {"id": cid, "name": name, "arguments": {"query": query}}


def reply(*calls, text=""):
    return {"text": text, "calls": list(calls)}, {}


def run(engine, model, execute, **kwargs):
    return open_loop.run(engine, TASK, SYSTEM, TOOLS, model, execute, **kwargs)


def function(cid="a", arguments='{"query":"S1"}'):
    return {"type": "function_call", "name": "read_source", "call_id": cid, "arguments": arguments}


def message(text):
    return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}


class ResponsesTests(unittest.TestCase):
    def infer(self, *output, model=BACKEND.model):
        result = {
            "model": model,
            "output": list(output),
            "usage": {"input_tokens": 14, "output_tokens": 9, "input_tokens_details": {"cached_tokens": 3}},
        }
        with patch.object(open_loop, "_responses", return_value=result) as send:
            parsed = open_loop.infer(BACKEND, SYSTEM, [USER], TOOLS)
        send.assert_called_once()
        body = send.call_args.args[1]
        self.assertIs(body["store"], False)
        self.assertEqual(body["model"], BACKEND.model)
        self.assertNotIn(BACKEND._key, repr(body))
        return parsed

    def test_text_and_multiple_calls_keep_ids_usage_and_dated_snapshot(self):
        snapshot = BACKEND.model + "-2026-12-01"
        parsed, usage = self.infer(
            {"type": "reasoning"},
            message("先核对"),
            function(),
            function("b", '{"query":"S2"}'),
            model=snapshot,
        )
        self.assertEqual(parsed, reply(call(), call("b", "S2"), text="先核对")[0])
        self.assertEqual(usage, {"model": snapshot, "input": 14, "output": 9, "cached": 3})
        messages = [
            USER,
            {"role": "assistant", **parsed},
            {"role": "tool", "callId": "b", "text": "摘要二"},
            {"role": "tool", "callId": "a", "text": "摘要一"},
        ]
        body = open_loop.request_body(BACKEND.model, SYSTEM, messages, TOOLS)
        self.assertEqual([p.get("call_id") for p in body["input"]], [None, None, "a", "b", "b", "a"])
        self.assertEqual(json.loads(body["input"][2]["arguments"]), {"query": "S1"})
        self.assertEqual(
            body["input"][-1], {"type": "function_call_output", "call_id": "a", "output": "摘要一"}
        )
        self.assertEqual(body["tools"][0]["parameters"], TOOLS[0]["parameters"])

    def test_other_model_or_different_variant_rejected(self):
        for model in ("other-model", BACKEND.model + "-mini", BACKEND.model + "-2026-12-01-extra"):
            with self.subTest(model=model), self.assertRaises(ChatError):
                self.infer(message("回答"), model=model)

    def test_sensitive_reply_and_arguments_are_never_forwarded(self):
        for part in (message(BACKEND._key), function(arguments=json.dumps({"query": BACKEND._key}))):
            with self.subTest(kind=part["type"]):
                with self.assertRaises(ChatError) as failure:
                    self.infer(part)
                self.assertNotIn(BACKEND._key, str(failure.exception))

    def test_invalid_and_ambiguous_calls_rejected(self):
        for parts in (
            [function(), function()],
            [function("")],
            [function("  ")],
            [function(arguments='{"query":"S1","query":"S2"}')],
            [function(arguments="[]")],
            [function(arguments="{")],
            [message(" ")],
            [{"type": "unexpected"}],
            [],
        ):
            with self.subTest(parts=parts), self.assertRaises(ChatError):
                self.infer(*parts)


class HostTests(unittest.TestCase):
    def test_disallowed_calls_never_reach_the_tool(self):
        for bad in (
            call(name="unregistered"),
            call(query=1),
            {**call(), "arguments": {"query": "S1", "extra": True}},
        ):
            with self.subTest(bad=bad):
                execute = Mock(return_value="不应调用")
                model = Mock(side_effect=[reply(bad), reply(text="无结果")])
                try:
                    run("native", model, execute)
                except ValueError:
                    pass  # Rejecting the entire invalid batch also fails closed.
                else:
                    observation = model.call_args.args[1][-1]
                    self.assertEqual((observation["role"], observation["callId"]), ("tool", "a"))
                    self.assertTrue(observation["text"])
                execute.assert_not_called()

    def test_duplicate_call_id_aborts_before_either_operation(self):
        model = Mock(side_effect=[reply(call(), call(query="S2")), reply(text="完成")])
        execute = Mock(return_value="不应调用")
        with self.assertRaises((ValueError, RuntimeError)):
            run("native", model, execute)
        execute.assert_not_called()

    def test_invalid_budgets_and_duplicate_registration_do_not_start(self):
        execute = Mock()
        for key, values in (("max_calls", (0, 65, True, 1.5)), ("max_tools", (0, 257, True, 1.5))):
            for value in values:
                with self.subTest(key=key, value=value):
                    model = Mock(return_value=reply(text="完成"))
                    with self.assertRaises(ValueError):
                        run("native", model, execute, **{key: value})
                    model.assert_not_called()
        model = Mock()
        with self.assertRaises(ValueError):
            open_loop.run("native", TASK, SYSTEM, TOOLS * 2, model, execute)
        model.assert_not_called()
        execute.assert_not_called()

    def test_last_model_call_cannot_dispatch_unreviewable_actions(self):
        model = Mock(return_value=reply(call()))
        execute = Mock(return_value="不应调用")
        with self.assertRaises((RuntimeError, ValueError)):
            run("native", model, execute, max_calls=1)
        model.assert_called_once()
        execute.assert_not_called()
        self.assertEqual(
            run("native", Mock(return_value=reply(text="无资料")), execute, max_calls=1), "无资料"
        )

    def test_tool_budget_closes_and_bad_tool_output_stops_without_retry(self):
        execute = Mock(return_value="原文")
        model = Mock(side_effect=[reply(call(), call("b", "S2")), reply(text="只核对了 S1")])
        events = []
        self.assertEqual(run("native", model, execute, max_tools=1, log=events.append), "只核对了 S1")
        execute.assert_called_once_with("read_source", "S1")
        system, messages, tools = model.call_args.args
        self.assertEqual(tools, [])
        self.assertIn("未知", system)
        self.assertEqual(messages[-2], {"role": "tool", "callId": "a", "text": "原文"})
        self.assertEqual(messages[-1]["callId"], "b")
        self.assertIn("未执行", messages[-1]["text"])
        self.assertEqual([e["event"] for e in events], ["model", "tool", "model"])
        self.assertEqual(events[-1]["available"], [])
        for callback, error in (
            (Mock(return_value=None), ValueError),
            (Mock(side_effect=LookupError), LookupError),
        ):
            with self.subTest(error=error), self.assertRaises(error):
                run("native", Mock(return_value=reply(call())), callback)
            callback.assert_called_once()

    def test_closing_is_reserved_and_rejects_tool_requests(self):
        execute = Mock(return_value="原文")
        model = Mock(return_value=reply(text="目前没有已核实的资料"))
        self.assertEqual(run("native", model, execute, max_calls=1), "目前没有已核实的资料")
        self.assertEqual(model.call_args.args[2], [])
        with self.assertRaisesRegex(RuntimeError, "模型调用上限"):
            run("native", Mock(return_value=reply(call())), execute, max_calls=1)
        execute.assert_not_called()
        model = Mock(side_effect=[reply(call()), reply(call("b", "S2"))])
        with self.assertRaisesRegex(RuntimeError, "工具调用上限"):
            run("native", model, execute, max_tools=1)
        execute.assert_called_once_with("read_source", "S1")

    def test_soft_deadline_closes_between_actions_and_reports_unexecuted_requests(self):
        model = Mock(side_effect=[reply(call("a"), call("b", "S2")), reply(text="只参考已查原文")])
        execute = Mock(return_value="第一条原文")
        self.assertEqual(run("native", model, execute, finish_when=lambda: bool(execute.call_count)),
                         "只参考已查原文")
        execute.assert_called_once_with("read_source", "S1")
        _, messages, tools = model.call_args.args
        self.assertEqual(tools, [])
        self.assertEqual(messages[-2]["text"], "第一条原文")
        self.assertIn("未执行", messages[-1]["text"])

    def test_batch_invalid_and_duplicate_requests_count_only_execution(self):
        invalid = call("invalid", name="unknown")
        model = Mock(side_effect=[reply(invalid, call("a"), call("b"), call("c")), reply(text="完成")])
        execute = Mock(return_value="原文")
        events = []
        self.assertEqual(run("native", model, execute, max_calls=2, max_tools=2, log=events.append), "完成")
        self.assertEqual(execute.call_count, 2)
        observations = model.call_args.args[1][-4:]
        self.assertEqual([m["callId"] for m in observations], ["invalid", "a", "b", "c"])
        self.assertIn("无效", observations[0]["text"])
        self.assertIn("未执行", observations[-1]["text"])
        self.assertEqual(sum(e["event"] == "tool" for e in events), 2)

    def test_unapproved_changed_or_replayed_sdk_request_never_executes(self):
        ask = {"type": "model", "system": SYSTEM, "messages": [USER], "tools": TOOLS}
        tool = {"type": "tool", "name": "read_source", "query": "S1"}
        for case, events, count in (
            ("no model", [tool], 0),
            ("different query", [ask, {**tool, "query": "S2"}], 0),
            ("different tool", [ask, {**tool, "name": "unregistered"}], 0),
            ("replay", [ask, tool, tool], 1),
            ("stale authorization", [ask, ask, tool, {"type": "done", "text": "已结束"}], 0),
        ):
            channel = Mock()
            channel.receive.side_effect = events
            model = Mock(side_effect=[reply(call()), reply(text="已结束")])
            execute = Mock(return_value="原文")
            with (
                self.subTest(case=case),
                patch.object(open_loop, "command", return_value=["offline"]),
                patch.object(open_loop, "_process", return_value=nullcontext(channel)),
            ):
                with self.assertRaises((ValueError, RuntimeError)):
                    run("pi", model, execute)
                self.assertEqual(execute.call_count, count)

    def test_forged_final_is_not_accepted(self):
        channel = Mock()
        channel.receive.side_effect = [
            {"type": "model", "system": SYSTEM, "messages": [USER], "tools": TOOLS},
            {"type": "done", "text": "伪造的结果"},
        ]
        with (
            patch.object(open_loop, "command", return_value=["offline"]),
            patch.object(open_loop, "_process", return_value=nullcontext(channel)),
            self.assertRaises(RuntimeError),
        ):
            run("dsh", Mock(return_value=reply(text="实际结果")), Mock())
        channel.finish.assert_not_called()


class InstalledKernelTests(unittest.TestCase):
    """Exercise the actual entry scripts. Only the model and tool callbacks are synthetic."""

    def replay(self, engine):
        events = []
        first = reply(call(), call("b", "S2"), text="核对资料")
        observations = {"S1": '{"error":"该来源暂时不可用"}', "S2": "第二份原文\n保留条件。"}

        def model(system, messages, tools):
            self.assertIn(SYSTEM, system)
            names = {tool["name"] for tool in tools}
            if engine == "native" and len(messages) > 1:
                self.assertEqual(names, set())
            else:
                self.assertIn("read_source", names)
            self.assertNotIn("execute", names)
            if engine not in ("deep", "native"):
                self.assertEqual(names, {"read_source"})
            self.assertEqual(messages[0], USER)
            if len(messages) == 1:
                return first
            self.assertEqual(messages[1], {"role": "assistant", **first[0]})
            results = {m["callId"]: m["text"] for m in messages[2:] if m["role"] == "tool"}
            self.assertEqual(results, {"a": observations["S1"], "b": observations["S2"]})
            return reply(text="仅有第二份资料可用")

        def execute(name, query):
            self.assertEqual(name, "read_source")
            return observations[query]

        result = run(
            engine,
            model,
            execute,
            max_calls=2,
            max_tools=2,
            deep_python=kernel.deep_python(),
            log=events.append,
        )
        self.assertEqual(result, "仅有第二份资料可用")
        self.assertEqual([e["event"] for e in events], ["model", "tool", "tool", "model"])
        self.assertEqual([e["number"] for e in events if e["event"] == "model"], [1, 2])
        self.assertCountEqual([e["query"] for e in events if e["event"] == "tool"], ["S1", "S2"])

    def test_native(self):
        self.replay("native")

    def test_pi(self):
        if not kernel.pi_available():
            self.skipTest("Local Pi SDK unavailable")
        self.replay("pi")

    def test_dsh(self):
        if not kernel.dsh_available():
            self.skipTest("Local DSH SDK unavailable")
        self.replay("dsh")

    def test_deep_agents(self):
        if not kernel.deep_available():
            self.skipTest("Local Deep Agents environment unavailable")
        self.replay("deep")

    def test_deep_parallel_tasks_keep_their_own_pending_actions(self):
        if not kernel.deep_available():
            self.skipTest("Local Deep Agents environment unavailable")
        events = []

        def model(system, messages, tools):
            if messages == [USER]:
                return reply(
                    *[
                        {
                            "id": "p" + key,
                            "name": "task",
                            "arguments": {"description": key, "subagent_type": "general-purpose"},
                        }
                        for key in ("S1", "S2")
                    ]
                )
            if messages[0] == USER:
                answers = {m["callId"]: m["text"] for m in messages if m["role"] == "tool"}
                self.assertEqual(answers, {"pS1": "摘要 S1", "pS2": "摘要 S2"})
                return reply(text="均已核对")
            # These are independent child transcripts. Their local IDs can coincide.
            key = messages[0]["text"]
            self.assertNotIn("task", {t["name"] for t in tools})
            if len(messages) == 1:
                return reply(call("shared", key))
            self.assertEqual(messages[-1], {"role": "tool", "callId": "shared", "text": "摘要 " + key})
            return reply(text=messages[-1]["text"])

        result = run(
            "deep",
            model,
            lambda name, query: "摘要 " + query,
            deep_python=kernel.deep_python(),
            max_calls=6,
            max_tools=2,
            log=events.append,
        )
        self.assertEqual(result, "均已核对")
        self.assertEqual(sum(e["event"] == "model" for e in events), 6)
        self.assertCountEqual([e["query"] for e in events if e["event"] == "tool"], ["S1", "S2"])
