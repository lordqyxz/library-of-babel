"""拾页 V1 内部工作流。只有进程内注册的处理函数可执行，SQLite 只存运行元数据。"""

import json
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock, Thread
from uuid import uuid4

from . import kernel

_MAX_STEPS = 16
_SENSITIVE = re.compile(
    r"sk-[\w-]{6,}|bearer\s|api[_ -]?key\s*[:=]|(?:token|password|密钥|密码)\s*[:=]|"
    r"https?://|[a-z0-9_+/-]{48,}|[\x00-\x1f\x7f\ud800-\udfff]", re.I
)


def _kernels(key):
    return ("native", "pi", "dsh", "deep") if key == "domain_study" else ("native", "pi", "dsh")


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _public(text: object, fallback: str, limit: int = 160) -> str:
    """日志字段由内置工具提供。丢弃过长、多行、含链接或疑似凭据的文案。"""
    if not isinstance(text, str) or len(text) > limit or _SENSITIVE.search(text):
        return fallback
    return text.strip() or fallback


@dataclass
class _Tool:
    id: str
    title: str
    description: str
    handler: Callable[[dict], dict]
    access: str
    optional: bool
    enabled: bool
    switchable: bool
    kernel: str


def _finish(db, key: str, steps: list[dict], status: str, error: str = "") -> None:
    for step in steps:
        if step["status"] == "running":
            step.update(status="failed", summary=error)
        elif step["status"] == "pending":
            step.update(status="cancelled" if status == "cancelled" else "skipped")
    db.execute(
        "UPDATE terra_runs SET status=?,ended=?,steps=?,error=? WHERE id=? AND status='running'",
        (status, _now(), json.dumps(steps, ensure_ascii=False), error, key),
    )


