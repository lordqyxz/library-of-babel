"""拾页本机 HTTP 集成回归。真实处理路由、数据库和检索，隔离外部输入。"""

import json
import socket
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection, HTTPResponse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from lab import APP_NAME
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server

DAY = "2026-10-20"
TITLE = "机械臂抓取积木的真机实验"
SUMMARY = "研究人员展示了真实机械臂抓取积木的过程。样本内证据甲。"
URL = "https://www.qbitai.com/2026/10/112233.html"
NOTE = "样本内证据乙。机械臂更换夹爪后须复核张力。"
THIRD_PAGE = "样本内证据丙。机械臂标定需先校准夹爪的初始位置。"
QUESTION = "哪一页记录了机械臂标定和夹爪校准？"
RSS = f"""<rss><channel><item>
    <title>{TITLE}</title><description>{SUMMARY}</description><link>{URL}</link>
    <pubDate>Tue, 20 Oct 2026 01:00:00 GMT</pubDate>
</item></channel></rss>""".encode()


class WorkspaceHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        for module in ("server", "newsroom", "workspace"):
            self.enterContext(patch("lab." + module + ".today", return_value=DAY))
        self.download = self.enterContext(patch("lab.feeds._download", return_value=RSS))
        self.enterContext(patch("lab.investigate.read_article", side_effect=AssertionError))
        self.enterContext(patch("lab.chat.ChatBackend.complete", side_effect=AssertionError))
        self.engine = Mock(spec=Ollama, port=11434)
        self.engine.models.return_value = ("bge-m3", [])
        self.engine.embed.side_effect = lambda model, texts: [
            [1.0, 0.0] if "校准" in text else [0.0, 1.0] for text in texts
        ]
        self.start()
        self.addCleanup(self.stop)

    def start(self) -> None:
        self.server = Server(0, Library(self.engine), folder=self.folder)
        self.server.daemon_threads = False
        self.thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def api(self, route: str, data=None, expected: int = 200) -> dict:
        raw = isinstance(data, bytes)
        body = data if raw or data is None else json.dumps(data).encode()
        headers = {"X-Lab": "1", "Content-Type": "application/octet-stream" if raw else "application/json"}
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.request("GET" if data is None else "POST", "/api/" + route, body, headers)
            response = conn.getresponse()
            self.assertEqual(response.headers.get_content_type(), "application/json")
            result = json.load(response)
            self.assertEqual(response.status, expected, result)
            if expected >= 400:
                self.assertTrue(result["error"])
            return result

    def test_served_page_uses_application_name(self) -> None:
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.request("GET", "/")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn(f"<title>{APP_NAME}</title>", response.read().decode("utf-8"))

    def story(self) -> dict:
        result = self.api("sync", {"ids": ["qbitai"]})
        self.assertEqual(result["added"], 1)
        self.download.assert_called_once_with("qbitai")
        story, = self.api("desk?day=" + DAY)["events"]
        article, = story["articles"]
        return article

    def test_cold_navigation_queues_parallel_api_connections(self) -> None:
        self.enterContext(patch("lab.server.backends", return_value={}))
        server = Server(0, Library(self.engine), folder=self.folder / "cold")
        paths = ["/api/knowledge", "/api/library", "/api/desk?day=" + DAY,
                 "/api/knowledge/topics", "/api/knowledge/topic?id=physical",
                 "/api/knowledge/topic?id=embodied"] * 3
        pending = []
        thread = None
        try:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertGreaterEqual(server.request_queue_size, 32)
            # Queue connections before accepting, matching simultaneous cold-navigation requests.
            for path in paths:
                sock = socket.create_connection(("127.0.0.1", server.server_port), timeout=3)
                pending.append(sock)
                request = (f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\n"
                           "X-Lab: 1\r\nConnection: close\r\n\r\n")
                sock.sendall(request.encode("ascii"))
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            def response(sock):
                with closing(HTTPResponse(sock)) as reply:
                    reply.begin()
                    data = json.loads(reply.read())
                    return reply.status, data
            with ThreadPoolExecutor(max_workers=len(pending)) as pool:
                replies = list(pool.map(response, pending))
            self.assertTrue(all(status == 200 for status, _ in replies), replies)
            self.assertTrue(all("error" not in data for _, data in replies))
            for path in paths[:5]:
                with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as conn:
                    conn.request("GET", path)
                    self.assertEqual(conn.getresponse().status, 404, path)
        finally:
            for sock in pending:
                sock.close()
            if thread is not None:
                server.shutdown()
                thread.join(timeout=3)
            server.server_close()

    def collect(self, **extra) -> dict:
        payload = {"topic": "具身智能", "feeds": ["qbitai"], "limit": 1, "space": "主动收录"}
        run = self.api("runtime/collect", {**payload, **extra})
        self.assertEqual(set(run), {"id"})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = next(r for r in self.api("runtime")["runs"] if r["id"] == run["id"])
            if row["status"] != "running":
                self.assertEqual(row["status"], "done", row)
                return row
            time.sleep(0.01)
        self.fail("后台主动收录没有按时完成")

    def test_empty_store_and_capture_by_ledger_id(self) -> None:
        self.assertEqual(self.api("knowledge"), {"items": [], "archived": [], "edges": []})
        article = self.story()
        self.assertEqual(self.api("knowledge")["items"], [])
        self.api("knowledge/news", {"id": "unknown", "url": URL}, expected=400)
        saved = self.api("knowledge/news", {
            "id": article["id"], "space": "研究", "title": "非原始标题", "url": "https://example.org/",
        })["item"]
        item = self.api("knowledge/item?id=" + saved["id"])["item"]
        self.assertEqual(item["origin"], "news:" + article["id"])
        self.assertEqual((item["url"], item["title"], item["source"]), (URL, TITLE, "量子位"))
        self.assertEqual(item["pages"][0]["text"], SUMMARY)
        self.assertEqual(item["published"], article["published"])
        self.assertIn("具身智能", item["tags"])

    def test_search_literal_full_content_and_archive(self) -> None:
        item = self.api("knowledge/note", {"title": "Title", "space": "实验空间",
                        "tags": ["标记"], "text": "前" * 200 + "中文 100%_ MIXED"})["item"]
        for q in ("title", "实验空间", "标记", "中文 100%_ mixed"):
            route = "knowledge/search?" + urlencode({"q": q, "archived": "0"})
            self.assertEqual(self.api(route)["ids"], [item["id"]])
        self.assertEqual(self.api("knowledge/search?" + urlencode({"q": "%x", "archived": "0"}))["ids"], [])
        self.api("knowledge/search?archived=0&q=", expected=400)
        self.api("knowledge/search?archived=2&q=x", expected=400)
        self.api("knowledge/search?" + urlencode({"q": "x" * 201, "archived": "0"}), expected=400)
        self.api("knowledge/archive", {"id": item["id"], "archived": True})
        self.assertEqual(self.api("knowledge/search?archived=0&q=title")["ids"], [])
        self.assertEqual(self.api("knowledge/search?archived=1&q=title")["ids"], [item["id"]])
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.request("GET", "/api/knowledge/search?archived=0&q=title")
            self.assertEqual(conn.getresponse().status, 404)

    def test_batch_reports_duplicate_and_invalid_rows(self) -> None:
        row = {"kind": "news", "title": "新闻", "tags": [], "origin": "news:1",
               "pages": [(1, "正文")], "published": "", "url": URL, "source": "来源"}
        result = self.server.workspace._save({"kind": "news", "batch": True,
                 "_previous": {"rows": [row, {**row, "origin": "news:2"},
                                        {**row, "origin": "news:3", "url": "", "title": ""}]}})
        self.assertEqual((result["added"], result["skipped"], result["failed"]), (1, 1, 1))

    def test_mixed_query_revisions_page_numbers_archive_and_restart(self) -> None:
        news = self.api("knowledge/news", {"id": self.story()["id"]})["item"]
        target = "knowledge/import?" + urlencode({"name": "实验记录.md", "space": "机器人"})
        file = self.api(target, ("前言\f \f" + THIRD_PAGE).encode())["item"]
        note = self.api("knowledge/note", {
            "title": "实验手记", "space": "机器人", "tags": ["夹爪"], "text": NOTE,
        })["item"]
        items = [news, file, note]
        versions = {entry["id"]: entry["revision"] for entry in items}
        request = {"knowledge": True, "query": QUESTION, "method": "hybrid",
                   "keys": list(versions), "versions": versions, "limit": 8}
        answer = self.api("query", request)
        self.assertEqual((answer["method"], answer["total"]), ("hybrid", 4))
        self.assertEqual({s["kind"] for s in answer["sources"].values()}, {"note", "file", "news"})
        best = answer["sources"][str(answer["scores"]["hybrid"][0]["index"])]
        self.assertEqual((best["id"], best["page"], best["revision"]), (file["id"], 3, file["revision"]))
        self.assertIn(THIRD_PAGE, best["text"])
        self.engine.embed.assert_called()
        self.engine.answer.assert_not_called()

        update = {"id": note["id"], "revision": note["revision"], "title": "新版实验手记",
                  "space": "机器人", "tags": ["夹爪"], "text": "修订后仅保留机械臂夹爪张力试验。"}
        revised = self.api("knowledge/update", update)["item"]
        self.assertEqual(revised["revision"], note["revision"] + 1)
        self.api("knowledge/update", update, expected=400)
        self.api("query", request, expected=400)
        versions[note["id"]] = revised["revision"]
        fresh = self.api("query", request)
        hit, = [s for s in fresh["sources"].values() if s["id"] == note["id"]]
        self.assertEqual(hit["revision"], revised["revision"])
        self.assertIn(update["text"], hit["text"])
        self.assertNotIn(NOTE, str(fresh))

        self.api("knowledge/archive", {"id": file["id"], "archived": True})
        self.api("query", {"knowledge": True, "keys": [file["id"]], "query": QUESTION}, expected=400)
        self.stop()
        self.start()
        catalog = self.api("knowledge")
        self.assertEqual({item["id"] for item in catalog["items"]}, {news["id"], note["id"]})
        self.assertEqual([item["id"] for item in catalog["archived"]], [file["id"]])
        versions.pop(file["id"])
        result = self.api("query", {**request, "keys": list(versions)})
        self.assertNotIn(THIRD_PAGE, str(result))
        self.assertIn(update["text"], str(result))
        self.assertEqual(result["total"], 2)
        history = self.api("knowledge/history?id=" + note["id"])["versions"]
        self.assertEqual(len(history), 2)
        logs = self.api("runtime")["runs"]
        self.assertTrue(any(run["status"] == "failed" for run in logs))
        for text in (NOTE, SUMMARY, THIRD_PAGE, QUESTION, update["text"], URL, "实验记录.md"):
            self.assertNotIn(text, json.dumps(logs, ensure_ascii=False))
            self.assertNotIn(text.encode(), (self.folder / "runtime.sqlite3").read_bytes())

    def test_plugin_toggle_blocks_direct_and_background_refresh(self) -> None:
        self.api("runtime/toggle", {"id": "feeds", "enabled": False})
        self.api("sync", {"ids": ["qbitai"]}, expected=400)
        self.api("runtime/collect", {"topic": "具身智能", "limit": 1, "feeds": ["qbitai"],
                                     "refresh": True}, expected=400)
        self.download.assert_not_called()
        self.stop()
        self.start()
        tools = {t["id"]: t for t in self.api("runtime")["tools"]}
        self.assertFalse(tools["feeds"]["enabled"])
        self.api("runtime/toggle", {"id": "store", "enabled": False}, expected=400)
        self.api("runtime/toggle", {"id": "feeds", "enabled": True})
        self.story()

    def test_collect_once_even_after_archiving(self) -> None:
        run = self.collect(refresh=True)
        self.assertEqual([s["id"] for s in run["steps"]], ["feeds", "curate", "capture", "store"])
        self.assertTrue(all(s["status"] == "done" for s in run["steps"]))
        item, = self.api("knowledge")["items"]
        self.assertEqual((item["space"], item["title"], item["url"]), ("主动收录", TITLE, URL))
        self.collect()
        self.assertEqual(len(self.api("knowledge")["items"]), 1)
        self.api("knowledge/archive", {"id": item["id"], "archived": True})
        self.collect()
        catalog = self.api("knowledge")
        self.assertEqual(catalog["items"], [])
        self.assertEqual([row["id"] for row in catalog["archived"]], [item["id"]])
        self.download.assert_called_once_with("qbitai")


    def test_paper_status_only_sends_identifier_and_respects_plugin_toggle(self):
        payload = {"identifier": "10.1038/nature14539", "title": "Private example"}
        with patch("lab.paper_integrity._json", return_value={}) as lookup:
            self.api("knowledge/paper-status", {**payload, "identifier": "https://invalid.test/abc"}, 400)
            lookup.assert_not_called()
            status = self.api("knowledge/paper-status", payload)
            self.assertEqual(status["integrity"]["status"], "unknown")
            self.assertEqual(lookup.call_count, 2)
            self.assertNotIn("Private", repr(lookup.call_args_list))
            self.api("runtime/toggle", {"id": "paper_status", "enabled": False})
            self.api("knowledge/paper-status", payload, 400)
            self.assertEqual(lookup.call_count, 2)
            self.assertNotIn("Private", repr(self.api("runtime")))
            self.assertEqual(self.api("knowledge")["items"], [])

    def test_synthesis_needs_consent_and_deep_is_plugin_specific(self):
        path = "knowledge/synthesis?threadId=before&turnId=answer"
        self.assertEqual(self.api(path), {"history": []})
        self.api(path + "&turnId=again", expected=400)
        self.api("knowledge/synthesis", {"threadId": "before", "turnId": "answer"}, 400)
        with patch("lab.kernel.deep_available", return_value=True):
            self.api("runtime/kernel", {"id": "qa_ask", "kernel": "deep"}, 400)
            tools = self.api("runtime/kernel", {"id": "domain_study", "kernel": "deep"})["tools"]
            enabled = {t["id"]: t["kernel"] for t in tools if t.get("deepAvailable")}
            self.assertEqual(enabled, {"domain_study": "deep"})
            self.api("runtime/toggle", {"id": "domain_study", "enabled": False})
            self.api("knowledge/synthesis", {"threadId": "before", "turnId": "answer"}, 400)
            self.assertEqual(self.api(path), {"history": []})

