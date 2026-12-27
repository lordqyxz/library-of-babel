"""兼容 Chat Completions 的本机、OpenAI 和 DeepSeek 客户端。"""

import json
import os
import re
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address
from threading import Lock
from urllib.parse import urlsplit

_CLOUD = {
    "openai": ("OpenAI", "api.openai.com", "/v1"),
    "deepseek": ("DeepSeek", "api.deepseek.com", ""),
}


class ChatError(RuntimeError):
    """可直接展示给使用者的错误，不包含请求、凭据或上游响应正文。"""


def _local_endpoint(base: str) -> tuple[str, str, int, str]:
    """只接受回环地址。将 localhost 固定到回环 IP，避免通过 DNS 或代理转发。"""
    url = urlsplit(base)
    host = url.hostname
    if (url.scheme not in ("http", "https") or not host or url.username is not None
            or url.query or url.fragment or "%" in host or not base.isascii()
            or not base.isprintable() or " " in base or url.port == 0):
        raise ValueError("本地模型地址无效")
    address = ip_address("127.0.0.1" if host == "localhost" else host)
    if not address.is_loopback:
        raise ValueError("本地模型地址必须为回环地址")
    port = url.port or (443 if url.scheme == "https" else 80)
    return url.scheme, str(address), port, url.path.rstrip("/")


@dataclass(frozen=True)
class ChatBackend:
    """只对外展示模型名和运行位置。"""

    model: str
    cloud: bool
    _base: str = field(default="", repr=False)
    _key: str = field(default="", repr=False)
    _provider: str = "openai"

    def complete(self, system: str, user: str) -> str:
        """发送一次非流式请求，不跟随重定向。"""
        if self.cloud:
            if self._provider not in _CLOUD or not self._key:
                raise ChatError("请检查云端服务及对应的 API 密钥。")
            _, host, path = _CLOUD[self._provider]
            scheme, port = "https", 443
        else:
            scheme, host, port, path = _local_endpoint(self._base)
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        request = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        body = json.dumps(request).encode()
        connection_type = HTTPSConnection if scheme == "https" else HTTPConnection
        connection = connection_type(host, port, timeout=150)
        try:
            connection.request("POST", path + "/chat/completions", body, headers)
            response = connection.getresponse()
            if response.status != 200:
                raise ChatError(f"生成模型请求失败（HTTP {response.status}），请检查模型和服务配置。")
            data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ChatError("生成模型返回的内容过长，请缩小提问范围。")
            content = json.loads(data)["choices"][0]["message"]["content"]
            if (not isinstance(content, str) or not content.strip()
                    or (self._key and self._key in content)):
                raise ChatError("生成模型没有返回有效的回答。")
            return content.strip()
        except TimeoutError:
            raise ChatError("生成模型响应超时，请稍后重试。") from None
        except (OSError, HTTPException):
            raise ChatError("无法连接生成模型，请检查模型服务和网络。") from None
        except (ValueError, IndexError, KeyError, TypeError, RecursionError):
            raise ChatError("生成模型返回的回答格式异常。") from None
        finally:
            connection.close()


def _contains_key(model: str, keys) -> bool:
    return any(key and key in model for key in keys)


def _cloud_model(provider: str, model: str, key: str, other_keys=()) -> ChatBackend:
    if (not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", model)
            or model.lower().startswith("sk-") or (isinstance(key, str) and key and key in model)
            or _contains_key(model, other_keys)):
        raise ValueError("请检查模型名称。请勿把密钥填入模型名。")
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,1024}", key):
        raise ValueError("请填写所选服务的 API 密钥，不要包含空格或换行。")
    if provider == "deepseek" and key.startswith(("sk-proj-", "sk-svcacct-")):
        raise ValueError("这看起来是 OpenAI 项目密钥，请切换到 OpenAI 或改用 DeepSeek 密钥。")
    return ChatBackend(model, True, _key=key, _provider=provider)


