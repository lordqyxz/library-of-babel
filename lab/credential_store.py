"""将云端模型配置保存为当前 Windows 用户的本机通用凭据。"""

import ctypes
import json
import sys
from ctypes import wintypes


_GENERIC = 1  # CRED_TYPE_GENERIC
_LOCAL_MACHINE = 2  # CRED_PERSIST_LOCAL_MACHINE
_NOT_FOUND = 1168  # ERROR_NOT_FOUND
_MAX_BLOB = 5 * 512  # CRED_MAX_CREDENTIAL_BLOB_SIZE
_INVALID = "本机保存的模型配置无效，请重新配置。"
_FAILURE = "无法访问 Windows 凭据管理器，请检查当前用户的凭据设置。"


class _Credential(ctypes.Structure):
    """wincred.h 的 CREDENTIALW，保留原生指针对齐。"""

    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


def _validate(model, key) -> None:
    if not all(isinstance(value, str) and value.strip() and value.isprintable()
               for value in (model, key)):
        raise ValueError(_INVALID)


def _call(function, *args, missing_ok=False) -> bool:
    try:
        if function(*args):
            return True
        if missing_ok and ctypes.get_last_error() == _NOT_FOUND:
            return False
    except (OSError, ctypes.ArgumentError, ValueError):
        pass
    raise ValueError(_FAILURE)


class WindowsCredentialStore:
    _namespace = "LibraryOfBabel"

    def __init__(self) -> None:
        api = ctypes.WinDLL("advapi32.dll", use_last_error=True)
        pointer = ctypes.POINTER(_Credential)
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(pointer)]
        api.CredReadW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        api.CredWriteW.argtypes = [pointer, wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        self._api = api

    def _target(self, provider: str) -> str:
        if not isinstance(provider, str) or provider not in ("openai", "deepseek"):
            raise ValueError("请选择 OpenAI 或 DeepSeek。")
        return f"{self._namespace}/{provider}"

    def read(self, provider: str) -> tuple[str, str] | None:
        result = ctypes.POINTER(_Credential)()
        if not _call(self._api.CredReadW, self._target(provider), _GENERIC, 0,
                     ctypes.byref(result), missing_ok=True):
            return None
        try:
            credential = result.contents
            size = credential.CredentialBlobSize
            if not credential.CredentialBlob or not 0 < size <= _MAX_BLOB:
                raise ValueError(_INVALID)
            raw = ctypes.string_at(credential.CredentialBlob, size)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or set(data) != {"model", "key"}:
                raise ValueError(_INVALID)
            _validate(data["model"], data["key"])
            return data["model"], data["key"]
        except (ValueError, RecursionError, OSError):
            raise ValueError(_INVALID) from None
        finally:
            try:
                self._api.CredFree(result)
            except (OSError, ctypes.ArgumentError, ValueError):
                raise ValueError(_FAILURE) from None

    def write(self, provider: str, model: str, key: str) -> None:
        target = self._target(provider)
        _validate(model, key)
        raw = json.dumps({"model": model, "key": key}, ensure_ascii=False).encode("utf-8")
        if len(raw) > _MAX_BLOB:
            raise ValueError("模型配置超出 Windows 凭据的容量限制。")
        blob = ctypes.create_string_buffer(raw)
        credential = _Credential(Type=_GENERIC, TargetName=target, UserName=provider,
                                 CredentialBlobSize=len(raw), CredentialBlob=ctypes.addressof(blob),
                                 Persist=_LOCAL_MACHINE)
        _call(self._api.CredWriteW, ctypes.byref(credential), 0)

    def delete(self, provider: str) -> None:
        _call(self._api.CredDeleteW, self._target(provider), _GENERIC, 0, missing_ok=True)


def windows_store() -> WindowsCredentialStore | None:
    if sys.platform != "win32":
        return None
    try:
        return WindowsCredentialStore()
    except (AttributeError, OSError):
        return None
