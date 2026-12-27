import os
from pathlib import Path
import tempfile
import contextvars
from lab import sdk_bridge
import unittest
from unittest.mock import patch

from lab import pi_bridge


@unittest.skipUnless(pi_bridge.available(), 'Node 22.19+ and Pi package required')
class PiBridgeTests(unittest.TestCase):
    def test_real_agent_roundtrip_and_original_arguments(self):
        calls = []

        def invoke(system, user):
            calls.append((system, user))
            return '结果\n  第二行\n'

        self.assertEqual(pi_bridge.complete('系统\n提示', '问题\n原文', invoke), '结果\n  第二行\n')
        self.assertEqual(calls, [('系统\n提示', '问题\n原文')])

    def test_callback_failure_propagates_without_content_in_bridge_errors(self):
        def fail(*args):
            raise ValueError('callback failure')

        with self.assertRaisesRegex(ValueError, 'callback failure'):
            pi_bridge.complete('secret system', 'secret user', fail)
        with self.assertRaises(RuntimeError) as caught:
            pi_bridge.complete('secret system', 'secret user', lambda *_: None)
        self.assertNotIn('secret', str(caught.exception))

    def test_callback_runs_in_caller_context(self):
        marker = contextvars.ContextVar('marker', default='missing')
        marker.set('present')
        self.assertEqual(pi_bridge.complete('s', 'u', lambda *_: marker.get()), 'present')

    def test_environment_does_not_inherit_secrets(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'private-key', 'NODE_OPTIONS': 'private-key'}):
            env = sdk_bridge.environment()
            self.assertNotIn('OPENAI_API_KEY', env)
            self.assertNotIn('NODE_OPTIONS', env)
            self.assertNotIn('private-key', str(env))

    def test_bad_and_duplicate_protocol_messages(self):
        for body in (
            "process.stdout.write('not-json\\n');",
            "process.stdout.write('{\\\"type\\\":\\\"invoke\\\"}\\n{\\\"type\\\":\\\"invoke\\\"}\\n');",
        ):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, 'bridge.mjs').write_text(body, encoding='utf-8')
                with (
                    patch.object(pi_bridge, '_ROOT', Path(tmp)),
                    patch.object(pi_bridge, 'available', return_value=True),
                ):
                    with self.assertRaises(RuntimeError):
                        pi_bridge.complete('s', 'u', lambda *_: 'answer')

    def test_oversized_input_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'too large'):
            pi_bridge.complete('x' * sdk_bridge._MAX, 'u', lambda *_: 'ok')


if __name__ == '__main__':
    unittest.main()
