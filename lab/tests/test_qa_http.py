"""在临时知识库上走真实 HTTP、检索和会话存储，隔离模型与凭据。"""

import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server


class QAHttpTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.engine = Mock(spec=Ollama, port=11434)
        self.engine.models.return_value = (None, [])
        self.enterContext(patch("lab.semantic_topics.backends",
                                return_value={"cloud": SimpleNamespace(cloud=True)}))
        self.complete = self.enterContext(patch("lab.semantic_transport.complete",
                                                side_effect=AssertionError("未配置模拟回答")))
        self.start()
        self.addCleanup(self.stop)
        self.note = {"title": "合成百科 Atlas9 采样频率", "space": "实验", "tags": [],
                     "text": "Atlas9 试验的采样频率为 400 Hz。该数字只描述采样频率。"}
        item = self.api("note", self.note)["item"]
        self.key = item["id"]
        self.ask = {"query": "Atlas9 试验的采样频率是多少？", "keys": [self.key],
                    "versions": {self.key: 1}, "method": "bm25", "limit": 3, "generator": ""}

    def start(self):
        self.server = Server(0, Library(self.engine), folder=self.folder)
        self.server.daemon_threads = False
        self.thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def api(self, path="qa", data=None, expected=200, *, headers=None):
        body = None if data is None else json.dumps(data).encode()
        headers = {"X-Lab": "1"} if headers is None else headers
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.request("GET" if body is None else "POST", "/api/knowledge/" + path,
                         body, {"Content-Type": "application/json", **headers})
            response = conn.getresponse()
            self.assertEqual(response.headers.get_content_type(), "application/json")
            result = json.load(response)
            self.assertEqual(response.status, expected, result)
            if expected >= 400:
                self.assertTrue(result["error"])
            return result

    def fetch(self, thread):
        return self.api("qa?id=" + thread["id"])["thread"]

    @staticmethod
    def target(thread):
        return {"threadId": thread["id"], "turnId": thread["turns"][-1]["id"], "index": 0}

    def update(self):
        self.api("update", dict(self.note, id=self.key, revision=1,
                                text="Atlas9 试验的采样频率修订为 500 Hz。该数字只描述采样频率。"))

    def test_tracking_uses_the_selected_turn_and_rejects_stale_or_unauthorized_requests(self):
        self.api("tracking", expected=404, headers={})
        self.api("tracking?threadId=x", expected=400)
        self.api("tracking/start", {}, expected=403, headers={})
        self.assertEqual(self.api("tracking"), {"tracks": []})
        t = self.api("qa/ask", self.ask)["thread"]
        key = {"threadId": t["id"], "turnId": t["turns"][0]["id"]}
        data = dict(key, generator="cloud", expectedVersion=0)
        self.api("tracking/start", data, 400)
        self.complete.assert_not_called()
        ev = t["turns"][0]["claims"][0]["evidence"][0]
        draft = {"id":"b1", "text":"预期复测采样频率相同", "kind":"hypothesis", "condition":"条件相同",
                 "reason":"已有采样记录", "test":"复测是否相同", "status":"baseline",
                 "evidence":[{"key":"O1", "quote":ev["excerpt"]}]}
        self.complete.side_effect = [json.dumps({"beliefs":[draft]}), json.dumps({"approved":["b1"]})]
        started = self.api("tracking/start", dict(data, cloudConfirmed=True))
        self.assertEqual(started["history"][0]["kernel"], "native")
        self.assertEqual(self.api()["tracks"][0]["turnId"], key["turnId"])
        self.api("tracking/start", dict(data, cloudConfirmed=True), 400)
        self.api("tracking/pause", dict(key, expectedVersion=0, active=False), 400)
        paused = self.api("tracking/pause", dict(key, expectedVersion=1, active=False))
        self.assertFalse(paused["track"]["active"])
        self.assertEqual(self.complete.call_count, 2)

    def test_local_access_and_invalid_input_leave_no_threads(self):
        self.api("qa", expected=404, headers={})
        self.api("qa/ask", self.ask, 403, headers={})
        foreign = {"X-Lab": "1", "Origin": "http://example.invalid"}
        self.api("qa", expected=403, headers=foreign)
        self.api("qa/ask", self.ask, 403, headers=foreign)
        for path in ("qa?id=", "qa?id=a&id=b", "qa?id=missing"):
            self.api(path, expected=400)
        for changes in ({"query": " "}, {"query": "问" * 401}, {"keys": []},
                        {"keys": [self.key, self.key]}, {"versions": {}},
                        {"versions": {self.key: True}}, {"versions": {self.key: 2}},
                        {"method": "unknown"}, {"limit": True}, {"parentId": "orphan"},
                        {"generator": "unconfigured"}):
            with self.subTest(changes=changes):
                self.api("qa/ask", self.ask | changes, 400)
        self.assertEqual(self.api(), {"threads": [], "reviews": []})
        self.complete.assert_not_called()

    def test_cloud_consent_each_turn_and_model_review(self):
        self.api("note", dict(self.note, title="Atlas9 未选中的对照组", text="对照组为 799 Hz。"))
        request = dict(self.ask, generator="cloud")
        for value in (False, "true", 1):
            result = self.api("qa/ask", dict(request, cloudConfirmed=value), 400)
            self.assertIn("确认", result["error"])
        self.complete.assert_not_called()
        self.assertEqual(self.api()["threads"], [])

        fact = "Atlas9 试验的采样频率为 400 Hz。"
        proposal = {"status": "answered", "claims": [{"kind": "fact", "text": fact,
                    "evidence": [{"ref": 1, "excerpt": fact}]}]}
        verdict = {"conflict": False, "verdicts": [{"index": 1, "supported": True}]}
        self.complete.side_effect = [json.dumps(proposal), json.dumps(verdict)]
        thread = self.api("qa/ask", dict(request, cloudConfirmed=True))["thread"]
        self.assertEqual(thread["turns"][0]["claims"][0]["text"], fact)
        self.assertEqual(self.complete.call_count, 2)
        for call in self.complete.call_args_list:
            payload = json.loads(call.args[2])
            self.assertIn("400 Hz", payload["sources"][0]["text"])
            self.assertNotIn("799 Hz", call.args[2])
        follow = dict(request, threadId=thread["id"], parentId=thread["turns"][0]["id"],
                      query="它为什么采用这个采样频率？")
        self.api("qa/ask", follow, 400)
        self.assertEqual(self.complete.call_count, 2)
        self.assertEqual(self.fetch(thread), thread)

        # 逐字引用正确，也不能用频率数字证明采用它的原因。
        proposal["claims"][0]["text"] = "Atlas9 采用这个频率是为了节能。"
        verdict["verdicts"][0]["supported"] = False
        self.complete.side_effect = [json.dumps(proposal), json.dumps(verdict)]
        rejected = self.api("qa/ask", dict(follow, cloudConfirmed=True))["thread"]
        self.assertEqual(self.complete.call_count, 4)
        for call in self.complete.call_args_list[2:]:
            payload = json.loads(call.args[2])
            self.assertEqual(payload["context_questions"], [self.ask["query"]])
            self.assertEqual(payload["question"], follow["query"])
        last = rejected["turns"][-1]
        self.assertEqual((last["status"], last["claims"]), ("insufficient", []))
        self.api("qa/confirm", self.target(rejected), 400)
        self.assertEqual(self.fetch(thread), rejected)

    def test_followup_scope_parent_and_stale_confirmation(self):
        other = self.api("note", dict(self.note, title="另一组数据", text="采样频率为 799 Hz。"))["item"]
        thread = self.api("qa/ask", self.ask)["thread"]
        turn, = thread["turns"]
        self.assertEqual(turn["status"], "answered")
        self.assertEqual(turn["claims"][0]["kind"], "excerpt")
        ev, = turn["claims"][0]["evidence"]
        self.assertEqual((ev["id"], ev["revision"], ev["page"]), (self.key, 1, 1))
        self.assertIn("400 Hz", ev["excerpt"])
        follow = dict(self.ask, threadId=thread["id"], parentId=turn["id"], query="它的采样频率呢？")
        self.api("qa/ask", dict(follow, keys=[other["id"]], versions={other["id"]: 1}), 400)
        next_thread = self.api("qa/ask", follow)["thread"]
        self.assertEqual([t["query"] for t in next_thread["turns"]], [turn["query"], follow["query"]])
        self.assertEqual(next_thread["turns"][1]["status"], "answered")
        self.api("qa/ask", follow, 400)
        self.assertEqual(self.fetch(thread), next_thread)
        self.update()
        self.api("qa/confirm", self.target(thread), 400)
        self.assertFalse(self.fetch(thread)["turns"][0]["claims"][0]["confirmed"])
        reviews = self.api()["reviews"]
        self.assertEqual({r["turnId"] for r in reviews}, {t["id"] for t in next_thread["turns"]})

    def test_confirm_review_and_explicit_resolution_survive_restart(self):
        thread = self.api("qa/ask", self.ask)["thread"]
        target = self.target(thread)
        for invalid in ({"index": False}, {"index": -1}, {"index": 1},
                        {"resolveReview": "true"}, {"resolveReview": True}):
            self.api("qa/confirm", target | invalid, 400)
        confirmed = self.api("qa/confirm", target)["thread"]
        self.assertTrue(confirmed["turns"][0]["claims"][0]["confirmed"])
        self.assertEqual(self.api("qa/confirm", target)["thread"], confirmed)
        self.assertEqual(self.api()["reviews"], [])
        self.update()
        reminder, = self.api()["reviews"]
        self.assertEqual(reminder["turnId"], target["turnId"])
        changes = [{"id": self.key, "revision": 2, "kind": "updated"}]
        self.assertEqual(reminder["changes"], [dict(changes[0], title=self.note["title"], published="")])
        self.assertTrue(self.fetch(thread)["turns"][0]["claims"][0]["needsReview"])
        review = dict(target, changes=changes, method="bm25", limit=3, generator="")
        self.api("qa/review", dict(review, changes=[dict(changes[0], revision=1)]), 400)
        self.api("qa/review", dict(review, generator="cloud"), 400)
        self.complete.assert_not_called()
        self.assertEqual(len(self.api()["threads"]), 1)
        revised = self.api("qa/review", review)["thread"]
        self.assertNotEqual(revised["id"], thread["id"])
        new_turn, = revised["turns"]
        self.assertEqual(new_turn["reviewOf"], target["turnId"])
        self.assertEqual(new_turn["reviewSource"], reminder)
        self.assertIn("500 Hz", new_turn["claims"][0]["evidence"][0]["excerpt"])
        self.api("qa/confirm", self.target(revised))
        self.assertEqual(self.api()["reviews"], [reminder])
        resolve = dict(self.target(revised), resolveReview=True)
        resolved = self.api("qa/confirm", resolve)["thread"]
        self.assertTrue(resolved["turns"][0]["reviewResolved"])
        self.assertEqual(self.api("qa/confirm", resolve)["thread"], resolved)
        self.api("qa/review", review, 400)
        self.stop()
        self.start()
        state = self.api()
        self.assertEqual(state["reviews"], [])
        self.assertEqual({t["id"]: t["stale"] for t in state["threads"]},
                         {thread["id"]: True, revised["id"]: False})
        self.assertEqual(self.fetch(revised), resolved)
        old = self.fetch(thread)["turns"][0]["claims"][0]
        self.assertTrue(old["superseded"])
        self.assertFalse(old["needsReview"])
        self.assertEqual(old["evidence"], confirmed["turns"][0]["claims"][0]["evidence"])

    def test_review_cannot_replace_with_old_source_alone(self):
        from lab.qa_evidence import answer

        thread = self.api("qa/ask", self.ask)["thread"]
        target = self.target(thread)
        self.api("qa/confirm", target)
        self.api("note", dict(self.note, title="Atlas9 后续试验", text="Atlas9 采样频率调整为 500 Hz。"))
        reminder, = self.api()["reviews"]
        changes = [{k: c[k] for k in ("id", "revision", "kind")} for c in reminder["changes"]]
        def old_only(workspace, data, items, history):
            return answer(workspace, data, items[:1], history)
        with patch("lab.qa_evidence.answer", side_effect=old_only):
            draft = self.api("qa/review", dict(target, changes=changes, method="bm25", limit=3, generator=""))["thread"]
        self.assertFalse(draft["turns"][0]["claims"][0]["canResolveReview"])
        self.api("qa/confirm", dict(self.target(draft), resolveReview=True), 400)
        self.assertFalse(self.fetch(thread)["turns"][0]["claims"][0]["superseded"])
        self.assertEqual(len(self.api()["reviews"]), 1)
        self.assertTrue(draft["turns"][0]["canKeepOriginal"])
        keep = dict(threadId=draft["id"], turnId=draft["turns"][0]["id"], keepOriginal=True)
        kept = self.api("qa/confirm", keep)["thread"]
        self.assertTrue(kept["turns"][0]["keptOriginal"])
        self.assertFalse(kept["turns"][0]["claims"][0]["confirmed"])
        self.assertEqual(self.api()["reviews"], [])
        self.assertEqual(self.api("qa/confirm", keep)["thread"], kept)
        self.assertFalse(self.fetch(thread)["turns"][0]["claims"][0]["superseded"])
