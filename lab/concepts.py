"""User-controlled concept timelines over versioned local knowledge."""

import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from itertools import groupby
from pathlib import Path
from uuid import uuid4

from .knowledge import _get
from .newsroom import today
from .ranking import split_page

_STOP = set("the and for with from this that using based model models study research results method data their these into over also have been were are was has had its our they them which while where about between under over than then there here some more most such can may will use uses used using show shows shown show analyses analysis first new paper papers approach approaches work works result results method methods system systems model models 是 以及 一个 研究 结果 通过 进行 相关 方法 模型 数据 使用 我们 他们 这个 这些 那些 可以 可能 发现 表明 说明 主要 目前 当前 已经 以及 之后 之前 其中 不同 相同".split())
_ZH_BREAK = re.compile(r"以及|并且|或者|同时|通过|利用|使用|用于|采用|基于|关于|针对|实现|提出|研究|结果|表明|显示|发现|例如|包括|例如|我们|他们|这些|这个|一种|一个|不同|相同|可以|能够|需要|已经|之后|之前|其中|有关|目前|现在|然后|于是|因此|此外|的|了|是|与|和|及|在|将|把|为|从|对|以|可|其")
_STOP.update("team teams 团队 等人 实验 测试 资料 内容 报道 信息".split())
_ZH_EDGE = re.compile(r"^(?:该|本|各|次|再)|(?:也能|都能|只能|也会|还能|还可|之中|之下|之上|之后|之前|中|下|上|后|前|只|也|等|时|都|还|会|能|被|并)$")


def _normalize(value):
    value = re.sub(r"[-‐‑‒–—_/\s]+", " ", value.casefold()).strip()
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[a-z])|(?<=[a-z])\s+(?=[\u3400-\u9fff])", "", value)


def _valid(value, label, limit, *, optional=False):
    if (not isinstance(value, str) or (not optional and not value.strip()) or len(value.strip()) > limit
            or any(not c.isprintable() for c in value)):
        raise ValueError(f"{label}格式无效或超过 {limit} 字。")
    return value.strip()


def _names(name, aliases):
    name = _valid(name, "概念名称", 120)
    if not isinstance(aliases, list) or len(aliases) > 20:
        raise ValueError("别名最多 20 个。")
    aliases = [_valid(a, "别名", 120) for a in aliases]
    normalized = [_normalize(a) for a in [name, *aliases]]
    if any(not re.search(r"[a-z0-9\u3400-\u9fff]", a) for a in normalized) or len(set(normalized)) != len(normalized):
        raise ValueError("概念名称与别名不能重复或只含分隔符。")
    return name, aliases


def _contains(text, term):
    normalized, needle = _normalize(text), _normalize(term)
    pattern = re.escape(needle)
    if needle[0].isascii() and needle[0].isalnum():
        pattern = r"(?<![a-z0-9])" + pattern
    if needle[-1].isascii() and needle[-1].isalnum():
        pattern += r"(?![a-z0-9])"
    return bool(re.search(pattern, normalized))


def _terms(text, names):
    original = text
    text = _normalize(text)
    for name in names:
        text = text.replace(_normalize(name), " ")
    text = _ZH_BREAK.sub(" ", text)
    terms = re.findall(r"[a-z][a-z0-9]{2,}|[\u3400-\u9fff]{2,}", text)
    result = set()
    for term in terms:
        if not term.isascii():
            term = _ZH_EDGE.sub("", term)
        elif not (re.search(r"\b" + re.escape(term) + r"\b", original)
                  or re.search(r"\b" + re.escape(term.upper()) + r"\b", original)):
            continue
        if term not in _STOP and (term.isascii() or 2 <= len(term) <= 6):
            result.add(term)
    return result


