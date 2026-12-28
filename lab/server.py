"""本机单人实验服务。只公开固定的页面文件和资料库接口。"""

import json
import re
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from .chat import backends
from .history import archive, as_of, timeline
from .importer import check_upload_size
from .library import Library
from .newsroom import Newsroom, today
from .workspace import Workspace

WEB = Path(__file__).with_name("workspace_static")
UPLOAD_PATHS = {"/api/import", "/api/knowledge/import"}
ASSETS = {
    "/": ("index.html", "text/html"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
    "/cover.png": ("cover.png", "image/png"),
}


class Server(ThreadingHTTPServer):
    """每个进程持有一份临时资料库。"""

    request_queue_size = 32

    def __init__(self, port: int, library: Library, folder: Path | None = None) -> None:
        self.library = library
        self.archive = archive(library.client)
        root = folder or WEB.parent.parent / ".newsroom"
        self.news = Newsroom(root, library.client)
        self.news.cache.providers = self.archive.providers = library.providers
        self.workspace = Workspace(root, library, self.news)
        self.lock = Lock()
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    """要求请求来自本地页面，并避免将问题或文件名写入访问日志。"""

    server: Server
    timeout = 30

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _local(self) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_port
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return False
        if self.headers.get("Origin", f"http://{host}") != f"http://{host}":
            return False
        return self.headers.get("Sec-Fetch-Site", "none") in {"same-origin", "none"}

    def _reply(self, data: bytes, kind: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind if kind.startswith("image/") else kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; frame-ancestors 'none'; "
                         "base-uri 'none'; object-src 'none'; form-action 'self'")
        try:
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # Navigation can close a long research request after its result committed.
            self.close_connection = True

    def _json(self, value: dict, status: int = 200) -> None:
        self._reply(json.dumps(value, ensure_ascii=False).encode(), "application/json", status)

    def do_GET(self) -> None:
        """读取页面及模型状态。"""
        if not self._local():
            return self._json({"error": "仅允许从本机打开。"}, 403)
        uri = urlsplit(self.path)
        path = uri.path
        if re.fullmatch(r"/assets/[A-Za-z0-9_-]+\.(js|css)", path):
            asset = WEB / path[1:]
            if asset.is_file():
                return self._reply(asset.read_bytes(),
                                   "text/javascript" if path.endswith(".js") else "text/css")
        if path in ASSETS:
            filename, kind = ASSETS[path]
            if not (WEB / filename).exists():
                return self._json({"error": "缺少前端，请先在 frontend 目录执行 npm run build。"}, 503)
            return self._reply((WEB / filename).read_bytes(), kind)
        if path in {"/api/knowledge", "/api/knowledge/item", "/api/knowledge/history", "/api/knowledge/search", "/api/knowledge/topics", "/api/knowledge/stream", "/api/knowledge/trace", "/api/knowledge/qa", "/api/knowledge/synthesis", "/api/knowledge/tracking", "/api/knowledge/topic", "/api/knowledge/concepts", "/api/runtime"} and self.headers.get("X-Lab") == "1":
            try:
                self._json(self.server.workspace.get(path, parse_qs(uri.query, keep_blank_values=True)))
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
            return
        if path == "/api/desk" and self.headers.get("X-Lab") == "1":
            day = parse_qs(uri.query).get("day", [today()])[0]
            try:
                self._json(self.server.news.view(day))
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
            return
        if path == "/api/library" and self.headers.get("X-Lab") == "1":
            lib = self.server.library
            embedder, local_models = lib.client.models()
            generators = backends(lib.client.port, local_models, lib.providers)
            with self.server.lock:
                self._json({"documents": lib.catalog(), "embedder": embedder, "timeline": timeline(),
                            "generators": list(generators),
                            "cloud": [k for k, v in generators.items() if v.cloud],
                            "credentialStorage": lib.providers.storage_status(),
                            "pdf": find_spec("pypdf") is not None})
            return
        self._json({"error": "没有此入口。"}, 404)

    def do_POST(self) -> None:
        """导入、移除或执行一次检索。"""
        if not self._local() or self.headers.get("X-Lab") != "1":
            return self._json({"error": "仅允许来自本机页面的请求。"}, 403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            path = urlsplit(self.path)
            args = parse_qs(path.query)
            if path.path in UPLOAD_PATHS:
                name = args.get("name", [""])[0].strip()
                if not name or len(name) > 180 or re.search(r"[\\/\x00-\x1f]", name):
                    raise ValueError("文件名无效。")
                check_upload_size(name, size)
            else:
                maximum = 650_000 if path.path in {"/api/knowledge/note", "/api/knowledge/update"} else 65536
                if not 0 < size <= maximum:
                    raise ValueError(f"请求正文须非空且不超过 {maximum} 字节。")
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("没有收到完整的文件。")
            with self.server.lock if path.path in {"/api/query", "/api/import", "/api/remove"} else nullcontext():
                result = self._dispatch(path.path, args, body)
            self._json(result)
        except (ValueError, RecursionError) as exc:
            self._json({"error": str(exc)}, 400)

    def _dispatch(self, path: str, args: dict, body: bytes) -> dict:
        lib = self.server.library
        if path in UPLOAD_PATHS:
            name = args["name"][0].strip()
            space = args.get("space", ["默认空间"])[0] if path == "/api/knowledge/import" else None
            return self.server.workspace.upload(name, body, space)
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError("请求格式无效。")
        if path == "/api/provider":
            return lib.providers.configure(data)
        if path.startswith(("/api/knowledge/", "/api/runtime/")) or path in {"/api/sync", "/api/investigate"}:
            return self.server.workspace.post(path, data)
        if path == "/api/remove" and isinstance(data.get("id"), str):
            lib.remove(data["id"])
            return {"documents": lib.catalog()}
        if path == "/api/query":
            if data.get("knowledge") is True:
                return self.server.workspace.post(path, data)
            if "newsDay" in data:
                return self.server.news.ask(data)
            if "cutoff" in data:
                return as_of(self.server.archive, data["cutoff"], data.get("query"),
                             data.get("method", "hybrid"), data.get("limit", 3),
                             data.get("generator", ""))
            return lib.search(data.get("query"), data.get("keys"), data.get("method", "hybrid"),
                              data.get("limit", 3), data.get("generator", ""))
        return self.server.news.mutate(path, data)