class Runtime:
    """每个工作台进程创建一个实例，插件参数、返回值和处理函数不入库。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._tools: dict[str, _Tool] = {}
        self._availability = None
        self._active: dict[str, bool] = {}  # True 表示已请求取消。
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS terra_plugins (
                    id TEXT PRIMARY KEY, enabled INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS terra_kernels (
                    id TEXT PRIMARY KEY, kernel TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS terra_runs (
                    id TEXT PRIMARY KEY, app TEXT, label TEXT, status TEXT,
                    started TEXT, ended TEXT, steps TEXT, error TEXT
                );
            """)
            for row in db.execute("SELECT id,steps FROM terra_runs WHERE status='running'").fetchall():
                _finish(db, row["id"], json.loads(row["steps"]), "failed",
                        "上次服务中断，未确认完成状态，请核对后再运行。")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def register(self, key: str, title: str, description: str, handler: Callable[[dict], dict],
                 *, optional: bool = True, access: str = "本机", switchable: bool = False) -> None:
        """注册可信内置函数，按稳定 ID 恢复上次的开关状态。"""
        if (not isinstance(key, str) or not re.fullmatch(r"[\w.:-]{1,80}", key)
                or not _public(key, "") or not callable(handler) or type(optional) is not bool
                or type(switchable) is not bool):
            raise ValueError("请检查插件标识和执行函数。")
        with self._lock, self._db() as db:
            if key in self._tools:
                raise ValueError("该插件已注册。")
            row = db.execute("SELECT enabled FROM terra_plugins WHERE id=?", (key,)).fetchone()
            enabled = not optional or row is None or bool(row["enabled"])
            selected = db.execute("SELECT kernel FROM terra_kernels WHERE id=?", (key,)).fetchone()
            selected_kernel = selected["kernel"] if selected and selected["kernel"] in _kernels(key) else "native"
            self._tools[key] = _Tool(key, _public(title, "内部工具", 80), description,
                                     handler, access, optional, enabled, switchable, selected_kernel)

    def tools(self) -> list[dict]:
        """只返回可展示的插件信息。"""
        with self._lock:
            available = None
            if any(t.switchable for t in self._tools.values()):
                now = time.monotonic()
                if self._availability is None or now - self._availability[0] >= 2:
                    self._availability = (now, kernel.pi_available(), kernel.dsh_available())
                available = self._availability
            return [
                {"id": t.id, "title": t.title, "description": t.description,
                 "access": t.access, "optional": t.optional, "enabled": t.enabled,
                 **({"deepAvailable": kernel.deep_available()} if t.id == "domain_study" else {}),
                 **({"kernel": t.kernel, "piAvailable": available[1], "dshAvailable": available[2]} if t.switchable else {})}
                for t in self._tools.values()
            ]

    def set_kernel(self, key: str, selected: str) -> None:
        with self._lock:
            tool = self._tools.get(key) if isinstance(key, str) else None
            if not tool or not tool.switchable or selected not in _kernels(key):
                raise ValueError("插件或内核选择无效。")
            if selected == "deep" and not kernel.deep_available():
                raise ValueError("Deep Agents 未安装，请检查独立运行环境。")
            if selected == "pi" and not kernel.pi_available():
                raise ValueError("Pi 内核不可用，请检查依赖。")
            if selected == "dsh" and not kernel.dsh_available():
                raise ValueError("DSH 内核不可用，请检查依赖。")
            with self._db() as db:
                db.execute("INSERT OR REPLACE INTO terra_kernels VALUES (?,?)", (key, selected))
            tool.kernel = selected

    def enable(self, key: str, enabled: bool) -> None:
        """持久修改可选工具的开关，不强制中断当前已经开始的调用。"""
        with self._lock:
            if not isinstance(key, str) or key not in self._tools or type(enabled) is not bool:
                raise ValueError("插件或开关状态无效。")
            tool = self._tools[key]
            if not tool.optional:
                raise ValueError("内置必需插件不能停用。")
            with self._db() as db:
                db.execute("INSERT OR REPLACE INTO terra_plugins VALUES (?,?)", (key, enabled))
            tool.enabled = enabled

    def runs(self, limit: int = 40) -> list[dict]:
        """按创建顺序由近及远列出运行记录。"""
        if type(limit) is not int or not 1 <= limit <= 2**63 - 1:
            raise ValueError("请选择有效的记录条数。")
        with self._db() as db:
            rows = db.execute("SELECT * FROM terra_runs ORDER BY rowid DESC LIMIT ?", (limit,))
            return [dict(row, steps=json.loads(row["steps"])) for row in rows]

    def cancel(self, run_id: str) -> None:
        """在下一步开始前停止。运行中的调用不会被强行中断或撤销。"""
        with self._lock:
            if not isinstance(run_id, str) or run_id not in self._active:
                raise ValueError("任务不存在或已结束。")
            self._active[run_id] = True

    def _plan(self, steps: list[tuple[str, dict]]) -> list[tuple[_Tool, dict]]:
        if not isinstance(steps, list) or not 1 <= len(steps) <= _MAX_STEPS:
            raise ValueError(f"工作流需要 1 至 {_MAX_STEPS} 个步骤。")
        plan = []
        for step in steps:
            if (not isinstance(step, (tuple, list)) or len(step) != 2
                    or not isinstance(step[0], str) or not isinstance(step[1], dict)):
                raise ValueError("请检查工作流步骤和参数格式。")
            tool = self._tools.get(step[0])
            if not tool:
                raise ValueError("工作流包含未注册的插件。")
            if not tool.enabled:
                raise ValueError(f"插件「{tool.title}」已停用，请先启用。")
            plan.append((tool, dict(step[1])))
        return plan

    def run(self, app: str, label: str, steps: list[tuple[str, dict]],
            *, background: bool = False) -> dict:
        """预检完整计划后执行。app 和 label 必须是应用定义的公开名称。"""
        key = uuid4().hex
        with self._lock:
            plan = self._plan(steps)
            log = [{"id": t.id, "title": t.title, "status": "pending", "summary": ""}
                   for t, _ in plan]
            with self._db() as db:
                db.execute("INSERT INTO terra_runs VALUES (?,?,?,'running',?,'',?,'')",
                           (key, _public(app, "应用", 80), _public(label, "工作流", 100),
                            _now(), json.dumps(log, ensure_ascii=False)))
            self._active[key] = False
        if not background:
            return {"id": key, "result": self._execute(key, plan, log, False)}
        try:
            Thread(target=self._execute, args=(key, plan, log, True), daemon=True).start()
        except RuntimeError:
            with self._lock, self._db() as db:
                self._active.pop(key, None)
                _finish(db, key, log, "failed", "后台任务启动失败。")
            raise ValueError("后台任务启动失败。") from None
        return {"id": key}

    def _execute(self, key: str, plan, log: list[dict], background: bool) -> dict | None:
        previous = None
        status, error, message = "done", "", ""
        try:
            for (tool, params), step in zip(plan, log):
                with self._lock:
                    if self._active[key]:
                        status = "cancelled"
                        break
                    step["status"] = "running"
                    selected_kernel = tool.kernel if tool.switchable else "native"
                    if tool.switchable:
                        step.update(kernel=selected_kernel, kernelCalls=0)
                    if not tool.enabled:
                        raise ValueError(f"插件「{tool.title}」已停用。")
                    with self._db() as db:
                        changed = db.execute(
                            "UPDATE terra_runs SET steps=? WHERE id=? AND status='running'",
                            (json.dumps(log, ensure_ascii=False), key),
                        ).rowcount
                    if not changed:
                        raise ValueError("工作流已中断。")
                # 业务调用期间不持锁，另一个任务可以并发执行或提出取消请求。
                with kernel.execution(selected_kernel) as kernel_state:
                    try:
                        output = tool.handler({**params, "_previous": previous})
                    finally:
                        if tool.switchable:
                            step["kernelCalls"] = kernel_state["calls"]
                if not isinstance(output, dict):
                    raise ValueError("插件没有返回有效结果。")
                previous = dict(output)
                summary = _public(previous.pop("_summary", ""), "已完成")
                step.update(status="done", summary=summary)
        except Exception as exc:
            status, error = "failed", "插件执行失败，已停止工作流。"
            # 同步调用可接收工具主动抛出的短提示。异常原文不会写入数据库。
            message = _public(str(exc), error) if isinstance(exc, ValueError) else error
        finally:
            with self._lock:
                cancelled = self._active.pop(key)
                if status == "done" and cancelled:
                    status = "cancelled"
                with self._db() as db:
                    _finish(db, key, log, status, error)
        if not background and status != "done":
            raise ValueError(message or "工作流已取消。")
        return previous

