"""Open-ended, native tool-call loops. The host owns the transport and permissions."""

from collections import Counter
import json
import re
from pathlib import Path
import shutil
import time

from .agent_loop import _ROOT, _encode, _process
from .chat import ChatError
from .semantic_transport import _responses


def tool(name, description):
    return dict(
        name=name,
        description=description,
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    )


def request_body(model, system, messages, tools):
    """Translate the SDK's actual transcript, including concurrent calls and observations."""
    inputs = []
    for m in messages:
        role, text = m["role"], m["text"]
        if role == "tool":
            inputs.append(dict(type="function_call_output", call_id=m["callId"], output=text))
        elif role in ("user", "assistant"):
            if text:
                inputs.append(dict(role=role, content=text))
            for call in m.get("calls", []):
                inputs.append(
                    dict(
                        type="function_call",
                        call_id=call["id"],
                        name=call["name"],
                        arguments=json.dumps(call["arguments"], ensure_ascii=False),
                    )
                )
        else:
            raise ValueError("不支持的会话角色。")
    schemas = [
        dict(
            type="function",
            name=t["name"],
            description=t.get("description", ""),
            parameters=t["parameters"],
            strict=False,
        )
        for t in tools
    ]
    return dict(model=model, store=False, input=inputs, instructions=system, tools=schemas)


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def infer(backend, system, messages, tools):
    request = request_body(backend.model, system, messages, tools)
    result = _responses(backend, request)
    if (
        result.get("model")
        and result["model"] != backend.model
        and not re.fullmatch(re.escape(backend.model) + r"-\d{4}-\d{2}-\d{2}", str(result["model"]))
    ):
        raise ChatError("返回模型与所选模型不一致。")
    try:
        calls, text = [], []
        for part in result["output"]:
            if part["type"] == "reasoning":
                continue
            if part["type"] == "function_call":
                args = json.loads(part["arguments"], object_pairs_hook=_unique_keys)
                if (
                    not isinstance(args, dict)
                    or not isinstance(part["call_id"], str)
                    or not part["call_id"].strip()
                    or not isinstance(part["name"], str)
                ):
                    raise ValueError
                calls.append(dict(id=part["call_id"], name=part["name"], arguments=args))
            elif part["type"] == "message" and part["role"] == "assistant":
                for chunk in part["content"]:
                    if chunk["type"] != "output_text" or not isinstance(chunk["text"], str):
                        raise ValueError
                    text.append(chunk["text"])
            else:
                raise ValueError
        reply = dict(text="\n".join(text).strip(), calls=calls)
        if (
            backend._key in json.dumps(reply, ensure_ascii=False)
            or not (calls or reply["text"])
            or len({c["id"] for c in calls}) != len(calls)
        ):
            raise ValueError
        usage = result.get("usage") or {}
        return reply, dict(
            input=usage.get("input_tokens"),
            output=usage.get("output_tokens"),
            cached=(usage.get("input_tokens_details") or {}).get("cached_tokens"),
            model=result.get("model", backend.model),
        )
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ChatError("模型返回的工具请求无法解析。") from None


def command(engine, deep_python=None):
    if engine in ("pi", "dsh"):
        node = shutil.which("node")
        if not node:
            raise ValueError("未安装 Node.js")
        return [node, str(_ROOT / f"{engine}-runtime" / "open.mjs")]
    if engine == "deep" and deep_python and Path(deep_python).is_file():
        return [
            str(Path(deep_python).resolve()),
            "-I",
            "-B",
            "-X",
            "utf8",
            str(_ROOT / "deep-runtime" / "loop.py"),
        ]
    raise ValueError("未知内核或未安装依赖。")


