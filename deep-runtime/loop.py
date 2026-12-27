"""One Deep Agents run. Only the parent process can reach a model or data source.

From the repository root, install and check this optional runtime with
    uv venv --python 3.13 tmp/deep-venv
    uv pip sync --python tmp/deep-venv/Scripts/python.exe --require-hashes --only-binary :all: deep-runtime/requirements.lock
    tmp/deep-venv/Scripts/python.exe -I -B deep-runtime/test_loop.py
"""

import contextlib
import json
import logging
import os
import re
import sys
import threading


MAX_LINE = 4 * 1024 * 1024
INTERNAL = {"ls", "glob", "grep", "read_file", "write_file", "edit_file", "delete", "task", "write_todos"}
QUERY = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
    "additionalProperties": False,
}


def require(condition):
    if not condition:
        raise ValueError("invalid host protocol")


class Host:
    """Share one request/reply pipe and budget across all SDK worker threads."""

    def __init__(self, source, sink):
        self.source, self.sink = source, sink
        self.lock = threading.Lock()
        self.failed = False
        start = self.read("start")
        self.task, self.system, self.remaining = start["task"], start["system"], start["maxCalls"]
        require(isinstance(self.task, str) and self.task.strip() and isinstance(self.system, str))
        require(type(self.remaining) is int and self.remaining > 0)
        require(isinstance(start["tools"], list))
        self.tools = {}
        for spec in start["tools"]:
            name = spec["name"]
            require(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name))
            require(name not in self.tools and name not in INTERNAL and name != "execute")
            require(isinstance(spec["description"], str) and spec["parameters"] == QUERY)
            self.tools[name] = spec

    def read(self, kind):
        line = self.source.readline(MAX_LINE + 2)
        require(line.endswith(b"\n"))
        data = line.removesuffix(b"\n").removesuffix(b"\r")
        require(len(data) <= MAX_LINE)
        record = json.loads(data.decode("utf-8"))
        require(record["type"] == kind)
        return record

    def send(self, record):
        require(not self.failed)
        data = json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        require(len(data) <= MAX_LINE)
        self.sink.write(data + b"\n")
        self.sink.flush()

    def exchange(self, record):
        with self.lock:
            try:
                is_model = record["type"] == "model"
                if is_model:
                    require(self.remaining > 0)
                    self.remaining -= 1
                self.send(record)
                reply = self.read("reply" if is_model else "observation")
                require(isinstance(reply["text"], str))
                if is_model:
                    self.check_calls(reply["calls"], record["tools"])
                return reply
            except Exception:
                # The SDK can catch exceptions from a subagent or summarizer.
                # A broken protocol must still end the entire run.
                self.failed = True
                raise

    def check_calls(self, calls, tools):
        require(isinstance(calls, list) and (not calls or self.remaining > 0))
        visible = {tool["name"] for tool in tools}
        ids = set()
        for call in calls:
            name, cid, args = call["name"], call["id"], call["arguments"]
            require(name in visible and isinstance(cid, str) and cid and cid not in ids)
            ids.add(cid)
            require(isinstance(args, dict))
            if name in self.tools:
                require(set(args) == {"query"} and isinstance(args["query"], str))


def run(host):
    from deepagents import create_deep_agent
    from deepagents.backends import StateBackend
    from langchain.agents.middleware import TodoListMiddleware
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.tools import StructuredTool
    from langchain_core.utils.function_calling import convert_to_openai_tool

    class HostModel(BaseChatModel):
        @property
        def _llm_type(self):
            return "shiyepipe"

        def bind_tools(self, tools, **kwargs):
            # Bind per request. The default child agent has a different tool set.
            schemas = [convert_to_openai_tool(tool)["function"] for tool in tools]
            require(all(t["name"] in INTERNAL or t["name"] in host.tools for t in schemas))
            return self.bind(tools=schemas)

        def _generate(self, messages, stop=None, run_manager=None, *, tools=(), **kwargs):
            system, history = [], []
            for msg in messages:
                text = str(msg.text)
                if isinstance(msg, SystemMessage):
                    system.append(text)
                elif isinstance(msg, HumanMessage):
                    history.append({"role": "user", "text": text})
                elif isinstance(msg, AIMessage):
                    calls = [{"id": c["id"], "name": c["name"], "arguments": c["args"]} for c in msg.tool_calls]
                    history.append({"role": "assistant", "text": text, "calls": calls})
                elif isinstance(msg, ToolMessage):
                    history.append({"role": "tool", "text": text, "callId": msg.tool_call_id})
                else:
                    raise ValueError("unsupported message")
            reply = host.exchange({"type": "model", "system": "\n\n".join(system), "messages": history, "tools": tools})
            calls = [{"id": c["id"], "name": c["name"], "args": c["arguments"]} for c in reply["calls"]]
            answer = AIMessage(content=reply["text"], tool_calls=calls)
            return ChatResult(generations=[ChatGeneration(message=answer)])

    def external(spec):
        def invoke(query: str) -> str:
            return host.exchange({"type": "tool", "name": spec["name"], "query": query})["text"]

        return StructuredTool(name=spec["name"], description=spec["description"], args_schema=QUERY, func=invoke)

    agent = create_deep_agent(
        model=HostModel(cache=False),
        tools=[external(spec) for spec in host.tools.values()],
        system_prompt=host.system,
        backend=StateBackend(),
        middleware=[TodoListMiddleware()],
    )
    result = agent.invoke(
        {"messages": [HumanMessage(content=host.task)]},
        config={"recursion_limit": 20 * host.remaining + 20, "max_concurrency": 4},
    )
    last = result["messages"][-1]
    require(isinstance(last, AIMessage) and not last.tool_calls and not last.invalid_tool_calls)
    host.send({"type": "done", "text": str(last.text)})


def deny_external_io(event, args):
    if event in {
        "socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind",
        "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile",
    }:
        raise PermissionError("host-only operation")


if __name__ == "__main__":
    pipe = sys.stdout.buffer
    try:
        # Keep SDK diagnostics, trace configuration and provider credentials out
        # of the bridge even if it is accidentally launched from an ordinary shell.
        for key in list(os.environ):
            if key.upper() not in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP"}:
                del os.environ[key]
        sys.addaudithook(deny_external_io)
        logging.disable()
        with contextlib.redirect_stdout(None), contextlib.redirect_stderr(None):
            run(Host(sys.stdin.buffer, pipe))
    except Exception:
        with contextlib.suppress(OSError):
            pipe.write(b'{"type":"error"}\n')
            pipe.flush()
        sys.exit(1)