class RuntimeProviders:
    """临时配置仅在进程内生效。仅正式启动的服务显式接入系统凭据库。"""

    def __init__(self, store=None) -> None:
        self._lock = Lock()
        self._store = store
        self._models: dict[str, ChatBackend] = {}
        self._saved: dict[str, ChatBackend] = {}
        self._unreadable: set[str] = set()
        if store is not None:
            self._restore(_CLOUD)

    def _known_keys(self) -> set[str]:
        # 调用方持锁或正在初始化。临时覆盖不会移除原先保存的密钥。
        keys = {os.getenv(name, "").strip() for name in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "LOCAL_API_KEY")}
        keys.update(b._key for b in (*self._models.values(), *self._saved.values()))
        return keys

    def _model_snapshot(self):
        with self._lock:
            return self._models.copy(), self._known_keys()

    def _validated(self, provider, model, key):
        backend = _cloud_model(provider, model, key, self._known_keys())
        if len(backend._key) < 12:
            raise ValueError("请检查 API 密钥是否完整。")
        return backend

    def _restore(self, providers):
        pending = {}
        keys = set()
        for provider in providers:
            self._saved.pop(provider, None)
            self._unreadable.discard(provider)
            try:
                saved = self._store.read(provider)
                if saved is not None:
                    model, key = saved
                    if isinstance(key, str) and len(key) >= 12:
                        keys.add(key)
                    pending[provider] = self._validated(provider, model, key)
            except (OSError, TypeError, ValueError):
                self._unreadable.add(provider)
        # 启动时先读完两个服务，再检查型号，避免依赖恢复顺序。
        for provider, backend in pending.items():
            if _contains_key(backend.model, keys):
                self._unreadable.add(provider)
            else:
                self._models[provider] = self._saved[provider] = backend

    def storage_status(self):
        with self._lock:
            return {"available": self._store is not None, "saved": sorted(self._saved),
                    "unreadable": sorted(self._unreadable),
                    "temporary": sorted(p for p, b in self._models.items() if self._saved.get(p) is not b)}

    def _persist(self, provider, backend):
        if self._store is None:
            raise ValueError("此服务无法使用 Windows 凭据管理器，可改为仅本次使用。")
        try:
            self._store.write(provider, backend.model, backend._key)
        except (ValueError, OSError):
            raise ValueError("未能写入 Windows 凭据管理器，当前配置未变。") from None
        self._saved[provider] = backend
        self._unreadable.discard(provider)

    def switch(self, provider, expected, model):
        with self._lock:
            if self._models.get(provider) is not expected:
                raise ValueError("临时配置不存在或已变化，请重新配置。")
            replacement = self._validated(provider, model, expected._key)
            if self._saved.get(provider) is expected:
                # Do not restore a key that was removed or replaced by a different instance.
                try:
                    current = self._store.read(provider)
                except (ValueError, OSError):
                    raise ValueError("无法核对已保存的配置，请重新配置。") from None
                if current != (expected.model, expected._key):
                    raise ValueError("已保存的配置发生变化，请重新配置。")
                self._persist(provider, replacement)
            self._models[provider] = replacement
            return replacement

    def configure(self, data: dict) -> dict:
        provider = data.get("provider")
        if not isinstance(provider, str) or provider not in _CLOUD:
            raise ValueError("请选择 OpenAI 或 DeepSeek。")
        with self._lock:
            if data.get("clear") is True:
                if set(data) - {"provider", "clear", "forget"} or type(data.get("forget", False)) is not bool:
                    raise ValueError("请检查要清除的服务。")
                if data.get("forget"):
                    if self._store is None:
                        raise ValueError("此服务无法删除已保存的配置。")
                    try:
                        self._store.delete(provider)
                    except (ValueError, OSError):
                        raise ValueError("未能删除已保存的配置，请重试。") from None
                    self._saved.pop(provider, None)
                    self._unreadable.discard(provider)
                self._models.pop(provider, None)
                if not data.get("forget") and self._store is not None:
                    self._restore((provider,))
                return {"ok": True}
            if (set(data) - {"remember"} != {"provider", "key", "model"}
                    or type(data.get("remember", False)) is not bool):
                raise ValueError("请检查服务、模型名和密钥。")
            backend = self._validated(provider, data["model"], data["key"])
            if data.get("remember"):
                self._persist(provider, backend)
            self._models[provider] = backend
            return {"name": _CLOUD[provider][0] + " · " + backend.model}

    def snapshot(self) -> dict[str, ChatBackend]:
        with self._lock:
            return self._models.copy()


def backends(ollama_port: int, local_models: list[str],
             runtime: RuntimeProviders | None = None) -> dict[str, ChatBackend]:
    """按来源注册模型。错误或不完整的可选配置不会禁用其他模型。"""
    result = {}
    local_key = os.getenv("LOCAL_API_KEY", "").strip()
    cloud_keys = {p: os.getenv(p.upper() + "_API_KEY", "").strip() for p in _CLOUD}
    temporary, secrets = runtime._model_snapshot() if runtime else ({}, set())
    secrets.update((local_key, *cloud_keys.values()))

    def valid_model(name: str) -> bool:
        return (isinstance(name, str) and bool(name.strip()) and name.isprintable()
                and not _contains_key(name, secrets) and not name.lower().startswith("sk-"))

    def valid_key(key: str) -> bool:
        return key.isascii() and key.isprintable() and " " not in key

    if type(ollama_port) is int and 1 <= ollama_port <= 65535:
        for name in local_models:
            if valid_model(name) and "cloud" not in name.lower():
                result["本机 · " + name] = ChatBackend(
                    name, False, f"http://127.0.0.1:{ollama_port}/v1",
                )

    local_model = os.getenv("LOCAL_MODEL", "").strip()
    if (valid_model(local_model) and not local_model.lower().endswith((":cloud", "-cloud"))
            and valid_key(local_key)):
        base = os.getenv("LOCAL_BASE_URL", "http://127.0.0.1:1234/v1").strip()
        try:
            _local_endpoint(base)
        except ValueError:
            pass
        else:
            result["本机兼容接口 · " + local_model] = ChatBackend(local_model, False, base, local_key)

    for provider, (label, _, _) in _CLOUD.items():
        backend = temporary.get(provider)
        if not backend:
            name = os.getenv(provider.upper() + "_MODEL", "").strip()
            try:
                backend = _cloud_model(provider, name, cloud_keys[provider])
            except ValueError:
                continue
        if valid_model(backend.model):
            result[label + " · " + backend.model] = backend
    return result
