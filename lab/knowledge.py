"""拾页本地知识库。只保存文本页与元数据，修订间复用未变的正文。"""

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit
from uuid import uuid4

BEIJING = timezone(timedelta(hours=8))
_INIT_LOCK = Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_items (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL, url TEXT NOT NULL,
    origin TEXT NOT NULL, published TEXT NOT NULL, created TEXT NOT NULL,
    checksum TEXT UNIQUE, current INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS kb_origin ON kb_items(origin) WHERE origin <> '';
CREATE TABLE IF NOT EXISTS kb_content (
    content_id INTEGER PRIMARY KEY, pages TEXT NOT NULL, excerpt TEXT NOT NULL,
    pageCount INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_versions (
    id TEXT NOT NULL REFERENCES kb_items(id), revision INTEGER NOT NULL,
    title TEXT NOT NULL, tags TEXT NOT NULL, space TEXT NOT NULL, updated TEXT NOT NULL,
    archived INTEGER NOT NULL, content_id INTEGER NOT NULL REFERENCES kb_content(content_id),
    PRIMARY KEY (id, revision)
);
CREATE TABLE IF NOT EXISTS kb_publication_dates (
    id TEXT NOT NULL, revision INTEGER NOT NULL, published TEXT NOT NULL,
    PRIMARY KEY (id, revision),
    FOREIGN KEY (id, revision) REFERENCES kb_versions(id, revision)
);
CREATE TABLE IF NOT EXISTS kb_links (
    a TEXT NOT NULL REFERENCES kb_items(id), b TEXT NOT NULL REFERENCES kb_items(id),
    PRIMARY KEY (a, b), CHECK (a < b)
);
CREATE TABLE IF NOT EXISTS kb_studies (
    thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, version INTEGER NOT NULL,
    body TEXT NOT NULL, PRIMARY KEY(thread_id, turn_id, version)
);
"""
_COLUMNS = """i.id, i.kind, v.title, v.tags, v.space, i.source, i.url, i.origin,
              COALESCE((SELECT pd.published FROM kb_publication_dates pd
                        WHERE pd.id=i.id AND pd.revision<=v.revision
                        ORDER BY pd.revision DESC LIMIT 1), i.published) AS published,
              i.created, v.updated, v.revision, v.archived, c.excerpt, c.pageCount"""
_FROM = """FROM kb_items i JOIN kb_versions v ON v.id = i.id
           JOIN kb_content c ON c.content_id = v.content_id"""
_DETAIL = f"SELECT {_COLUMNS}, c.pages {_FROM}"
_CURRENT = f"{_DETAIL} WHERE v.revision = i.current"


def _text(value: str, name: str, limit: int, *, optional: bool = False) -> str:
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value):
        raise ValueError(f"{name}应为单行文字。")
    value = value.strip()
    if (not value and not optional) or len(value) > limit:
        raise ValueError(f"{name}不能为空或超过 {limit} 个字符。" if not optional
                         else f"{name}不能超过 {limit} 个字符。")
    return value


def _metadata(title: str, tags: list[str], space: str) -> tuple[str, str, str]:
    if not isinstance(tags, list) or len(tags) > 20:
        raise ValueError("标签应为列表，最多 20 个。")
    unique = {}
    for tag in tags:
        clean = _text(tag, "标签", 32)
        unique.setdefault(clean.casefold(), clean)
    return (
        _text(title, "标题", 400),
        json.dumps(list(unique.values()), ensure_ascii=False),
        _text(space, "空间名称", 64),
    )


def _url(value: str) -> str:
    link = _text(value, "来源链接", 4096, optional=True)
    if not link:
        return ""
    try:
        url = urlsplit(link)
        if (url.scheme in {"http", "https"} and url.hostname and url.port != 0
                and url.username is None and not url.netloc.endswith(":")
                and not re.search(r'[\s\\<>"]', link)):
            return link
    except ValueError:
        pass
    raise ValueError("来源链接应为不含登录信息的 HTTP 或 HTTPS 地址，也可留空。")


def _published(value: str) -> str:
    value = _text(value, "发布时间", 48, optional=True)
    if not value:
        return ""
    try:
        if re.fullmatch(
            r"\d{4}-\d\d-\d\d(?:[T ](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?"
            r"(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?)?", value,
        ):
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=BEIJING)
            return parsed.astimezone(BEIJING).isoformat()
    except (ValueError, OverflowError):
        pass
    raise ValueError("发布时间应为有效的 ISO 日期或时间。")


def _pages(kind: str, pages: list[tuple[int, str]]) -> list[dict]:
    if not isinstance(pages, list) or not 1 <= len(pages) <= 100:
        raise ValueError("资料需要 1 至 100 个非空文本页。")
    if kind != "file" and len(pages) != 1:
        raise ValueError("笔记或新闻只能有一页正文。")
    limit = 150_000 if kind == "file" else 50_000
    result = []
    total = last = 0
    for item in pages:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise ValueError("每个文本页应包含页码和正文。")
        number, text = item
        if type(number) is not int or not last < number <= 1_000_000:
            raise ValueError("页码应为按顺序递增的正整数。")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("正文不能为空。")
        total += len(text)
        if total > limit:
            raise ValueError(f"正文总长度不能超过 {limit} 个字符。")
        if re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f\ud800-\udfff]", text):
            raise ValueError("正文中含有无效字符。")
        result.append({"page": number, "text": text})
        last = number
    return result


def _content(db: sqlite3.Connection, pages: list[dict]) -> int:
    excerpt = " ".join(" ".join(p["text"] for p in pages).split())[:180]
    cursor = db.execute(
        "INSERT INTO kb_content (pages, excerpt, pageCount) VALUES (?, ?, ?)",
        (json.dumps(pages, ensure_ascii=False), excerpt, len(pages)),
    )
    return cursor.lastrowid


def _unpack(row: sqlite3.Row) -> dict:
    result = dict(row)
    result["tags"] = json.loads(result["tags"])
    result["archived"] = bool(result["archived"])
    if "pages" in result:
        result["pages"] = json.loads(result["pages"])
    return result


def _get(db: sqlite3.Connection, key: str) -> dict:
    row = db.execute(_CURRENT + " AND i.id = ?", (_text(key, "资料编号", 64),)).fetchone()
    if not row:
        raise ValueError("资料不存在。")
    return _unpack(row)


_MISSING = object()


def _revise(db: sqlite3.Connection, old: dict, metadata: tuple[str, str, str],
            archived: bool, pages: list[dict] | None = None, published=_MISSING) -> dict:
    """在已持有写锁的事务内追加快照，然后切换当前版本。"""
    key, revision = old["id"], old["revision"] + 1
    if pages is not None and pages != old["pages"]:
        content_id = _content(db, pages)
    else:
        content_id, = db.execute(
            "SELECT content_id FROM kb_versions WHERE id=? AND revision=?",
            (key, old["revision"]),
        ).fetchone()
    db.execute(
        "INSERT INTO kb_versions VALUES (?,?,?,?,?,?,?,?)",
        (key, revision, *metadata, _now(), archived, content_id),
    )
    if published is not _MISSING:
        db.execute("INSERT INTO kb_publication_dates VALUES (?,?,?)", (key, revision, published))
    db.execute("UPDATE kb_items SET current=? WHERE id=?", (revision, key))
    return _get(db, key)


def _now() -> str:
    return datetime.now(BEIJING).isoformat(timespec="microseconds")


class KnowledgeStore:
    """每次操作使用独立连接和事务。写操作先取写锁，再检查版本。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 首次切换 WAL 需要独占锁，同时启动的服务线程不能并行切换。
        with _INIT_LOCK, closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db

    def list_items(self, *, archived: bool = False) -> list[dict]:
        """按更新时间倒序返回当前或归档资料的摘要，不加载正文。"""
        if type(archived) is not bool:
            raise ValueError("归档状态应为布尔值。")
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} {_FROM} WHERE v.revision=i.current AND v.archived=? "
                "ORDER BY v.updated DESC, v.rowid DESC", (archived,),
            )
            return [_unpack(row) for row in rows]

    def stream_snapshot(self) -> dict:
        """Read the catalog, active pages and active links in one snapshot."""
        with self._db() as db:
            active_details = [_unpack(row) for row in db.execute(
                _CURRENT + " AND v.archived=0 ORDER BY v.updated DESC, v.rowid DESC")]
            archived = [_unpack(row) for row in db.execute(
                f"SELECT {_COLUMNS} {_FROM} WHERE v.revision=i.current AND v.archived=1 "
                "ORDER BY v.updated DESC, v.rowid DESC")]
            edges = [(row[0], row[1]) for row in db.execute("""
                WITH active AS (
                    SELECT i.id FROM kb_items i JOIN kb_versions v
                    ON i.id=v.id AND i.current=v.revision WHERE v.archived=0
                )
                SELECT a,b FROM kb_links WHERE a IN active AND b IN active ORDER BY a,b
            """)]
        active = [{key: value for key, value in item.items() if key != 'pages'}
                  for item in active_details]
        return {'active': active, 'archived': archived,
                'details': {item['id']: item for item in active_details}, 'edges': edges}

    def get(self, key: str) -> dict:
        """返回一份资料的当前详情，含已归档资料。"""
        with self._db() as db:
            return _get(db, key)

    def search(self, query: str, *, archived: bool = False) -> list[str]:
        """Search current full content and metadata as case-insensitive literal text."""
        if (not isinstance(query, str) or not query.strip() or len(query) > 200
                or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", query)):
            raise ValueError("查询应为 1 至 200 个有效字符。")
        if type(archived) is not bool:
            raise ValueError("归档状态应为布尔值。")
        needle = query.casefold()
        with self._db() as db:
            rows = db.execute(_CURRENT + " AND v.archived=? ORDER BY v.updated DESC, v.rowid DESC", (archived,))
            result = []
            for row in rows:
                item = _unpack(row)
                fields = [item["title"], item["space"], item["source"], item["url"],
                          *item["tags"], *(p["text"] for p in item["pages"])]
                if any(needle in field.casefold() for field in fields):
                    result.append(item["id"])
            return result

    def get_many(self, keys: list[str]) -> list[dict]:
        """同一快照中读取活动资料，保留请求顺序和重复项，缺项则整批失败。"""
        if not isinstance(keys, list) or len(keys) > 100:
            raise ValueError("一次最多读取 100 份资料。")
        if not keys:
            return []
        keys = [_text(key, "资料编号", 64) for key in keys]
        placeholders = ",".join("?" for _ in keys)
        with self._db() as db:
            rows = db.execute(
                _CURRENT + f" AND v.archived=0 AND i.id IN ({placeholders})", keys,
            )
            indexed = {row["id"]: row for row in rows}
            if any(key not in indexed for key in keys):
                raise ValueError("选中的资料不存在或已归档，请刷新后重试。")
            return [_unpack(indexed[key]) for key in keys]

    def create(self, *, kind: str, title: str, pages: list[tuple[int, str]], tags: list[str],
               space: str = "默认空间", source: str = "", url: str = "", origin: str = "",
               published: str = "") -> dict:
        """创建首个版本。非空来源标识和文件的提取文本各自唯一。"""
        with self._db(write=True) as db:
            return self._insert(db, kind=kind, title=title, pages=pages, tags=tags, space=space,
                                source=source, url=url, origin=origin, published=published)

    @staticmethod
    def _insert(db, *, kind, title, pages, tags, space, source, url, origin, published):
        """Insert using a caller-owned transaction, including multi-item intake."""
        if kind not in ("note", "file", "news"):
            raise ValueError("资料类型应为 note、file 或 news。")
        metadata = _metadata(title, tags, space)
        source = _text(source, "来源", 300, optional=True)
        origin = _text(origin, "来源标识", 1024, optional=True)
        url, published = _url(url), _published(published)
        body = _pages(kind, pages)
        checksum = None
        if kind == "file":
            plain = "\n".join(p["text"].strip() for p in body).replace("\r\n", "\n")
            checksum = hashlib.sha256(plain.encode("utf-8")).hexdigest()
        key = uuid4().hex
        now = _now()
        try:
            db.execute(
                "INSERT INTO kb_items VALUES (?,?,?,?,?,?,?,?,1)",
                (key, kind, source, url, origin, published, now, checksum),
            )
        except sqlite3.IntegrityError as exc:
            field = "相同内容的文件" if "checksum" in str(exc) else "同一来源的资料"
            raise ValueError(f"已收录{field}，请检查知识库及归档。") from None
        db.execute(
            "INSERT INTO kb_versions VALUES (?,?,?,?,?,?,?,?)",
            (key, 1, *metadata, now, False, _content(db, body)),
        )
        return _get(db, key)

    def update(self, key: str, *, title: str, tags: list[str], space: str,
               revision: int, text: str | None = None, published=_MISSING) -> dict:
        """乐观锁编辑。仅笔记可改正文，省略 text 时保留原文。"""
        if type(revision) is not int or revision < 1:
            raise ValueError("请提供正整数版本号。")
        metadata = _metadata(title, tags, space)
        with self._db(write=True) as db:
            old = _get(db, key)
            if old["revision"] != revision:
                raise ValueError("版本冲突，资料已被修改，请刷新后重试。")
            if old["archived"]:
                raise ValueError("资料已归档，请先恢复再修改。")
            if text is not None and old["kind"] != "note":
                raise ValueError("仅笔记可以修改正文。")
            if published is not _MISSING:
                if old['kind'] != 'file':
                    raise ValueError('仅文件可以修改发表日期。')
                if not isinstance(published, str) or (published and not re.fullmatch(r'\d{4}-\d\d-\d\d', published)):
                    raise ValueError('发表日期应为 YYYY-MM-DD 或留空。')
                published = _published(published)
            pages = _pages("note", [(old["pages"][0]["page"], text)]) if text is not None else None
            return _revise(db, old, metadata, False, pages, published)

    def archive(self, key: str, archived: bool) -> dict:
        """归档或恢复。重复设置同一状态不产生额外版本。"""
        if type(archived) is not bool:
            raise ValueError("归档状态应为布尔值。")
        with self._db(write=True) as db:
            old = _get(db, key)
            if old["archived"] == archived:
                return old
            metadata = _metadata(old["title"], old["tags"], old["space"])
            return _revise(db, old, metadata, archived)

    def history(self, key: str) -> list[dict]:
        """按版本倒序返回含正文的完整修订记录，包括当前版本。"""
        key = _text(key, "资料编号", 64)
        with self._db() as db:
            rows = db.execute(_DETAIL + " WHERE i.id=? ORDER BY v.revision DESC", (key,))
            versions = [_unpack(row) for row in rows]
            if not versions:
                raise ValueError("资料不存在。")
            return versions

    def link(self, left: str, right: str, remove: bool = False) -> None:
        """新增或移除无向关联。相同操作可安全重试。"""
        a, b = sorted((_text(left, "资料编号", 64), _text(right, "资料编号", 64)))
        if a == b or type(remove) is not bool:
            raise ValueError("请指定两份不同的资料和有效的关联操作。")
        with self._db(write=True) as db:
            states = db.execute(
                "SELECT v.archived FROM kb_items i JOIN kb_versions v "
                "ON i.id=v.id AND i.current=v.revision WHERE i.id IN (?,?)", (a, b),
            ).fetchall()
            if len(states) != 2 or (not remove and any(row[0] for row in states)):
                raise ValueError("关联的资料不存在或已归档。")
            if remove:
                db.execute("DELETE FROM kb_links WHERE a=? AND b=?", (a, b))
            else:
                db.execute("INSERT OR IGNORE INTO kb_links VALUES (?,?)", (a, b))

    def links(self) -> list[tuple[str, str]]:
        """仅列出两端都未归档的关联，恢复资料时原关联自动可见。"""
        with self._db() as db:
            rows = db.execute("""
                WITH active AS (
                    SELECT i.id FROM kb_items i JOIN kb_versions v
                    ON i.id=v.id AND i.current=v.revision WHERE v.archived=0
                )
                SELECT a,b FROM kb_links WHERE a IN active AND b IN active ORDER BY a,b
            """)
            return [(row["a"], row["b"]) for row in rows]

