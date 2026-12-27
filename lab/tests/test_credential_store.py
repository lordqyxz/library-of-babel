"""真实 WinCred 操作仅限每次测试新建的随机目标。"""

import ctypes
import sys
import unittest
import uuid
from unittest.mock import patch

from lab import credential_store as store


def isolated_store():
    class IsolatedStore(store.WindowsCredentialStore):
        _namespace = "LibraryOfBabelTest-" + uuid.uuid4().hex

    return IsolatedStore


class CredentialStoreTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "需要 Windows 凭据管理器")
    def test_windows_round_trip_and_cleanup(self):
        factory = isolated_store()
        first = factory()
        self.assertRegex(first._target("openai"), r"^LibraryOfBabelTest-[0-9a-f]{32}/openai$")
        self.assertRegex(first._target("deepseek"), r"^LibraryOfBabelTest-[0-9a-f]{32}/deepseek$")
        try:
            self.assertIsNone(first.read("openai"))
            self.assertIsNone(first.read("deepseek"))
            first.write("openai", "demo", "invalid-test-key-one")
            first.write("deepseek", "demo", "invalid-test-key-two")
            second = factory()
            self.assertEqual(second.read("openai"), ("demo", "invalid-test-key-one"))
            second.write("openai", "新版", "invalid-test-replacement")
            self.assertEqual(first.read("openai"), ("新版", "invalid-test-replacement"))
            first.delete("openai")
            second.delete("openai")
            self.assertIsNone(first.read("openai"))
            self.assertEqual(second.read("deepseek"), ("demo", "invalid-test-key-two"))
        finally:
            try:
                first.delete("openai")
            finally:
                first.delete("deepseek")
        self.assertIsNone(first.read("deepseek"))

    def test_no_supported_api(self):
        with patch.object(sys, "platform", "linux"), patch.object(ctypes, "WinDLL", create=True) as load:
            self.assertIsNone(store.windows_store())
            load.assert_not_called()
        with patch.object(sys, "platform", "win32"):
            for failure in (OSError(), AttributeError()):
                with patch.object(ctypes, "WinDLL", create=True, side_effect=failure):
                    self.assertIsNone(store.windows_store())

    def mock_store(self):
        load = self.enterContext(patch.object(ctypes, "WinDLL", create=True))
        return isolated_store()(), load.return_value

    def test_reject_arbitrary_targets_and_bad_values_before_wincred(self):
        client, api = self.mock_store()
        for provider in ("other", "openai\0suffix", [], None):
            with self.assertRaises(ValueError):
                client.read(provider)
            with self.assertRaises(ValueError):
                client.write(provider, "demo", "invalid-test-key")
            with self.assertRaises(ValueError):
                client.delete(provider)
        for value in ("", "invalid-test-key\n", None, "x" * 2560):
            with self.assertRaises(ValueError):
                client.write("openai", "demo", value)
        api.CredReadW.assert_not_called()
        api.CredWriteW.assert_not_called()
        api.CredDeleteW.assert_not_called()

    def test_native_failures_are_redacted(self):
        client, api = self.mock_store()
        api.CredReadW.return_value = api.CredDeleteW.return_value = False
        api.CredWriteW.side_effect = OSError("invalid-test-key")
        with patch.object(ctypes, "get_last_error", create=True, return_value=5):
            for operation, args in ((client.read, ()), (client.delete, ()),
                                    (client.write, ("demo", "invalid-test-key"))):
                with self.assertRaises(ValueError) as error:
                    operation("openai", *args)
                self.assertEqual(str(error.exception), store._FAILURE)

    def test_corrupt_blobs_are_redacted_and_freed(self):
        client, api = self.mock_store()
        for raw in (b"invalid-test-key", b"\xff", b'{"key":"invalid-test-key"}',
                    b'{"key":null,"model":"demo"}', b'["invalid-test-key"]', b""):
            blob = ctypes.create_string_buffer(raw)
            item = store._Credential(CredentialBlobSize=len(raw), CredentialBlob=ctypes.addressof(blob))

            def read(target, kind, flags, output):
                pointer = ctypes.POINTER(store._Credential)
                ctypes.cast(output, ctypes.POINTER(pointer))[0] = ctypes.pointer(item)
                return True

            api.CredReadW.side_effect = read
            api.CredFree.reset_mock()
            with self.assertRaises(ValueError) as error:
                client.read("deepseek")
            self.assertEqual(str(error.exception), store._INVALID)
            api.CredFree.assert_called_once()
