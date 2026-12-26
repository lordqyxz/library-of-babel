"""Offline, isolated replay of four verified public RSS records through the HTTP API."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from contextlib import ExitStack, closing
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.library import Library
from lab.ledger import BEIJING, _article, _text
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.server import Handler
from lab.workspace import Workspace
from tools.evaluate_topics import load_articles, valid_snapshot

AS_OF = "2026-12-27"
SPECS = (
    ("https://www.qbitai.com/2026/12/518786.html", "量子位", "2026-12-22", ("灵巧操作",), ("8台相机", "400hz")),
    ("https://arxiv.org/abs/2612.40788v1", "arXiv · cs.RO", "2026-12-24T19:12", ("dextrust",), ("pose", "noisy")),
    ("https://arxiv.org/abs/2612.41132v1", "arXiv · cs.RO", "2026-12-24T23:33", ("cold:",), ("contact", "alignment")),
    ("https://arxiv.org/abs/2612.41209v1", "arXiv · cs.RO", "2026-12-25", ("awkn-mark",), ("simulation", "real robot")),
)


def validate(snapshot):
    valid_snapshot(snapshot)
    if snapshot["asOf"] != AS_OF:
        raise ValueError(f"该回放固定截止日为 {AS_OF}，快照日期不符。")
    picked = []
    for url, source, published, titles, summary_terms in SPECS:
        matches = [row for row in snapshot["articles"] if isinstance(row, dict) and row.get("url") == url]
        if len(matches) != 1:
            raise ValueError("快照缺少或重复所需报道：" + url)
        row = matches[0]
        title, summary = row.get("title", ""), row.get("summary", "")
        try:
            stamp = datetime.fromisoformat(row.get("published", ""))
            local_time = stamp.astimezone(BEIJING).isoformat() if stamp.tzinfo is not None else ""
            _text(row.get("id"), "新闻编号", 64)
            _article(row)
        except (ValueError, TypeError, OverflowError):
            raise ValueError("报道元数据无效：" + url) from None
        if (row.get("source") != source or not local_time.startswith(published) or not isinstance(title, str)
                or not isinstance(summary, str) or not all(t in title.casefold() for t in titles)
                or not all(t in summary.casefold().replace(" ", "") if t == "8台相机" else t in summary.casefold()
                           for t in summary_terms)):
            raise ValueError("报道标题、来源、时间或摘要未通过核对：" + url)
        picked.append(row)
    if len({row["id"] for row in picked}) != len(picked):
        raise ValueError("所需报道的编号发生重复。")
    return picked


class Api:
    def __init__(self, port):
        self.port = port

    def call(self, path, body=None):
        raw = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=10)) as conn:
            conn.request("GET" if body is None else "POST", "/api/" + path, raw, {"X-Lab": "1"})
            response = conn.getresponse()
            result = json.load(response)
            if response.status != 200:
                raise ValueError(f"回放接口失败（HTTP {response.status}）：{result.get('error', '未知错误')}")
            return result


def replay(workspace, snapshot):
    """Populate an explicitly supplied empty isolated workspace; return observed results."""
    rows = validate(snapshot)
    paths = (workspace.store.path, workspace.news.ledger.path, workspace.topics.path)
    if any(any(part.casefold() == ".newsroom" for part in Path(p).resolve().parts) for p in paths):
        raise ValueError("不能在个人 .newsroom 数据中运行回放。")
    if workspace.store.list_items() or workspace.store.list_items(archived=True) or workspace.news.ledger.articles():
        raise ValueError("回放需要新闻账本和知识库均为空的隔离工作区。")
    with closing(workspace.topics._connect()) as db:
        if db.execute("SELECT 1 FROM topic_memories LIMIT 1").fetchone():
            raise ValueError("回放需要没有专题判断的隔离工作区。")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.workspace, server.news, server.library, server.lock = workspace, workspace.news, workspace.library, Lock()
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    steps = []
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    try:
        with ExitStack() as stack:
            for module in ("lab.topics", "lab.newsroom", "lab.workspace"):
                stack.enter_context(patch(module + ".today", return_value=AS_OF))
            thread.start()
            api = Api(server.server_port)

            def topic(key):
                return api.call("knowledge/topic?id=" + key)

            def ingest(row):
                load_articles(workspace.news.ledger, [row])

            def capture(key, article):
                view = topic(key)
                visible = any(c["id"] == article["id"] for c in view["candidates"])
                result = api.call("knowledge/topic/action", {"id": key, "revision": view["topic"]["revision"],
                                  "article": article["id"], "action": "save"})
                return result["item"], visible

            def append(key, statement, impact, item, *, memory=None, reason=""):
                view = topic(key)
                payload = {"id": key, "revision": view["topic"]["revision"], "statement": statement,
                           "reason": reason, "impact": impact,
                           "evidence": [{"id": item["id"], "revision": item["revision"]}]}
                if memory:
                    payload.update(memoryId=memory["id"], memoryRevision=memory["revision"])
                return api.call("knowledge/topic/memory", payload)["memory"]

            def observe(key, memory, item):
                view = topic(key)
                current = next(m for m in view["memories"] if m["id"] == memory["id"])
                if current["revision"] != memory["revision"] or current["history"][0]["statement"] != memory["history"][0]["statement"]:
                    raise ValueError("未确认时判断发生变化。")
                match = next((e for e in current["pending"] if e["id"] == item["id"]), None)
                return {"recommended": match is not None, "reason": match.get("match", "") if match else "未推荐"}

            ingest(rows[0])
            first, visible = capture("embodied", rows[0])
            embodied = append("embodied", "更细的采样可以丰富灵巧操作记录，能否改善真机表现仍待核验。", "initial", first)
            steps.append({"topic": "embodied", "article": rows[0]["url"], "candidateVisible": visible,
                          "impact": "initial", "memoryRevision": embodied["revision"]})
            ingest(rows[1])
            dex, visible = capture("embodied", rows[1])
            hint = observe("embodied", embodied, dex)
            embodied = append("embodied", "采样频率只能说明时间分辨率，还要检查手和物体的姿态估计误差。", "limit", dex,
                              memory=embodied, reason="人工复核：单目视频中的手与物体姿态估计存在残余误差；预印本并非直接对照。")
            steps.append({"topic": "embodied", "article": rows[1]["url"], "candidateVisible": visible,
                          "hint": hint, "impact": "limit", "memoryRevision": embodied["revision"]})
            dex_again, visible = capture("physical", rows[1])
            if dex_again["id"] != dex["id"]:
                raise ValueError("同一报道跨专题产生了重复条目。")
            physical = append("physical", "从视频学习灵巧操作，复测应先检查姿态估计的残余误差。", "initial", dex_again)
            steps.append({"topic": "physical", "article": rows[1]["url"], "candidateVisible": visible,
                          "reusedItem": True, "impact": "initial", "memoryRevision": physical["revision"]})
            ingest(rows[2])
            cold, visible = capture("physical", rows[2])
            hint = observe("physical", physical, cold)
            physical = append("physical", "复测要分别检查姿态估计和真机接触、对齐误差。", "limit", cold,
                              memory=physical, reason="人工复核：接触和对齐误差是另一类条件；预印本并非直接对照。")
            steps.append({"topic": "physical", "article": rows[2]["url"], "candidateVisible": visible,
                          "hint": hint, "impact": "limit", "memoryRevision": physical["revision"]})
            ingest(rows[3])
            awkn, visible = capture("physical", rows[3])
            hint = observe("physical", physical, awkn)
            unchanged = physical["history"][0]["statement"]
            physical = append("physical", unchanged, "insufficient", awkn, memory=physical,
                              reason="人工复核：该基准涉及整体运动与操作，摘要不足以直接修正此判断；预印本并非直接对照。")
            if physical["history"][0]["statement"] != unchanged:
                raise ValueError("资料不足时判断未按要求保留。")
            steps.append({"topic": "physical", "article": rows[3]["url"], "candidateVisible": visible,
                          "hint": hint, "impact": "insufficient", "memoryRevision": physical["revision"]})
            expected = {"embodied": embodied, "physical": physical}
            for key, mem in expected.items():
                if [e["revision"] for e in mem["history"]] != list(range(mem["revision"], 0, -1)):
                    raise ValueError("判断历史版本不连续。")
                for entry in mem["history"]:
                    for evidence in entry["evidence"]:
                        original = next(row for row in rows if row["url"] == evidence["url"])
                        if evidence["revision"] != 1 or evidence["excerpt"] not in (original["summary"] or original["title"]):
                            raise ValueError("判断证据不是快照原文或版本错误。")
            entries = (embodied["history"][-1], embodied["history"][0], physical["history"][-1],
                       physical["history"][-2], physical["history"][0])
            for step, entry, article in zip(steps, entries, (rows[0], rows[1], rows[1], rows[2], rows[3])):
                step.update(title=article["title"], published=article["published"],
                            statement=entry["statement"], evidence=entry["evidence"])
            restarted = Workspace(Path(workspace.store.path).parent, workspace.library, workspace.news)
            server.workspace = restarted
            for key, mem in expected.items():
                after = next(m for m in topic(key)["memories"] if m["id"] == mem["id"])
                if after["history"] != mem["history"]:
                    raise ValueError("重开后判断历史不一致。")
            catalog = api.call("knowledge")
            return {"asOf": AS_OF, "snapshotCanonicalSha256": digest, "steps": steps,
                    "counts": {"articles": len(rows), "knowledgeItems": len(catalog["items"]),
                               "memories": len(expected), "revisions": sum(m["revision"] for m in expected.values())},
                    "verified": {"unconfirmedPreserved": True, "historyAndEvidence": True,
                                 "crossTopicReuse": True, "restart": True},
                    "limitations": ["人工判定，预印本摘要并非直接对照。", "推荐未命中按实际结果报告，不能视为自动结论。"]}
    finally:
        if thread.is_alive():
            server.shutdown()
            thread.join(timeout=3)
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description="隔离回放四份已核对的公开 RSS 快照。")
    parser.add_argument("--snapshot", default="tmp/topics-live/current.json")
    args = parser.parse_args()
    path = Path(args.snapshot).expanduser().resolve()
    if any(part.casefold() == ".newsroom" for part in path.parts):
        parser.error("不能读取个人 .newsroom。")
    try:
        raw = path.read_bytes()
        snapshot = json.loads(raw.decode("utf-8-sig"))
        validate(snapshot)
        with tempfile.TemporaryDirectory(prefix="shiye-memory-replay-") as temp:
            root = Path(temp)
            (root / "initialized").touch()
            engine = Mock(spec=Ollama, port=11434)
            workspace = Workspace(root, Library(engine), Newsroom(root, engine))
            result = replay(workspace, snapshot)
        result["snapshotRawSha256"] = hashlib.sha256(raw).hexdigest()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"回放失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
