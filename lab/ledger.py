"""新闻与预测的本机账本。披露记录按日期保存，回看时只读取当时已知的结果。"""

import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

BEIJING = timezone(timedelta(hours=8))


def _text(value, label: str, limit: int, required: bool = True) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"请填写{label}。")
    value = value.strip()
    if len(value) > limit or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", value):
        raise ValueError(f"{label}含无效字符或超过 {limit} 字。")
    return value


def _url(value) -> str:
    link = _text(value, "来源链接", 4096, required=False)
    if not link:
        return ""
    try:
        url = urlsplit(link)
        if (url.scheme in ("http", "https") and url.hostname and url.username is None
                and url.port != 0 and not re.search(r'[\s\\<>"]', link)):
            return link
    except ValueError:
        pass
    raise ValueError("来源链接须为有效的 HTTP 或 HTTPS 网址，也可留空。")


def _day(value, label: str) -> str:
    value = _text(value, label, 10)
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError(f"{label}请使用有效的 YYYY-MM-DD 日期。")


def _published(value) -> str:
    stamp = _text(value, "发布时间", 48)
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
                        r"(?:Z|[+-]\d{2}:?[0-5]\d)?)?", stamp):
            dt = datetime.fromisoformat(stamp)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=BEIJING)
            return dt.astimezone(BEIJING).isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        pass
    raise ValueError("发布时间请使用有效的 ISO 日期或日期时间。")


def _number(value, label: str) -> float:
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 100 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value):
            raise ValueError(f"{label}请填写有效数字。")
    if type(value) in (str, int, float):
        try:
            number = float(value)
            # 下限和实际值可异号，预留做差的范围，并拒绝下溢为零的输入。
            if number == 0 and isinstance(value, str) and re.search("[1-9]", value.lower().split("e")[0]):
                raise ValueError
            if math.isfinite(number * 2):
                return number
        except (ValueError, OverflowError):
            pass
    raise ValueError(f"{label}请填写有效数字。")


def _article(item: dict) -> tuple:
    if not isinstance(item, dict):
        raise ValueError("新闻格式无效。")
    lang = _text(item.get("lang", "zh"), "语言", 2).lower()
    if lang not in ("zh", "en"):
        raise ValueError("新闻语言应为 zh 或 en。")
    return (
        uuid4().hex, _text(item.get("title"), "新闻标题", 1000),
        _text(item.get("summary"), "摘要", 50000, False),
        _text(item.get("source"), "新闻来源", 300), lang, _url(item.get("url")),
        _text(item.get("feed"), "订阅源", 300, False) or "手动录入",
        _published(item.get("published")), _text(item.get("topic"), "分类", 100, False),
        _text(item.get("thread"), "事件标识", 200, False),
    )


