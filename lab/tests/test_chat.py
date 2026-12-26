"""模拟两种 HTTP 连接，全程不访问真实模型或密钥。"""

import json
import os
import unittest
from unittest.mock import patch

from lab.chat import ChatError, RuntimeProviders, backends


class ChatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.http = self.enterContext(patch("lab.chat.HTTPConnection"))
        self.https = self.enterContext(patch("lab.chat.HTTPSConnection"))
        for factory in (self.http, self.https):
            response = factory.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({
                "choices": [{"message": {"content": " 回答 [1] "}}],
            }).encode()

    def test_ollama_without_credentials(self) -> None:
        models = backends(11435, ["qwen", "qwen", "remote:cloud"])
        self.assertEqual(list(models), ["本机 · qwen"])
        model = models["本机 · qwen"]
        self.assertFalse(model.cloud)
        self.assertEqual(model.complete("遵循资料", "问题"), "回答 [1]")
        self.http.assert_called_once_with("127.0.0.1", 11435, timeout=150)
        method, path, data, headers = self.http.return_value.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(json.loads(data), {
            "model": "qwen",
            "messages": [{"role": "system", "content": "遵循资料"},
                         {"role": "user", "content": "问题"}],
        })
        self.assertNotIn("Authorization", headers)
        self.https.assert_not_called()

    def test_cloud_requires_explicit_key_and_model(self) -> None:
        for config in ({"OPENAI_MODEL": "test"}, {"OPENAI_API_KEY": "fake"},
                       {"OPENAI_MODEL": "test", "OPENAI_API_KEY": "   "}):
            with self.subTest(config=config), patch.dict(os.environ, config):
                self.assertEqual(backends(11434, []), {})

    def test_same_model_name_separate_credentials(self) -> None:
        os.environ.update(
            LOCAL_MODEL="demo", LOCAL_API_KEY="fake-local",
            OPENAI_MODEL="demo", OPENAI_API_KEY="fake-cloud",
            OPENAI_BASE_URL="http://example.invalid",
        )
        models = backends(11434, ["demo"])
        self.assertEqual(len(models), 3)
        self.assertNotIn("fake", repr(models))
        models["本机 · demo"].complete("要求", "提问")
        self.assertNotIn("Authorization", self.http.return_value.request.call_args.args[3])
        models["本机兼容接口 · demo"].complete("要求", "提问")
        self.http.assert_called_with("127.0.0.1", 1234, timeout=150)
        self.assertEqual(self.http.return_value.request.call_args.args[3]["Authorization"],
                         "Bearer fake-local")
        cloud = models["OpenAI · demo"]
        self.assertTrue(cloud.cloud)
        self.assertEqual(cloud.complete("要求", "提问"), "回答 [1]")
        self.https.assert_called_once_with("api.openai.com", 443, timeout=150)
        method, path, data, headers = self.https.return_value.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(json.loads(data)["model"], "demo")
        self.assertEqual(json.loads(data)["messages"][1], {"role": "user", "content": "提问"})
        self.assertEqual(headers["Authorization"], "Bearer fake-cloud")
        self.assertNotIn(b"fake", data)

    def test_local_server_custom_url(self) -> None:
        os.environ.update(LOCAL_MODEL="demo", LOCAL_BASE_URL="https://[::1]:9191/custom/v1/")
        model, = backends(11434, []).values()
        model.complete("要求", "提问")
        self.https.assert_called_once_with("::1", 9191, timeout=150)
        self.assertEqual(self.https.return_value.request.call_args.args[1],
                         "/custom/v1/chat/completions")

    def test_provider_runtime_isolation_and_clear(self) -> None:
        runtime = RuntimeProviders()
        for provider in ("openai", "deepseek"):
            reply = runtime.configure({"provider": provider, "model": "sample",
                                       "key": "mock-secret-" + provider})
            self.assertNotIn("secret", repr(reply))
        self.assertEqual(backends(11435, []), {})
        self.assertEqual(backends(11435, [], RuntimeProviders()), {})
        self.https.assert_not_called()
        models = backends(11435, [], runtime)
        self.assertNotIn("secret", repr(models))
        for provider, path in (("OpenAI", "/v1/chat/completions"), ("DeepSeek", "/chat/completions")):
            model = models[provider + " · sample"]
            self.assertTrue(model.cloud)
            self.assertEqual(model.complete("系统", "问题"), "回答 [1]")
            self.https.assert_called_with("api." + provider.lower() + ".com", 443, timeout=150)
            _, actual, body, headers = self.https.return_value.request.call_args.args
            self.assertEqual(path, actual)
            self.assertEqual(headers["Authorization"], "Bearer mock-secret-" + provider.lower())
            self.assertNotIn(b"mock-secret-", body)
            runtime.configure({"provider": provider.lower(), "clear": True})
            self.assertNotIn(provider + " · sample", backends(11435, [], runtime))

    def test_deepseek_environment_and_runtime_validation(self) -> None:
        os.environ.update(DEEPSEEK_MODEL="deepseek-flash", DEEPSEEK_API_KEY="mock-secret-ds",
                          DEEPSEEK_BASE_URL="https://example.invalid")
        runtime = RuntimeProviders()
        model, = backends(11435, [], runtime).values()
        model.complete("系统", "问")
        self.https.assert_called_once_with("api.deepseek.com", 443, timeout=150)
        config = {"provider": "deepseek", "model": "demo", "key": "another-mock-secret"}
        for bad in ({"provider": "external"}, {"key": "oops"}, {"key": "sk-proj-mock-only"},
                    {"model": "sk-mock-only"}, {"model": ["bad"]}, {"key": "a\r\nb"},
                    {"base_url": "https://example.invalid"}):
            with self.subTest(fields=bad.keys()), self.assertRaises(ValueError):
                runtime.configure({**config, **bad})
        runtime.configure(config)
        self.assertEqual(list(backends(11435, [], runtime)), ["DeepSeek · demo"])
        runtime.configure({"provider": "deepseek", "clear": True})
        self.assertEqual(list(backends(11435, [], runtime)), ["DeepSeek · deepseek-flash"])

    def test_invalid_local_urls_do_not_disable_ollama(self) -> None:
        os.environ.update(LOCAL_MODEL="demo", LOCAL_API_KEY="fake-local")
        for url in ("http://192.168.0.2/v1", "https://example.invalid/v1", "file:///v1",
                    "http://localhost:99999", "http://127.0.0.1@host", "http://bad@localhost",
                    "http://[::1", "http://localhost/v1?secret=bad", "http://localhost:0"):
            with self.subTest(url=url):
                os.environ["LOCAL_BASE_URL"] = url
                self.assertEqual(list(backends(11434, ["qwen"])), ["本机 · qwen"])
        self.http.assert_not_called()
        self.https.assert_not_called()

    def test_redirects_and_errors_never_expose_response_or_key(self) -> None:
        os.environ.update(OPENAI_MODEL="demo", OPENAI_API_KEY="fake-secret")
        model, = backends(11434, []).values()
        conn = self.https.return_value
        response = conn.getresponse.return_value
        response.read.return_value = b"fake-secret"
        for status in (302, 307, 401, 429, 503):
            response.status = status
            with self.assertRaisesRegex(ChatError, str(status)) as exc:
                model.complete("要求", "提问")
            self.assertNotIn("fake-secret", str(exc.exception))
        response.read.assert_not_called()
        self.assertEqual(conn.request.call_count, 5)
        self.assertEqual(conn.close.call_count, 5)
        self.http.assert_not_called()

    def test_invalid_content_and_timeout(self) -> None:
        model, = backends(11434, ["qwen"]).values()
        conn = self.http.return_value
        for payload in (b"bad", b"{}", b'{"choices":[]}', b'{"choices":[null]}',
                        b'{"choices":[{"message":{"content":" "}}]}', b"x" * 2_000_001):
            conn.getresponse.return_value.read.return_value = payload
            with self.assertRaises(ChatError):
                model.complete("要求", "提问")
        for error in (TimeoutError("fake-secret"), OSError("fake-secret")):
            conn.request.side_effect = error
            with self.assertRaises(ChatError) as exc:
                model.complete("要求", "提问")
            self.assertNotIn("fake-secret", str(exc.exception))
