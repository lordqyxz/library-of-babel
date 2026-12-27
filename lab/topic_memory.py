"""专题判断及其证据快照；修订只追加，不修改历史。"""

import json
import re
from contextlib import closing
from datetime import datetime
from uuid import uuid4

from .knowledge import _get
from .ranking import rank, split_page
from .topics import _default_profile, _material_words, _now, _topic_hits


def _text(value, name, limit, *, required=True):
    if (not isinstance(value, str) or len(value) > limit or (required and not value.strip())
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", value)):
        raise ValueError(f"{name}格式无效或超过 {limit} 字。")
    return value.strip()


class TopicMemory:
    def __init__(self, topics):
        self.topics = topics
        with closing(topics._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS topic_memories (
                    id TEXT PRIMARY KEY, topic TEXT NOT NULL, revision INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS topic_memory_entries (
                    memory TEXT NOT NULL, revision INTEGER NOT NULL, statement TEXT NOT NULL,
                    reason TEXT NOT NULL, impact TEXT NOT NULL, created TEXT NOT NULL,
                    evidence TEXT NOT NULL, PRIMARY KEY(memory, revision));
            """)

    @staticmethod
    def _snapshot(item, spec, query):
        page = spec.get("page")
        excerpt = spec.get("excerpt")
        if page is not None and (type(page) is not int or page < 1):
            raise ValueError("证据页码无效。")
        pages = [p for p in item["pages"] if page is None or p["page"] == page]
        if not pages:
            raise ValueError("证据页不存在。")
        if excerpt is not None:
            if not isinstance(excerpt, str) or not excerpt.strip() or len(excerpt) > 1000:
                raise ValueError("证据摘录应为不超过 1000 字的原文。")
            matches = [p for p in pages if excerpt in p["text"]]
            if not matches:
                raise ValueError("证据摘录不属于所选版本或页码。")
            selected, text = matches[0], excerpt
        else:
            parts = [(p, s) for p in pages for s in split_page(p["text"])]
            scores = rank(query, [s for _, s in parts], limit=1)["bm25"]
            selected, text = parts[scores[0]["index"] if scores else 0]
        return {"id": item["id"], "revision": item["revision"], "title": item["title"],
                "url": item["url"], "published": item["published"], "excerpt": text,
                "page": selected["page"]}

    def append(self, db, key, data, store, material_ids, topic):
        statement = _text(data.get("statement"), "判断", 4000)
        memory_id, previous = data.get("memoryId"), data.get("memoryRevision")
        reason = _text(data.get("reason", ""), "理由", 2000, required=memory_id is not None)
        impact = data.get("impact")
        if memory_id is None:
            if previous is not None or impact != "initial":
                raise ValueError("新判断须使用 initial 且不能指定旧版本。")
            memory_id, revision = uuid4().hex, 1
        else:
            if (not isinstance(memory_id, str) or not re.fullmatch(r"[0-9a-f]{32}", memory_id)
                    or type(previous) is not int or previous < 1):
                raise ValueError("请提供有效的判断及版本。")
            row = db.execute("SELECT topic,revision FROM topic_memories WHERE id=?", (memory_id,)).fetchone()
            if not row or row["topic"] != key or row["revision"] != previous:
                raise ValueError("判断不存在或版本已更新，请刷新后重试。")
            if impact not in ("support", "limit", "refute", "insufficient"):
                raise ValueError("请选择本次复核结果。")
            revision = previous + 1
        evidence = data.get("evidence")
        if (not isinstance(evidence, list) or not 1 <= len(evidence) <= 20
                or any(not isinstance(e, dict) or not isinstance(e.get("id"), str)
                       or type(e.get("revision")) is not int or e["revision"] < 1 for e in evidence)):
            raise ValueError("请选择 1 至 20 份带版本的证据。")
        ids = [e["id"] for e in evidence]
        if len(set(ids)) != len(ids) or not set(ids) <= material_ids:
            raise ValueError("证据重复或不属于当前专题。")
        # Hold the knowledge write reservation until the judgment is appended, so revisions
        # cannot change between validation and snapshot creation.
        with store._db(write=True) as kb:
            items = [_get(kb, item_id) for item_id in ids]
            if any(item["archived"] or item["revision"] != spec["revision"]
                   or (item["published"] and item["published"][:10] > topic["asOf"]) for item, spec in zip(items, evidence)):
                raise ValueError("证据已更新或归档，请刷新后重试。")
            linked = {row[0] for row in db.execute("SELECT item FROM topic_materials WHERE topic=?", (key,))}
            default = _default_profile(key, topic)
            for item in items:
                text = " ".join([item["title"], *item["tags"], item["space"], *(p["text"] for p in item["pages"])])
                if item["id"] not in linked and not _topic_hits(key, topic, text, default):
                    raise ValueError("证据已不属于当前专题，请刷新后重试。")
            snapshots = [self._snapshot(item, spec, statement) for item, spec in zip(items, evidence)]
            if revision == 1:
                fingerprint = {(e["id"], e["revision"]) for e in snapshots}
                for existing in db.execute("SELECT e.memory,e.evidence FROM topic_memory_entries e "
                                           "JOIN topic_memories m ON m.id=e.memory "
                                           "WHERE m.topic=? AND e.revision=1 AND e.statement=?", (key, statement)):
                    if {(e["id"], e["revision"]) for e in json.loads(existing["evidence"])} == fingerprint:
                        return existing["memory"]
                db.execute("INSERT INTO topic_memories VALUES (?,?,?)", (memory_id, key, revision))
            else:
                db.execute("UPDATE topic_memories SET revision=? WHERE id=? AND revision=?", (revision, memory_id, previous))
            db.execute("INSERT INTO topic_memory_entries VALUES (?,?,?,?,?,?,?)", (memory_id, revision,
                       statement, reason, impact, _now(), json.dumps(snapshots, ensure_ascii=False)))
        return memory_id

    def list(self, key, materials, asof, *, compute_pending=True, states=None):
        with closing(self.topics._connect()) as db:
            records = db.execute("SELECT id,revision FROM topic_memories WHERE topic=? ORDER BY rowid DESC", (key,)).fetchall()
            result = [self._get(db, key, row["id"], row["revision"], materials, asof, compute_pending=compute_pending, states=states) for row in records]
        return result

    def _get(self, db, key, memory_id, revision, materials, asof, *, compute_pending=True, states=None):
        rows = db.execute("SELECT * FROM topic_memory_entries WHERE memory=? ORDER BY revision DESC", (memory_id,)).fetchall()
        history, reviewed, features, dates = [], set(), set(), []
        if states is None:
            states = {item["id"]: item for item in self.topics.store.list_items() + self.topics.store.list_items(archived=True)}
        for row in rows:
            entry = {k: row[k] for k in ("revision", "statement", "reason", "impact", "created")}
            entry["evidence"] = json.loads(row["evidence"])
            for e in entry["evidence"]:
                reviewed.add((e["id"], e["revision"]))
                if compute_pending and e["published"]:
                    dates.append(datetime.fromisoformat(e["published"]))
                state = states.get(e["id"])
                e["stale"] = not state or state["revision"] != e["revision"]
                e["archived"] = bool(state and state["archived"])
                if compute_pending:
                    features.update(_material_words({"title": e["title"], "pages": [{"text": e["excerpt"]}]}))
            history.append(entry)
        pending = []
        if not compute_pending:
            return {"id": memory_id, "topic": key, "revision": revision, "history": history, "pending": pending}
        for material in materials:
            item = material["item"]
            if (item["id"], item["revision"]) in reviewed or (item["published"] and item["published"][:10] > asof):
                continue
            prior = [rev for item_id, rev in reviewed if item_id == item["id"]]
            revised = bool(prior)
            if not revised and dates and item["published"] and datetime.fromisoformat(item["published"]) <= max(dates):
                continue
            full = self.topics.store.get(item["id"])
            if full["archived"] or full["revision"] != item["revision"]:
                continue
            common = features & _material_words(full)
            if not common and not revised:
                continue
            snapshot = self._snapshot(full, {}, history[0]["statement"])
            snapshot["match"] = (f"已审阅材料由 v{max(prior)} 更新至 v{item['revision']}，需复核"
                                 if revised else "共同研究线索：" + "、".join(sorted(common)[:3]) + "，仅供复核")
            if not revised and (not dates or not item["published"]):
                snapshot["match"] += "；发布时间不完整，先后待核对"
            pending.append(snapshot)
        return {"id": memory_id, "topic": key, "revision": revision, "history": history, "pending": pending}
