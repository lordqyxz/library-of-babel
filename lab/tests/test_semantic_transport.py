"""Offline transport tests using only fake responses and backends."""
import json
import unittest
from unittest.mock import Mock, patch

from lab.chat import ChatBackend, ChatError
from lab.semantic_transport import complete


def output(text="有效结果"):
    return {"status": "completed", "output": [{"type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": text}]}]}


class FakeResponse:
    def __init__(self, payload, status=200):
        self.status = status
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        self.reads = []

    def read(self, size):
        self.reads.append(size)
        return self.payload[:size]


class SemanticTransportTests(unittest.TestCase):
    def setUp(self):
        self.backend = ChatBackend("gpt-6.1-luna", True, _key="fake-test-secret", _provider="openai")

    def call(self, response):
        connection = Mock()
        connection.getresponse.return_value = response
        with patch("lab.semantic_transport.HTTPSConnection", return_value=connection) as client:
            result = complete(self.backend, "系统要求", "用户内容")
        return result, connection, client

    def test_responses_uses_exact_endpoint_and_payload(self):
        result, connection, client = self.call(FakeResponse(output("结果文字")))
        self.assertEqual(result, "结果文字")
        client.assert_called_once_with("api.openai.com", 443, timeout=150)
        method, path, body, headers = connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/responses"))
        self.assertEqual(json.loads(body), {"model": "gpt-6.1-luna", "instructions": "系统要求",
                                            "input": "用户内容", "store": False})
        self.assertEqual(headers["Authorization"], "Bearer fake-test-secret")
        connection.request.assert_called_once()
        connection.close.assert_called_once()

    def test_reasoning_can_precede_assistant_text(self):
        response = output("结果")
        response["output"].insert(0, {"type": "reasoning", "summary": []})
        self.assertEqual(self.call(FakeResponse(response))[0], "结果")

    def test_semantic_review_uses_responses_without_changing_validation(self):
        from lab.semantic_review import propose
        reply = json.dumps({"statement": "观察结果稳定。", "references": [{"source": 1, "sentence": 1}]}, ensure_ascii=False)
        connection = Mock()
        connection.getresponse.return_value = FakeResponse(output(reply))
        item = {"id": "test", "revision": 1, "title": "合成资料", "url": "", "published": "",
                "pages": [{"page": 1, "text": "The observed result was stable."}]}
        with patch("lab.semantic_transport.HTTPSConnection", return_value=connection):
            result = propose(self.backend, item)
        self.assertEqual(result["evidence"][0]["excerpt"], item["pages"][0]["text"])
        self.assertEqual(connection.request.call_args.args[1], "/v1/responses")

    def test_other_backends_are_passed_through(self):
        others = [Mock(), ChatBackend("gpt-5", True, _key="fake", _provider="openai"),
                  ChatBackend("gpt-6.1", False), ChatBackend("gpt-6.1", True, _key="fake", _provider="deepseek")]
        for backend in others:
            with self.subTest(backend=backend), patch.object(type(backend), "complete", create=True, return_value="原结果") if isinstance(backend, ChatBackend) else patch.object(backend, "complete", return_value="原结果"):
                with patch("lab.semantic_transport.HTTPSConnection") as client:
                    self.assertEqual(complete(backend, "sys", "user"), "原结果")
                    client.assert_not_called()

    def test_rejects_refusal_tool_empty_incomplete_and_key_echo(self):
        bad = [
            {"status": "incomplete", "output": output()["output"]},
            {"status": "completed", "output": [{"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": "private"}]}]},
            {"status": "completed", "output": [{"type": "function_call", "name": "tool"}]},
            {"status": "completed", "output": [{"type": "message", "role": "user", "content": [{"type": "output_text", "text": "x"}]}]},
            output("   "), output("fake-test-secret"), b"not-json",
        ]
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(ChatError) as caught:
                self.call(FakeResponse(payload))
            self.assertNotIn("fake-test-secret", str(caught.exception))
            self.assertNotIn("private", str(caught.exception))

    def test_http_error_and_read_limit_do_not_expose_body(self):
        for response, expected in ((FakeResponse(b"private-key", status=404), "HTTP 404"),
                                   (FakeResponse(b"x" * 2_000_001), "过长")):
            with self.subTest(expected=expected), self.assertRaises(ChatError) as caught:
                self.call(response)
            self.assertIn(expected, str(caught.exception))
            self.assertNotIn("private-key", str(caught.exception))

    def test_timeout_and_connection_errors_are_sanitized_without_retry(self):
        for error, expected in ((TimeoutError("private"), "超时"), (OSError("secret"), "连接")):
            connection = Mock()
            connection.request.side_effect = error
            with self.subTest(error=error), patch("lab.semantic_transport.HTTPSConnection", return_value=connection):
                with self.assertRaises(ChatError) as caught:
                    complete(self.backend, "sys", "user")
            self.assertIn(expected, str(caught.exception))
            self.assertNotIn(str(error), str(caught.exception))
            connection.request.assert_called_once()
            connection.close.assert_called_once()

    def test_missing_key_rejected_before_connection(self):
        backend = ChatBackend("gpt-6", True, _provider="openai")
        with patch("lab.semantic_transport.HTTPSConnection") as client, self.assertRaises(ChatError):
            complete(backend, "sys", "user")
        client.assert_not_called()