def _notes(notes):
    if not isinstance(notes, list) or len(notes) > 500:
        raise ValueError("解读应为列表，最多 500 条。")
    result, keys = [], set()
    for note in notes:
        if not isinstance(note, dict):
            raise ValueError("解读格式无效。")
        key, rev = note.get("id"), note.get("revision")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or type(rev) is not int or rev < 1:
            raise ValueError("解读须指定有效资料及版本。")
        if (key, rev) in keys:
            raise ValueError("同一资料版本不能重复填写解读。")
        keys.add((key, rev))
        day, text = note.get("date", ""), note.get("text", "")
        if not isinstance(day, str):
            raise ValueError("日期格式无效。")
        if day:
            try:
                if date.fromisoformat(day).isoformat() != day or day > today():
                    raise ValueError
            except ValueError:
                raise ValueError("补充日期须为今天或之前的有效日期。") from None
        if not isinstance(text, str) or len(text) > 2000 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", text):
            raise ValueError("解读格式无效或超过 2000 字。")
        result.append({"id": key, "revision": rev, "date": day, "text": text})
    return result


def build_trace(name, aliases, items, notes, *, key=None, revision=0):
    names, nodes, undated, warnings = [name, *aliases], [], [], []
    title_only = set()
    notes_by_key = {(n["id"], n["revision"]): n for n in notes}
    active = {i["id"]: i for i in items if not i["archived"]}
    for note in notes:
        item = active.get(note["id"])
        if not item or item["revision"] != note["revision"]:
            warnings.append(f"资料 {note['id']} 的 v{note['revision']} 解读对应的版本已更新或归档；未应用到当前版本。")
    for item in active.values():
        matched = [term for term in names if any(_contains(p["text"], term) for p in item["pages"]) or _contains(item["title"], term)]
        if not matched:
            continue
        parts = [(p["page"], text) for p in item["pages"] for text in split_page(p["text"])]
        selected = next(((page, text) for page, text in parts if any(_contains(text, term) for term in matched)), None)
        if not selected:
            # A title match is evidence of catalog relevance, but never fabricate an excerpt from the title.
            if not parts:
                continue
            selected = parts[0]
            title_only.add(item["id"])
            warnings.append(f"资料 {item['id']} 仅标题命中；摘录来自正文，请核对关联。")
        note = notes_by_key.get((item["id"], item["revision"]))
        if item["published"]:
            day, basis = item["published"][:10], "published"
            if note and note["date"]:
                warnings.append(f"资料 {item['id']} 已有发布日期；保留该日期，未使用旧手动日期。")
        elif note and note["date"]:
            day, basis = note["date"], "manual"
        else:
            day, basis = "", "unknown"
        node = {"id": item["id"], "revision": item["revision"], "title": item["title"],
                "url": item["url"], "source": item["source"], "date": day, "dateBasis": basis,
                "excerpt": selected[1], "page": selected[0], "matched": matched,
                "added": [], "removed": [], "kind": item["kind"]}
        (nodes if day else undated).append(node)
    nodes.sort(key=lambda n: (n["date"], n["id"]))
    undated.sort(key=lambda n: (n["title"], n["id"]))
    grouped = [list(group) for _, group in groupby(nodes, key=lambda n: n["date"])]
    groups, uncertain = [], False
    for group in grouped:
        reliable = len(group) == 1
        if len(group) > 1:
            stamps = []
            for node in group:
                published = active[node["id"]]["published"]
                try:
                    stamp = datetime.fromisoformat(published) if node["dateBasis"] == "published" else None
                except ValueError:
                    stamp = None
                if stamp is None or stamp.tzinfo is None or not (stamp.hour or stamp.minute or stamp.second or stamp.microsecond):
                    break
                stamps.append(stamp)
            reliable = len(stamps) == len(group) and len(set(stamps)) == len(group)
            if reliable:
                ordered = sorted(zip(stamps, group), key=lambda pair: pair[0])
                group = [node for _, node in ordered]
                for stamp, node in ordered:
                    node["time"] = stamp.time().isoformat()
            else:
                uncertain = True
        groups.append((group, reliable))
    nodes = [node for group, _ in groups for node in group]
    if uncertain:
        warnings.append("部分同日记录先后无法确认，按资料编号稳定排列，不代表先后，也不据此比较增减词。")

    def compare(previous, current):
        if previous["id"] in title_only or current["id"] in title_only:
            return
        old = _terms(previous["excerpt"], names)
        new = _terms(current["excerpt"], names)
        current["added"], current["removed"] = sorted(new - old)[:5], sorted(old - new)[:5]

    for index, (group, reliable) in enumerate(groups):
        if not reliable:
            continue
        if index and groups[index - 1][1]:
            compare(groups[index - 1][0][-1], group[0])
        for previous, current in zip(group, group[1:]):
            compare(previous, current)
    warnings.append("相邻节点的增减词只是原文线索；首条是所选资料中最早记录，并非概念起源。")
    if undated:
        warnings.append("未定日期的资料单列，不推断先后。")
    result = {"name": name, "aliases": aliases, "revision": revision, "nodes": nodes,
              "undated": undated, "notes": notes, "warnings": warnings}
    if key is not None:
        result["id"] = key
    return result