def run(
    engine, task, system, tools, model, execute, *, max_calls=18, max_tools=64, log=None, deep_python=None,
    finish_when=None,
):
    """Let each runtime request its own next turn. No prescribed plan or automatic retry."""
    names = {t["name"] for t in tools}
    if (
        not task
        or not tools
        or len(names) != len(tools)
        or type(max_calls) is not int
        or type(max_tools) is not int
        or not 1 <= max_calls <= 64
        or not 1 <= max_tools <= 256
    ):
        raise ValueError("研究范围无效。")
    log = log or (lambda e: None)
    pending = {}
    final = None
    rounds = operations = 0

    def decide(context):
        nonlocal rounds, final
        if rounds >= max_calls:
            raise RuntimeError("达到本次模型调用上限。")
        rounds += 1
        start = time.perf_counter()
        reply, usage = model(context["system"], context["messages"], context["tools"])
        calls = reply["calls"]
        log(
            dict(
                event="model",
                number=rounds,
                elapsed=round(time.perf_counter() - start, 3),
                actions=[c["name"] for c in calls],
                messages=len(context["messages"]),
                systemChars=len(context["system"]),
                available=[t["name"] for t in context["tools"]],
                **usage,
            )
        )
        if len({c["id"] for c in calls}) != len(calls):
            raise ValueError("工具请求编号重复。")
        if calls and rounds == max_calls:
            raise RuntimeError("达到本次模型调用上限。")
        # Deep Agents can interleave concurrent child transcripts. A new decision
        # invalidates unused permissions in that conversation, not in its siblings.
        stream = (context["system"], context["messages"][0]["text"]) if engine == "deep" else None
        pending[stream] = choices = Counter()
        final = None if calls else reply["text"]
        for call in calls:
            args = call["arguments"]
            if call["name"] in names and set(args) == {"query"} and isinstance(args["query"], str):
                choices[(call["name"], args["query"])] += 1
        return reply

    def operation(name, query):
        nonlocal operations
        key = (name, query)
        choices = next((p for p in pending.values() if p[key] > 0), None)
        if name not in names or choices is None:
            raise ValueError("工具调用未由本轮模型授权。")
        choices[key] -= 1
        if operations >= max_tools:
            raise RuntimeError("达到本次工具调用上限。")
        operations += 1
        start = time.perf_counter()
        result = execute(name, query)
        if not isinstance(result, str):
            raise ValueError("工具返回格式错误。")
        log(
            dict(
                event="tool",
                name=name,
                query=query,
                elapsed=round(time.perf_counter() - start, 3),
                observation=result,
            )
        )
        return result

    if engine == "native":
        messages = [dict(role="user", text=task)]
        closing_instruction = (
            "\n本次研究已到检索上限。仅根据已执行工具的结果总结已查实内容和未知之处。"
            "未执行的请求不能作为证据。不要再请求工具。"
        )
        def limit_reached():
            return operations >= max_tools or (finish_when is not None and finish_when())

        while True:
            closing = rounds == max_calls - 1 or limit_reached()
            reply = decide(dict(
                system=system + closing_instruction if closing else system,
                messages=messages,
                tools=[] if closing else tools,
            ))
            if closing and reply["calls"]:
                raise RuntimeError("达到本次工具调用上限。")
            if not reply["calls"]:
                return reply["text"]
            messages.append(dict(role="assistant", **reply))
            for call in reply["calls"]:
                args = call["arguments"]
                if (
                    call["name"] not in names
                    or set(args) != {"query"}
                    or not isinstance(args["query"], str)
                ):
                    result = "工具名或参数无效。"
                elif limit_reached():
                    result = "已达到检索上限，此请求未执行，不能作为证据。"
                else:
                    result = operation(call["name"], args["query"])
                messages.append(dict(role="tool", callId=call["id"], text=result))
    with _process(command(engine, deep_python)) as channel:
        channel.send(_encode(dict(type="start", task=task, system=system, tools=tools, maxCalls=max_calls)))
        while True:
            msg = channel.receive()
            kind = msg.get("type")
            if kind == "model":
                reply = decide(msg)
                channel.send(_encode(dict(type="reply", **reply)))
            elif kind == "tool":
                text = operation(msg["name"], msg["query"])
                channel.send(_encode(dict(type="observation", text=text)))
            elif kind == "done" and msg["text"] == final and final and final.strip():
                channel.finish()
                return msg["text"]
            else:
                raise RuntimeError("研究内核返回意外结果。")