class Ledger:
    """每次操作使用独立连接，写入成功后提交，失败则回滚。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS articles (
                    id TEXT PRIMARY KEY, title TEXT, summary TEXT, source TEXT,
                    lang TEXT, url TEXT, feed TEXT, published TEXT, topic TEXT, thread TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS article_url ON articles(url) WHERE url <> '';
                CREATE UNIQUE INDEX IF NOT EXISTS article_day
                    ON articles(title, source, substr(published, 1, 10));
                CREATE TABLE IF NOT EXISTS forecasts (
                    id TEXT PRIMARY KEY, title TEXT, unit TEXT, low REAL, high REAL,
                    issued TEXT, due TEXT, source TEXT, url TEXT
                );
                CREATE TABLE IF NOT EXISTS settlements (
                    forecast_id TEXT REFERENCES forecasts(id) ON DELETE CASCADE,
                    actual REAL, actual_date TEXT, actual_source TEXT, actual_url TEXT,
                    PRIMARY KEY (forecast_id, actual_date)
                );
            """)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, articles: list[dict]) -> int:
        """整个批次校验通过后入库。重复新闻不覆盖既有记录或更改 ID。"""
        if not isinstance(articles, list):
            raise ValueError("请传入新闻列表。")
        rows = [_article(item) for item in articles]
        with self._db() as db:
            return db.executemany("""
                INSERT INTO articles VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT DO NOTHING
            """, rows).rowcount

    def articles(self) -> list[dict]:
        with self._db() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM articles ORDER BY published DESC, rowid DESC"
            )]

    def remove_article(self, key: str) -> None:
        with self._db() as db:
            if not db.execute("DELETE FROM articles WHERE id = ?", (_text(key, "新闻编号", 64),)).rowcount:
                raise ValueError("新闻不存在或已移除。")

    def add_forecast(self, data: dict) -> str:
        if not isinstance(data, dict):
            raise ValueError("预测格式无效。")
        low, high = _number(data.get("low"), "下限"), _number(data.get("high"), "上限")
        issued = _day(data.get("issued"), "预测日")
        due = _day(data.get("due"), "核验日")
        if low > high:
            raise ValueError("预测下限不能高于上限。")
        if due < issued:
            raise ValueError("核验日不能早于预测日。")
        key = uuid4().hex
        row = (key, _text(data.get("title"), "预测标题", 1000), _text(data.get("unit"), "单位", 80),
               low, high, issued, due, _text(data.get("source"), "预测来源", 300), _url(data.get("url")))
        with self._db() as db:
            db.execute("INSERT INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
        return key

    def settle(self, key: str, data: dict) -> None:
        """同一天更正原披露，后续日期的新披露不改变之前的回看结果。"""
        if not isinstance(data, dict):
            raise ValueError("核验记录格式无效。")
        key = _text(key, "预测编号", 64)
        day = _day(data.get("actual_date"), "披露日")
        row = (_number(data.get("actual"), "实际值"), day,
               _text(data.get("actual_source"), "实际值来源", 300),
               _url(data.get("actual_url")), key, day)
        with self._db() as db:
            changed = db.execute("""
                INSERT OR REPLACE INTO settlements
                SELECT id, ?, ?, ?, ? FROM forecasts WHERE id = ? AND issued <= ?
            """, row).rowcount
            if not changed:
                raise ValueError("预测不存在，或披露日早于预测日。")

    def forecasts(self, as_of: str) -> list[dict]:
        """由 SQL 排除未来的预测和披露，防止金额、来源或链接提前出现。"""
        day = _day(as_of, "回看日期")
        with self._db() as db:
            rows = db.execute("""
                SELECT f.*, s.actual, coalesce(s.actual_date, '') AS actual_date,
                       coalesce(s.actual_source, '') AS actual_source,
                       coalesce(s.actual_url, '') AS actual_url
                FROM forecasts f LEFT JOIN settlements s
                  ON s.forecast_id = f.id AND s.actual_date = (
                      SELECT max(actual_date) FROM settlements
                      WHERE forecast_id = f.id AND actual_date <= ?
                  )
                WHERE f.issued <= ? ORDER BY f.issued DESC, f.rowid DESC
            """, (day, day))
            return [_result(dict(row), day) for row in rows]

    def remove_forecast(self, key: str) -> None:
        with self._db() as db:
            key = _text(key, "预测编号", 64)
            if not db.execute("DELETE FROM forecasts WHERE id = ?", (key,)).rowcount:
                raise ValueError("预测不存在或已移除。")


def _result(row: dict, day: str) -> dict:
    actual = row["actual"]
    if actual is None:
        status = "待核验" if row["due"] <= day else "跟踪中"
        return dict(row, status=status, delta=None)
    boundary = min(max(actual, row["low"]), row["high"])
    # 按展示的十进制金额做差，避免 10.1 - 10 产生尾数误差。
    delta = float(Decimal(str(actual)) - Decimal(str(boundary)))
    status = "低于下限" if delta < 0 else "高于上限" if delta > 0 else "落在区间"
    return dict(row, status=status, delta=delta)
