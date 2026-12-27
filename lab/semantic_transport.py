"""Optional Responses transport for OpenAI GPT-6 backends."""

import json
from http.client import HTTPException, HTTPSConnection

from .chat import ChatBackend, ChatError
from . import kernel

_LIMIT = 2_000_000


class TemporaryModelError(ChatError):
    """No usable reply arrived. Never replay a tool as part of recovery."""



def complete(backend, system, user):
    """Route through the selected kernel using the existing transport."""
    return kernel.complete(system, user, lambda s, u: _native_complete(backend, s, u))


def _native_complete(backend, system, user):
    """Use Responses for OpenAI GPT-6; leave all other backends unchanged."""
    if not (isinstance(backend, ChatBackend) and backend.cloud
            and backend._provider == "openai" and isinstance(backend.model, str)
            and backend.model.startswith("gpt-6")):
        return backend.complete(system, user)
    if not isinstance(backend._key, str) or not backend._key:
        raise ChatError("请检查云端服务及对应的 API 密钥。")
    request = {"model": backend.model, "instructions": system, "input": user, "store": False}
    result = _responses(backend, request)
    try:
        texts = []
        for entry in result["output"]:
            if not isinstance(entry, dict):
                raise ValueError
            if entry.get("type") == "reasoning":
                continue
            if entry.get("type") != "message" or entry.get("role") != "assistant" or not isinstance(entry.get("content"), list):
                raise ValueError
            for part in entry["content"]:
                if not isinstance(part, dict) or part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                    raise ValueError
                texts.append(part["text"])
        text = "\n".join(texts).strip()
        if not text or len(text) > _LIMIT or backend._key in text:
            raise ValueError
        return text
    except (ValueError, KeyError, TypeError):
        raise ChatError("生成模型返回的回答格式异常。") from None


def _responses(backend, request):
    if not isinstance(backend, ChatBackend) or not backend.cloud or backend._provider != 'openai' or not backend._key:
        raise ChatError("请使用拾页配置的 OpenAI 连接。")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + backend._key}
    connection = None
    try:
        connection = HTTPSConnection("api.openai.com", 443, timeout=150)
        connection.request("POST", "/v1/responses", json.dumps(request).encode("utf-8"), headers)
        response = connection.getresponse()
        if response.status != 200:
            failure = TemporaryModelError if 500 <= response.status < 600 else ChatError
            raise failure(f"生成模型请求失败（HTTP {response.status}），请检查模型和服务配置。")
        data = response.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ChatError("生成模型返回的内容过长，请缩小提问范围。")
        result = json.loads(data)
        if not isinstance(result, dict) or result.get("status") != "completed" or not isinstance(result.get("output"), list):
            raise ValueError
        return result
    except TimeoutError:
        raise TemporaryModelError("生成模型响应超时，请稍后重试。") from None
    except (OSError, HTTPException):
        raise TemporaryModelError("无法连接生成模型，请检查模型服务和网络。") from None
    except (ValueError, IndexError, KeyError, TypeError, RecursionError, UnicodeError):
        raise ChatError("生成模型返回的回答格式异常。") from None
    finally:
        if connection is not None:
            connection.close()
