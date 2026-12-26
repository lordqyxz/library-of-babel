"""在临时数据库中验证插件、工作流、并发和日志边界。"""

import json
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from lab.runtime import Runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "state" / "runtime.sqlite3"
        self.runtime = Runtime(self.path)

    def wait_for_end(self, key: str) -> dict:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = next(row for row in self.runtime.runs() if row["id"] == key)
            if row["status"] != "running":
                return row
            time.sleep(0.01)
        self.fail("后台任务没有按时结束")

    def test_chain_returns_only_last_result(self) -> None:
        first = Mock(return_value={"value": 5, "_summary": "已取出一个数字"})
        last = Mock(side_effect=lambda data: {"sum": data["_previous"]["value"] + data["n"]})
        self.runtime.register("read", "取数", "读取", first, optional=False)
        self.runtime.register("math.sum", "求和", "相加", last, access="本机计算")
        args = {"n": 3, "_previous": "用户内容"}
        result = self.runtime.run("demo", "计算", [("read", {}), ("math.sum", args)])
        self.assertEqual(result["result"], {"sum": 8})
        first.assert_called_once_with({"_previous": None})
        last.assert_called_once_with({"n": 3, "_previous": {"value": 5}})
        self.assertEqual(args["_previous"], "用户内容")
        log, = self.runtime.runs()
        self.assertEqual(log["id"], result["id"])
        self.assertEqual(log["status"], "done")
        self.assertTrue(log["started"].endswith("+08:00") and log["ended"])
        self.assertEqual([s["status"] for s in log["steps"]], ["done", "done"])
        self.assertEqual(log["steps"][0]["summary"], "已取出一个数字")
        self.assertEqual(self.runtime.tools()[1]["access"], "本机计算")
        self.assertNotIn("handler", self.runtime.tools()[0])

    def test_all_steps_preflight_before_any_handler(self) -> None:
        handler = Mock(return_value={})
        self.runtime.register("read", "读取", "", handler, optional=False)
        self.runtime.register("export", "导出", "", handler)
        self.runtime.enable("export", False)
        with self.assertRaises(ValueError):
            self.runtime.enable("read", False)
        with self.assertRaises(ValueError):
            self.runtime.register("read", "重复", "", handler)
        for plan in ([], [("read", {})] * 17, [("read", {}), ("unknown", {})],
                     [("read", {}), ("export", {})], [("read", None)]):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.runtime.run("app", "预检", plan)
        handler.assert_not_called()
        self.assertEqual(self.runtime.runs(), [])

    def test_switch_survives_restart(self) -> None:
        self.runtime.register("export", "导出", "", lambda _: {})
        self.runtime.enable("export", False)
        for expected in (False, True):
            restored = Runtime(self.path)
            restored.register("export", "导出", "", lambda _: {})
            self.assertEqual(restored.tools()[0]["enabled"], expected)
            restored.enable("export", True)

    def test_sync_error_and_log_privacy(self) -> None:
        secret = "sk-ExampleSecret9999999"
        self.runtime.register("read", "获取", "", lambda _: {
            "text": "正文不应落盘", "_summary": "Bearer " + secret,
        })
        self.runtime.register("fail", "处理", "", Mock(side_effect=ValueError("请缩小选择范围。")))
        after = Mock(return_value={})
        self.runtime.register("after", "后续", "", after)
        with self.assertRaisesRegex(ValueError, "请缩小选择范围"):
            self.runtime.run("test", secret, [
                ("read", {"input": "请求内容", "key": secret}), ("fail", {}), ("after", {}),
            ])
        after.assert_not_called()
        record, = self.runtime.runs()
        self.assertEqual(record["status"], "failed")
        self.assertEqual([s["status"] for s in record["steps"]], ["done", "failed", "skipped"])
        self.assertTrue(record["error"])
        data = self.path.read_bytes()
        for value in (secret, "请求内容", "正文不应落盘", "请缩小选择范围"):
            self.assertNotIn(value.encode(), data)
            self.assertNotIn(value, json.dumps(record, ensure_ascii=False))

    def test_unsafe_exceptions_and_invalid_results(self) -> None:
        self.runtime.register("exception", "插件", "", Mock(side_effect=RuntimeError("private response")))
        self.runtime.register("invalid", "无效", "", lambda _: None)
        with self.assertRaisesRegex(ValueError, "插件执行失败"):
            self.runtime.run("test", "异常", [("exception", {})])
        with self.assertRaisesRegex(ValueError, "有效结果"):
            self.runtime.run("test", "结果", [("invalid", {})])
        key = self.runtime.run("test", "后台", [("exception", {})], background=True)["id"]
        self.assertEqual(self.wait_for_end(key)["status"], "failed")
        self.assertNotIn(b"private response", self.path.read_bytes())
        self.assertEqual(self.runtime.runs(1)[0]["label"], "后台")

    def test_concurrent_calls_use_independent_previous_values(self) -> None:
        both = threading.Barrier(2, timeout=4)

        def first(data):
            both.wait()
            return {"answer": data["i"]}

        self.runtime.register("begin", "开始", "", first)
        self.runtime.register("end", "结束", "", lambda data: data["_previous"])

        def execute(i):
            return self.runtime.run("demo", "并发测试", [("begin", {"i": i}), ("end", {})])

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(execute, [1, 2]))
        self.assertEqual([r["result"]["answer"] for r in results], [1, 2])
        self.assertNotEqual(results[0]["id"], results[1]["id"])
        self.assertEqual([r["status"] for r in self.runtime.runs()], ["done", "done"])

    def test_cancel_and_disable_take_effect_between_steps(self) -> None:
        started = threading.Event()
        resume = threading.Event()

        def blocked(_):
            started.set()
            if not resume.wait(4):
                raise TimeoutError
            return {"_summary": "第一步已完成"}

        second = Mock(return_value={})
        self.runtime.register("first", "第一步", "", blocked)
        self.runtime.register("second", "第二步", "", second)
        for status in ("cancelled", "failed"):
            started.clear()
            resume.clear()
            key = self.runtime.run("test", "可中止", [("first", {}), ("second", {})],
                                   background=True)["id"]
            try:
                self.assertTrue(started.wait(4))
                self.assertEqual(self.runtime.runs(1)[0]["status"], "running")
                if status == "cancelled":
                    self.runtime.cancel(key)
                else:
                    self.runtime.enable("second", False)
            finally:
                resume.set()
            record = self.wait_for_end(key)
            self.assertEqual(record["status"], status)
            self.assertEqual([s["status"] for s in record["steps"]], ["done", status])
            second.assert_not_called()
            with self.assertRaises(ValueError):
                self.runtime.cancel(key)

    def test_restart_marks_unfinished_steps_without_replaying(self) -> None:
        self.runtime.register("tool", "读资料", "", lambda _: {})
        self.runtime.run("demo", "历史记录", [("tool", {})])
        steps = [{"id": "tool", "title": "读资料", "status": state, "summary": ""}
                 for state in ("done", "running", "pending")]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO terra_runs VALUES (?,?,?,'running',?,'',?,'')",
                       ("old", "demo", "旧任务", "2026-01-01", json.dumps(steps)))
        aborted, completed = Runtime(self.path).runs()
        self.assertEqual(completed["status"], "done")
        self.assertEqual(aborted["status"], "failed")
        self.assertTrue(aborted["ended"])
        self.assertIn("中断", aborted["error"])
        self.assertEqual([s["status"] for s in aborted["steps"]], ["done", "failed", "skipped"])
