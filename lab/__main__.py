"""运行 python -m lab，按 Ctrl+C 退出。"""

import argparse
import os
import shutil
import subprocess
import time
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import APP_NAME
from .credential_store import windows_store
from .library import Library
from .ollama import Ollama
from .server import Server


@contextmanager
def local_engine(models: Path | None, port: int) -> Iterator[Ollama]:
    """可选启动独立的离线 Ollama，退出时只结束由本程序创建的进程。"""
    client = Ollama(port)
    exe = shutil.which("ollama")
    if not models or not models.is_dir() or not exe or any(client.models()):
        yield client
        return
    env = dict(os.environ, OLLAMA_MODELS=str(models.resolve()),
               OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_NO_CLOUD="1",
               OLLAMA_NOPRUNE="1", OLLAMA_KEEP_ALIVE="2m")
    for credential in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "LOCAL_API_KEY"):
        env.pop(credential, None)
    process = subprocess.Popen([exe, "serve"], env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    try:
        for _ in range(24):
            if process.poll() is not None or any(client.models()):
                break
            time.sleep(0.25)
        if process.poll() is not None:
            print("未能启动独立 Ollama 服务，仍可使用 BM25。", flush=True)
        yield client
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main() -> None:
    """启动本地工作台。"""
    parser = argparse.ArgumentParser(description=f"{APP_NAME}  个人知识工作台")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--models", type=Path, help="用已有模型目录启动离线 Ollama")
    parser.add_argument("--ollama-port", type=int, help="默认 11434，独立启动时 11435")
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = parser.parse_args()
    port = args.ollama_port or (11435 if args.models else 11434)
    with local_engine(args.models, port) as engine:
        with Server(args.port, Library(engine, credential_store=windows_store())) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            print(f"{APP_NAME}   {url}   按 Ctrl+C 退出。知识库保存在本机。", flush=True)
            if args.open:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()