class Concepts:
    def __init__(self, path: Path, store):
        self.path, self.store = path, store
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS concepts (id TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL, revision INTEGER NOT NULL, notes TEXT NOT NULL)")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def list(self):
        with closing(self._connect()) as db:
            return {"concepts": [{"id": r["id"], "name": r["name"], "aliases": json.loads(r["aliases"]), "revision": r["revision"]}
                                 for r in db.execute("SELECT * FROM concepts ORDER BY rowid DESC")]}

    def run(self, data, *, save=False):
        key = data.get("id")
        with closing(self._connect()) as db, db, self.store._db(write=save) as kb:
            if save:
                db.execute("BEGIN IMMEDIATE")
            old = None
            if key is not None:
                if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
                    raise ValueError("追踪编号无效。")
                old = db.execute("SELECT * FROM concepts WHERE id=?", (key,)).fetchone()
                if not old:
                    raise ValueError("追踪不存在。")
                expected = data.get("revision")
                if (save or any(k in data for k in ("name", "aliases", "notes"))) and (type(expected) is not int or expected != old["revision"]):
                    raise ValueError("追踪已更新，请刷新后重试。")
                if expected is not None and (type(expected) is not int or expected != old["revision"]):
                    raise ValueError("追踪已更新，请刷新后重试。")
            elif data.get("revision", 0) != 0 or type(data.get("revision", 0)) is not int:
                raise ValueError("新追踪版本无效。")
            name, aliases = _names(data.get("name", old["name"] if old else None),
                                   data.get("aliases", json.loads(old["aliases"]) if old else []))
            old_notes = json.loads(old["notes"]) if old else []
            notes = _notes(data.get("notes", old_notes))
            items = [_get(kb, r[0]) for r in kb.execute("SELECT id FROM kb_items").fetchall()]
            active = {i["id"]: i for i in items if not i["archived"]}
            old_map = {(n["id"], n["revision"]): n for n in old_notes}
            for note in notes:
                item = active.get(note["id"])
                if not item or item["revision"] != note["revision"]:
                    if old_map.get((note["id"], note["revision"])) != note:
                        raise ValueError("解读对应的资料已更新或归档，请刷新后重试。")
                elif not any(_contains(item["title"], term) or any(_contains(p["text"], term) for p in item["pages"]) for term in [name, *aliases]):
                    raise ValueError("解读资料不匹配当前概念。")
                elif item["published"] and note["date"] and old_map.get((note["id"], note["revision"])) != note:
                    raise ValueError("资料已有发布日期，不能以手动日期覆盖。")
            # Preserve stale saved interpretations even when the current editor cannot display them.
            existing = {(n["id"], n["revision"]) for n in notes}
            for note in old_notes:
                item = active.get(note["id"])
                if (note["id"], note["revision"]) not in existing and (not item or item["revision"] != note["revision"]):
                    notes.append(note)
            revision = old["revision"] if old else 0
            if save:
                revision += 1
                if old:
                    db.execute("UPDATE concepts SET name=?,aliases=?,revision=?,notes=? WHERE id=? AND revision=?",
                               (name, json.dumps(aliases, ensure_ascii=False), revision, json.dumps(notes, ensure_ascii=False), key, old["revision"]))
                else:
                    key = uuid4().hex
                    db.execute("INSERT INTO concepts VALUES (?,?,?,?,?)", (key, name, json.dumps(aliases, ensure_ascii=False), revision, json.dumps(notes, ensure_ascii=False)))
            return build_trace(name, aliases, items, notes, key=key, revision=revision)
