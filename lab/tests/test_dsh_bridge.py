import contextvars
import unittest

from lab import dsh_bridge


@unittest.skipUnless(dsh_bridge.available(), 'DSH SDK or compatible Node unavailable')
class DshBridgeTests(unittest.TestCase):
    def test_real_agent_loop_calls_host_once_with_exact_inputs(self):
        calls = []

        def invoke(system, user):
            calls.append((system, user))
            return '答案 {{literal}}'

        self.assertEqual(dsh_bridge.complete('系统 {{literal}}', '问题\n第二行', invoke), '答案 {{literal}}')
        self.assertEqual(calls, [('系统 {{literal}}', '问题\n第二行')])

    def test_empty_system_and_callback_failure(self):
        self.assertEqual(dsh_bridge.complete('', 'question', lambda *_: 'ok'), 'ok')

        def fail(*_):
            raise ValueError('model failed')

        with self.assertRaisesRegex(ValueError, 'model failed'):
            dsh_bridge.complete('s', 'u', fail)

    def test_callback_runs_in_caller_context(self):
        marker = contextvars.ContextVar('marker', default='missing')
        marker.set('present')
        self.assertEqual(dsh_bridge.complete('s', 'u', lambda *_: marker.get()), 'present')

    def test_non_string_response_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'model response'):
            dsh_bridge.complete('s', 'u', lambda *_: None)


if __name__ == '__main__':
    unittest.main()
