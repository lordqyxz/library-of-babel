import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import kernel, semantic_transport
from lab.runtime import Runtime


class KernelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'runtime.db'
        self.runtime = Runtime(self.path)
        self.runtime.register('plain', 'Plain', '', lambda p: {})
        self.runtime.register('test', 'Test', '', lambda p: {}, switchable=True)

    def test_selection_persistence_and_permissions(self):
        with self.assertRaises(ValueError):
            self.runtime.set_kernel('plain', 'pi')
        with self.assertRaises(ValueError):
            self.runtime.set_kernel('test', 'bad')
        with patch('lab.kernel.pi_available', return_value=False):
            with self.assertRaises(ValueError):
                self.runtime.set_kernel('test', 'pi')
        with patch('lab.kernel.pi_available', return_value=True):
            self.runtime.set_kernel('test', 'pi')
        other = Runtime(self.path)
        other.register('test', 'Test', '', lambda p: {}, switchable=True)
        self.assertEqual(other.tools()[0]['kernel'], 'pi')
        self.assertNotIn('kernel', self.runtime.tools()[0])
        other.set_kernel('test', 'native')
        self.assertEqual(other.tools()[0]['kernel'], 'native')
        self.runtime.enable('test', False)
        with self.assertRaises(ValueError):
            self.runtime.run('app', 'label', [('test', {})])

    def test_calls_and_failure_cleanup(self):
        class Backend:
            def complete(self, system, user):
                return 'ok'

        def handler(p):
            self.assertEqual(kernel.current_kernel(), 'native')
            semantic_transport.complete(Backend(), 'secret system', 'secret input')
            semantic_transport.complete(Backend(), 's', 'u')
            raise ValueError('failed')

        self.runtime._tools['test'].handler = handler
        with self.assertRaises(ValueError):
            self.runtime.run('app', 'label', [('test', {})])
        step = self.runtime.runs()[0]['steps'][0]
        self.assertEqual((step['kernel'], step['kernelCalls']), ('native', 2))
        self.assertNotIn('secret', str(self.runtime.runs()))
        self.assertEqual(kernel.current_kernel(), 'native')

    def test_concurrency_and_snapshot(self):
        barrier = threading.Barrier(2)
        seen = []

        def handler(p):
            barrier.wait(timeout=5)
            seen.append(kernel.current_kernel())
            barrier.wait(timeout=5)
            seen.append(kernel.current_kernel())
            return {}

        self.runtime._tools['test'].handler = handler

        def run():
            self.runtime.run('app', 'label', [('test', {})])

        with patch('lab.kernel.pi_available', return_value=True):
            self.runtime.set_kernel('test', 'pi')
            t = threading.Thread(target=run)
            t.start()
            barrier.wait(timeout=5)
            self.runtime.set_kernel('test', 'native')
            barrier.wait(timeout=5)
            t.join(timeout=5)
        self.assertFalse(t.is_alive())
        self.assertEqual(seen, ['pi', 'pi'])
        self.assertEqual(kernel.current_kernel(), 'native')

    def test_pi_routes_and_counts(self):
        import sys
        from types import SimpleNamespace

        fake = SimpleNamespace(
            available=lambda: True, complete=lambda s, u, invoke: invoke(s, u) + invoke(s, u)
        )

        class Backend:
            def complete(self, system, user):
                return 'ok'

        self.runtime._tools['test'].handler = lambda p: {
            'value': semantic_transport.complete(Backend(), 's', 'u')
        }
        import lab

        with (
            patch.dict(sys.modules, {'lab.pi_bridge': fake}),
            patch.object(lab, 'pi_bridge', fake, create=True),
            patch.object(kernel, 'pi_available', return_value=True),
        ):
            self.runtime.set_kernel('test', 'pi')
            result = self.runtime.run('app', 'label', [('test', {})])
        self.assertEqual(result['result']['value'], 'okok')
        self.assertEqual(self.runtime.runs()[0]['steps'][0]['kernelCalls'], 2)

    def test_dsh_selection_and_cached_availability(self):
        self.runtime.register('another', 'Another', '', lambda p: {}, switchable=True)
        with (
            patch('lab.kernel.pi_available', return_value=False) as pi,
            patch('lab.kernel.dsh_available', return_value=True) as dsh,
        ):
            self.runtime.set_kernel('test', 'dsh')
            dsh.reset_mock()
            items = self.runtime.tools()
            self.runtime.tools()
            self.assertEqual(pi.call_count, 1)
            self.assertEqual(dsh.call_count, 1)
            self.assertTrue(items[1]['dshAvailable'])
        other = Runtime(self.path)
        other.register('test', 'Test', '', lambda p: {}, switchable=True)
        self.assertEqual(other.tools()[0]['kernel'], 'dsh')
        with patch('lab.kernel.dsh_available', return_value=False):
            with self.assertRaises(ValueError):
                other.set_kernel('test', 'dsh')
            with self.assertRaises(ValueError):
                with kernel.execution('dsh'):
                    kernel.complete('s', 'u', lambda s, u: self.fail('fallback'))

    def test_actual_dsh_sdk_callback_and_event(self):
        from lab import dsh_bridge

        if not dsh_bridge.available():
            self.skipTest('DSH SDK not installed')

        class Backend:
            def complete(self, system, user):
                self.assert_kernel = kernel.current_kernel()
                return 'mock response'

        backend = Backend()
        self.runtime._tools['test'].handler = lambda p: {
            'value': semantic_transport.complete(backend, 'system', 'user')
        }
        self.runtime.set_kernel('test', 'dsh')
        result = self.runtime.run('app', 'label', [('test', {})])
        self.assertEqual(result['result']['value'], 'mock response')
        self.assertEqual(backend.assert_kernel, 'dsh')
        self.assertEqual(self.runtime.runs()[0]['steps'][0]['kernelCalls'], 1)

    def test_two_concurrent_contexts(self):
        barrier = threading.Barrier(2)
        observed = []

        def run(name):
            with kernel.execution(name) as state:
                barrier.wait(timeout=5)
                kernel.complete('s', 'u', lambda s, u: observed.append(kernel.current_kernel()) or 'ok')
                observed.append((name, state['calls']))

        import sys
        from types import SimpleNamespace

        fake = SimpleNamespace(complete=lambda s, u, invoke: invoke(s, u))
        import lab

        with (
            patch.dict(sys.modules, {'lab.dsh_bridge': fake}),
            patch.object(lab, 'dsh_bridge', fake, create=True),
            patch('lab.kernel.dsh_available', return_value=True),
        ):
            threads = [threading.Thread(target=run, args=(name,)) for name in ('native', 'dsh')]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
        self.assertCountEqual(observed, ['native', 'dsh', ('native', 1), ('dsh', 1)])


if __name__ == '__main__':
    unittest.main()
