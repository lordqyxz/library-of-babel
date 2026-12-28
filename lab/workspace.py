"""拾页的应用边界。运行器只能执行这里登记的流程，浏览器不能传入任意代码或地址。"""
import json
from pathlib import Path
from threading import Lock
from typing import Any

from .feeds import SOURCES
from .compare import compare
from .importer import read_pages
from .knowledge import KnowledgeStore
from .library import Document, Library, Passage
from .newsroom import Newsroom, today
from .ranking import split_page
from .robot_eval import CASES
from .runtime import Runtime
from .signals import analyze
from .topics import Topics
from .topic_memory import TopicMemory
from .qa_service import QAService
from .trace_service import TraceService
from .research_memory import ResearchMemory
from .active_research import ActiveResearch
from .tracking import TrackingService
from .domain_study import DomainStudy
from .paper_integrity import inspect_paper
from .concepts import Concepts, build_trace


def _space(data: dict) -> str:
    value = data.get("space", "默认空间")
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 64 or not value.isprintable():
        raise ValueError("空间名称应为 1 至 64 个可打印字符。")
    return value.strip()


class Workspace:
    """共享本地知识，按请求快照选择可用版本，始终由应用决定工作流。"""

    def __init__(self, folder: Path, library: Library, news: Newsroom) -> None:
        self.store = KnowledgeStore(folder / "knowledge.sqlite3")
        self.runtime = Runtime(folder / "runtime.sqlite3")
        self.library, self.news = library, news
        self.topics = Topics(folder / "topics.sqlite3", self.store, news)
        self.memories = TopicMemory(self.topics)
        from .semantic_topics import SemanticTopics
        self.semantic_topics = SemanticTopics(self)
        self.traces = TraceService(self, folder)
        self.qa = QAService(self, folder)
        self.research_memory = ResearchMemory(self.store)
        self.research = ActiveResearch(self)
        self.tracking = TrackingService(self)
        self.domain_study = DomainStudy(self)
        self.concepts = Concepts(folder / "concepts.sqlite3", self.store)
        self._archive_lock = Lock()
        self._retrieval_lock = Lock()
        self._cache: dict[tuple[str, int], Document] = {}
        rt = self.runtime
        rt.register("files", "文档解析", "读取 PDF、TXT 和 Markdown 的可检索文字及原始页码。", self._file)
        rt.register("capture", "新闻摘录", "从收件区提取稳定来源、发布日期和研究标签。", self._capture)
        rt.register("store", "知识入库", "校验来源、内容和版本，保存到本机知识库。", self._save, optional=False)
        rt.register("scope", "范围与版本", "读取选定的未归档资料，记录本次使用的版本号。", self._scope, optional=False)
        rt.register("retrieve", "证据检索", "按 BM25、BGE-M3 和自适应混合排名，可使用选定模型回答。",
                    self._retrieve, optional=False, access="按模型设置")
        rt.register("feeds", "订阅采集", "按订阅设置读取 RSS 与 Atom，关闭后保留已收录报道。",
                    self._sync, access="公开网络")
        rt.register("browser", "原文核查", "独立浏览器只读访问订阅来源，单次最多尝试两页。",
                    self._browse, access="公开网络")
        rt.register("curate", "研究选题", "从本机近七天的订阅中筛选重点，跳过已入库和已归档的资料。",
                    self._curate)
        rt.register("compare", "研究对照", "逐项对照所选资料的原文证据。", self._compare, access="按模型设置")
        rt.register("trace", "自动梳理", "冻结早期判断，用较晚的材料检查变化并校验两端原句。",
                    self._trace, switchable=True, access="按模型设置")
        rt.register("qa_ask", "知识库问答", "在固定资料版本中查找依据，逐项核对回答。",
                    self.qa.ask, optional=False, switchable=True, access="按模型设置")
        rt.register("active_research", "主动研究", "按问题查找公开论文和反例，核验后保存依据及研究版本。",
                    self.research.run, switchable=True, access="联网及所选模型")
        rt.register("paper_status", "核查论文", "仅用文献编号查询登记信息、撤稿与更正记录。",
                    inspect_paper, access="公开网络")
        rt.register("domain_study", "领域研究", "查阅公开文献与报道，沿原文梳理领域变化、概念与证据边界。",
                    self.domain_study.run, switchable=True, access="公开检索及 OpenAI Terra")
        rt.register("tracking", "持续追踪", "从问答提取可检验的判断，用指定的新资料复核并保留旧版。",
                    self._track, switchable=True, access="按模型设置")
        rt.register("qa_confirm", "确认回答", "检查原文版本，仅记录用户选中的结论。",
                    self.qa.confirm, optional=False)
        rt.register("qa_review", "复核回答", "按已核对的变更范围重新查证，保留原来的确认。",
                    self.qa.review, optional=False, switchable=True, access="按模型设置")

    def _trace(self, data: dict) -> dict:
        result = self.traces.run(data)
        count = len(result['baseline']['edges']) + len((result['later'] or {}).get('edges', []))
        return {**result, "_summary": f"检查 {len(result['items'])} 份资料，保留 {count} 条模型线索"}

    def catalog(self) -> dict:
        return {"items": self.store.list_items(), "archived": self.store.list_items(archived=True),
                "edges": self.store.links()}

    def _sync(self, data: dict) -> dict:
        response = self.news.sync(data.get("ids"))
        return {**response, "_summary": f"新增 {response['added']} 条，{len(response['errors'])} 个来源未更新"}

    def _browse(self, data: dict) -> dict:
        result = self.news.mutate("/api/investigate", data)
        return {**result, "_summary": (f"定位 {len(result.get('paragraphs', []))} 个候选片段"
                                      if result.get("ok") else "未能读取页面，保留原摘要")}

    @staticmethod
    def _file(data: dict) -> dict:
        pages = read_pages(data["name"], data["content"])
        return {"pages": pages, "_summary": f"提取 {len(pages)} 页有效文字"}

    def upload(self, name: str, content: bytes, space: str | None = None) -> dict:
        steps = [("files", {"name": name, "content": content})]
        if space is not None:
            steps.append(("store", {"kind": "file", "title": name, "space": space}))
            return self.runtime.run("知识库", "导入文件", steps)["result"]
        pages = self.runtime.run("临时资料", "读取文件", steps)["result"]["pages"]
        key = self.library.add(name, pages)
        return {"id": key, "documents": self.library.catalog()}

    def _curate(self, data: dict) -> dict:
        allowed = set(data["feeds"])
        desk = self.news.view(today())
        known = self.store.list_items() + self.store.list_items(archived=True)
        seen = {i["origin"] for i in known}
        urls = {i["url"] for i in known if i["url"]}
        candidates = []
        for story in desk["events"] + desk["recent"]:
            if story["topic"] != data["topic"]:
                continue
            for row in story["articles"]:
                if (row["feed"] in allowed and row["summary"]
                        and "news:" + row["id"] not in seen and row["url"] not in urls):
                    candidates.append((story["signal"]["score"], row["published"], row["id"]))
                    break
        ids = [row[2] for row in sorted(candidates, reverse=True)[:data["limit"]]]
        return {"ids": ids, "_summary": f"选出 {len(ids)} 条未收录的报道"}

    def _capture(self, data: dict) -> dict:
        previous = data.get("_previous")
        ids = previous["ids"] if previous is not None else [data["id"]]
        indexed = {a["id"]: a for a in self.news.ledger.articles()}
        rows = []
        for key in ids:
            if not isinstance(key, str) or key not in indexed:
                raise ValueError("未找到对应的原始报道。")
            article = indexed[key]
            signal = analyze(article)
            topic = article["topic"] if article["topic"] in ("物理 AI", "具身智能", "AI 前沿") else signal["field"]
            tags = ([topic] if topic != "其他" else []) + signal["tags"]
            rows.append(dict(kind="news", title=article["title"][:400],
                             tags=list(dict.fromkeys(tags)), origin="news:" + key,
                             pages=[(1, article["summary"] or article["title"])],
                             published=article["published"], url=article["url"], source=article["source"][:150]))
        return {"rows": rows, "_summary": f"提取 {len(rows)} 份带来源的摘要"}

    def _save(self, data: dict) -> dict:
        previous = data.get("_previous")
        kind = data["kind"]
        space = _space(data)
        if kind == "file":
            rows = [dict(kind="file", title=data["title"], source=data["title"], pages=previous["pages"], tags=[])]
        elif kind == "news":
            rows = previous["rows"]
        else:
            rows = [dict(kind="note", title=data.get("title"), pages=[(1, data.get("text"))],
                         tags=data.get("tags", []))]
        with self._archive_lock:
            known = self.store.list_items() + self.store.list_items(archived=True) if kind == "news" else []
            seen = {i["origin"] for i in known}
            urls = {i["url"] for i in known if i["url"]}
            if data.get("batch"):
                # 后台任务排队期间，另一任务或单条入库可能已抢先保存相同来源。
                added, skipped, failed = [], 0, 0
                for row in rows:
                    if row["origin"] in seen or (row["url"] and row["url"] in urls):
                        skipped += 1
                        continue
                    try:
                        added.append(self.store.create(space=space, **row))
                    except ValueError:
                        failed += 1
                        continue
                    seen.add(row["origin"])
                    if row["url"]:
                        urls.add(row["url"])
                return {"item": added[0] if added else None, "added": len(added),
                        "skipped": skipped, "failed": failed,
                        "_summary": f"新增 {len(added)} 份，跳过 {skipped} 份，失败 {failed} 份"}
            if kind == "news" and data.get("topic_reuse") is True:
                row = rows[0]
                existing = next((item for item in known if item["origin"] == row["origin"]
                                 or (row["url"] and item["url"] == row["url"])), None)
                if existing:
                    if existing["archived"]:
                        raise ValueError("该报道已归档，请先在知识库恢复。")
                    return {"item": self.store.get(existing["id"]), "added": 0,
                            "_summary": "关联已有资料"}
            if kind == "news" and any(r["origin"] in seen or (r["url"] and r["url"] in urls) for r in rows):
                raise ValueError("已收录同一来源的资料，请检查知识库及归档。")
            added = [self.store.create(space=space, **row) for row in rows]
        return {"item": added[0] if added else None, "added": len(added),
                "_summary": f"新增 {len(added)} 份资料" if added else "没有新的候选资料"}

    def _scope(self, data: dict) -> dict:
        keys = data.get("keys")
        if (not isinstance(keys, list) or not 1 <= len(keys) <= 100
                or not all(isinstance(k, str) for k in keys) or len(set(keys)) != len(keys)):
            raise ValueError("请选择 1 至 100 份不同的资料。")
        items = self.store.get_many(keys)
        versions = data.get("versions")
        if versions is not None and versions != {i["id"]: i["revision"] for i in items}:
            raise ValueError("资料已经更新，请刷新知识库后再提问。")
        return {"items": items, "_summary": f"锁定 {len(items)} 份资料的当前版本"}

    def _retrieve(self, data: dict) -> dict:
        # Conversations and the classic query route share the document/embedding cache.
        with self._retrieval_lock:
            return self._retrieve_scoped(data)

    def _retrieve_scoped(self, data: dict) -> dict:
        items = data["_previous"]["items"]
        lib = Library(self.library.client)
        lib.providers = self.library.providers
        lib.documents.clear()
        by_id = {i["id"]: i for i in items}
        total = 0
        for item in items:
            key = item["id"], item["revision"]
            doc = self._cache.get(key)
            if doc is None:
                parts = [
                    Passage(page["page"], n, item["title"] + "\n" + text)
                    for page in item["pages"]
                    for n, text in enumerate(split_page(page["text"]), 1)
                ]
                doc = Document(item["title"], parts)
            total += len(doc.parts)
            if total > 1200:
                raise ValueError("所选资料超过 1200 个片段，请缩小范围。")
            lib.documents[item["id"]] = doc
        # 缓存只包含本次范围，按 id 和修订号复用嵌入。
        self._cache = {(item["id"], item["revision"]): lib.documents[item["id"]] for item in items}
        answer = lib.search(data.get("query"), list(by_id), data.get("method", "hybrid"),
                            data.get("limit", 3), data.get("generator", ""))
        for hit in answer["sources"].values():
            item = by_id[hit["id"]]
            hit.update(url=item["url"], revision=item["revision"], kind=item["kind"],
                       name=f"{item['title']} · v{item['revision']}")
        return {**answer, "_summary": f"检索 {answer['total']} 个片段 · {answer['method'].upper()}"}

    def _compare(self, data: dict) -> dict:
        items = data["_previous"]["items"] if data.get("_previous") is not None else data["_demo_items"]
        result = compare(items, data["question"], data["method"],
                         data["generator"], self.library)
        return {**result, "_summary": f"完成 {len(result['pairs'])} 组资料对照"}

    def _compare_demo(self, method: str) -> dict:
        question = "机械臂抓取积木的成功率有什么变化？"
        records = (("demo-april", "四月 · 真机复测", "2026-04-01", "真机", "84"),
                   ("demo-march", "三月 · 真机基线", "2026-03-01", "真机", "76"),
                   ("demo-february", "二月 · 仿真评测", "2026-02-01", "仿真", "96"))
        items = []
        for key, title, date, environment, rate in records:
            body = f"在同一机械臂抓取积木任务中，{environment}测试 100 次，抓取成功率为 {rate}%。"
            items.append({"id": key, "kind": "note", "title": title, "revision": 1,
                          "space": "教学模拟", "source": "教学模拟", "url": "", "origin": "",
                          "published": date + "T00:00:00+08:00", "created": date + "T00:00:00+08:00",
                          "updated": date + "T00:00:00+08:00", "archived": False,
                          "tags": ["教学模拟"], "excerpt": body, "pageCount": 1,
                          "pages": [{"page": 1, "text": body}]})
        result = self.runtime.run("知识对照", "教学模拟对照", [("compare", {
            "_demo_items": items, "question": question, "method": method, "generator": ""})])["result"]
        return {"focus": items[0]["id"], "items": [{k: v for k, v in item.items() if k != "pages"}
                for item in items], "question": question, "result": result}

    def samples(self) -> dict:
        """只在用户点击后导入与离线实验相同的三个真实题名和人工转述。"""
        with self._archive_lock:
            old = {i["origin"] for i in self.store.list_items()+self.store.list_items(archived=True)}
            added = 0
            for index, tags in ((2, ["仿真", "强化学习"]), (3, ["仿真", "真机验证"]),
                                (6, ["真机验证", "强化学习"])):
                title, url, text, _ = CASES[index]
                if "sample:" + url in old:
                    continue
                self.store.create(kind="news", title=title, tags=tags, pages=[(1, text)],
                                  space="机器人研究 · 示例", source="arXiv · 摘要转述", url=url,
                                  origin="sample:" + url)
                added += 1
        return {"added": added}

    def _track(self, data):
        if data["_action"] == "start":
            return self.tracking.start(data)
        return self.tracking.review(data)

    def get(self, path: str, params: dict) -> dict:
        key = params.get("id", [""])[0]
        if path == "/api/knowledge":
            return self.catalog()
        if path == "/api/knowledge/concepts":
            return self.concepts.list()
        if path == "/api/knowledge/trace":
            return self.traces.get(params.get("focus", [""])[0])
        if path == "/api/knowledge/synthesis":
            if "studyId" in params or "scope" in params:
                from . import public_study
                if set(params) == {"studyId"} and len(params["studyId"]) == 1:
                    return public_study.history(self.domain_study, params["studyId"][0])
                if params == {"scope": ["public"]}:
                    return public_study.recent(self.domain_study)
                raise ValueError("公开研究查询参数无效。")
            if (any(len(params.get(k, [])) != 1 for k in ("threadId", "turnId"))
                    or params.get("threadId") == ["public"]):
                raise ValueError("请选择一轮问答。")
            return self.domain_study.history(params["threadId"][0], params["turnId"][0])
        if path == "/api/knowledge/tracking":
            if not params:
                return self.tracking.list()
            if any(len(params.get(k, [])) != 1 for k in ("threadId", "turnId")):
                raise ValueError("请选择一轮问答。")
            return self.tracking.get(params["threadId"][0], params["turnId"][0])
        if path == "/api/knowledge/qa":
            result = self.research_memory.attach(self.qa.get(params))
            if 'threads' in result and (tracks := self.tracking.list()['tracks']):
                result['tracks'] = tracks
            if 'threads' in result and (studies := self.research_memory.latest()):
                result['studies'] = studies
            return result
        if path == "/api/knowledge/stream":
            from .stream import build
            return build(self)
        if path == "/api/knowledge/topics":
            return self.topics.all(index=params.get("index") == ["1"])
        if path == "/api/knowledge/topic":
            if len(params.get("id", [])) != 1:
                raise ValueError("请选择一个专题。")
            compact = params.get("compact") == ["1"]
            view = self.topics.view(key, with_baselines=not compact)
            view["memories"] = self.memories.list(key, view["materials"], view["topic"]["asOf"],
                                                  compute_pending=not compact)
            if compact:
                from .active_review import build
                view["proposals"], view["reviewScope"] = build(view["materials"], view["memories"],
                                                                self.store, view["topic"]["asOf"],
                                                                self.memories._snapshot)
            return view
        if path == "/api/knowledge/search":
            query, archived = params.get("q", []), params.get("archived", [])
            if len(query) != 1 or len(archived) != 1 or archived[0] not in ("0", "1"):
                raise ValueError("请提供查询和有效的归档状态。")
            return {"ids": self.store.search(query[0], archived=archived[0] == "1")}
        if path == "/api/knowledge/item":
            return {"item": self.store.get(key)}
        if path == "/api/knowledge/history":
            return {"versions": self.store.history(key)}
        if path == "/api/runtime":
            return {"tools": self.runtime.tools(), "runs": self.runtime.runs()}
        raise ValueError("未知入口。")

    def post(self, path: str, data: dict[str, Any]) -> dict:
        run = self.runtime.run
        if path == "/api/runtime/kernel":
            self.runtime.set_kernel(data.get("id"), data.get("kernel"))
            return {"tools": self.runtime.tools()}
        if path == "/api/knowledge/paper-status":
            return run("知识库", "核查论文", [("paper_status", data)])["result"]
        if path == "/api/knowledge/synthesis":
            return run("知识库", "领域研究", [("domain_study", data)])["result"]
        if path == "/api/knowledge/tracking/pause":
            return self.tracking.pause(data)
        if path in ("/api/knowledge/tracking/start", "/api/knowledge/tracking/review"):
            action = path.rsplit("/", 1)[1]
            return run("知识库", "开始追踪" if action == "start" else "复核追踪",
                       [("tracking", {**data, "_action": action})])["result"]
        qa_step = {
            "/api/knowledge/qa/research": ("active_research", "主动研究"),
            "/api/knowledge/qa/ask": ("qa_ask", "提问与核验"),
            "/api/knowledge/qa/confirm": ("qa_confirm", "确认回答"),
            "/api/knowledge/qa/review": ("qa_review", "变更复核"),
        }.get(path)
        if qa_step:
            name, label = qa_step
            result = run("知识库问答", label, [(name, data)])["result"]
            return result if name == 'active_research' else self.research_memory.attach(result)
        if path == "/api/knowledge/trace":
            return run("研究脉络", "自动梳理", [("trace", data)])["result"]
        if path == "/api/knowledge/models":
            from .model_options import list_models
            return list_models(self.library, data)
        if path == "/api/knowledge/model/switch":
            from .model_options import switch_model
            return switch_model(self.library, data)
        if path == "/api/knowledge/topic/semantic":
            return self.semantic_topics.run(data)
        if path == "/api/knowledge/topic/create":
            key = self.topics.create(data)
            return self.get("/api/knowledge/topic", {"id": [key]})
        if path == "/api/knowledge/topic/follow":
            self.topics.set_following(data.get("id"), data.get("revision"), data.get("following"))
            return {"ok": True}
        if path == "/api/knowledge/topic/link":
            from .knowledge import _get
            key, item, revision = data.get("id"), data.get("item"), data.get("itemRevision")
            if type(revision) is not int:
                raise ValueError("资料版本无效，请刷新后重试。")
            with self.topics.guard(key, data.get("revision")) as db:
                with self.store._db(write=True) as knowledge_db:
                    current = _get(knowledge_db, item)
                    if current["archived"] or current["revision"] != revision:
                        raise ValueError("资料已归档或版本已更新，请刷新后重试。")
                    db.execute("INSERT OR IGNORE INTO topic_materials VALUES (?,?)", (key, item))
                    db.commit()  # 保持资料写锁直到引用提交，避免并发归档或编辑。
            return self.get("/api/knowledge/topic", {"id": [key]})
        if path == "/api/knowledge/concept/trace":
            return self.concepts.run(data)
        if path == "/api/knowledge/concept/save":
            return self.concepts.run(data, save=True)
        if path == "/api/knowledge/concept/demo":
            from .concept_example import example_items, example_notes
            return build_trace("仿真到现实迁移", ["Sim-to-Real", "Sim2Real", "仿真迁移"],
                               example_items(), example_notes())
        if path == "/api/knowledge/topic/memory":
            key = data.get("id")
            with self.topics.guard(key, data.get("revision")) as db:
                view = self.topics.view(key, with_baselines=False)
                material_ids = {m["item"]["id"] for m in view["materials"]}
                memory_id = self.memories.append(db, key, data, self.store, material_ids, view["topic"])
            view = self.topics.view(key, with_baselines=False)
            memories = self.memories.list(key, view["materials"], view["topic"]["asOf"])
            return {"memory": next(m for m in memories if m["id"] == memory_id)}
        if path == "/api/knowledge/topic/settings":
            self.topics.update(data)
            return self.topics.view(data["id"])
        if path == "/api/knowledge/topic/refresh":
            key, revision = data.get("id"), data.get("revision")
            with self.topics.guard(key, revision):
                before = self.topics.view(key, with_baselines=False)
                if not before["topic"]["feeds"]:
                    raise ValueError("请先在专题设置中选择订阅来源，再更新专题。")
                prior = {item["id"] for item in before["candidates"]}
                existing_articles = {item["id"] for item in self.news.ledger.articles()}
            response = run("长期专题", "刷新专题订阅", [("feeds", {"ids": before["topic"]["feeds"]})])["result"]
            with self.topics.guard(key, revision) as db:
                db.execute("INSERT OR REPLACE INTO topic_refreshes VALUES (?,?,?)",
                           (key, response.get("time", ""), json.dumps(response["errors"], ensure_ascii=False)))
            after = self.topics.view(key)
            added = len({item["id"] for item in after["candidates"]} - prior - existing_articles)
            return {**after, "addedCandidates": added, "added": response["added"], "errors": response["errors"]}
        if path == "/api/knowledge/topic/action":
            key, revision, article, action = (data.get("id"), data.get("revision"),
                                               data.get("article"), data.get("action"))
            if not isinstance(article, str) or not isinstance(action, str) or action not in ("save", "dismiss", "restore"):
                raise ValueError("请选择有效的候选和操作。")
            with self.topics.guard(key, revision) as db:
                view = self.topics.view(key, include_known=True)
                pending = {item["id"] for item in view["candidates"]}
                hidden = {item["id"] for item in view["dismissed"]}
                if (action == "restore" and article not in hidden) or (action != "restore" and article not in pending):
                    raise ValueError("该候选不存在或不再符合专题设置，请刷新后重试。")
                item = None
                if action == "save":
                    item = run("长期专题", "收录专题线索", [("capture", {"id": article}),
                        ("store", {"kind": "news", "space": view["topic"]["name"], "topic_reuse": True})])["result"]["item"]
                    db.execute("INSERT OR IGNORE INTO topic_materials VALUES (?,?)", (key, item["id"]))
                elif action == "dismiss":
                    db.execute("INSERT OR IGNORE INTO topic_dismissed VALUES (?,?)", (key, article))
                else:
                    db.execute("DELETE FROM topic_dismissed WHERE topic=? AND article=?", (key, article))
            result = self.topics.view(key)
            return {**result, "item": item} if item is not None else result
        if path == "/api/sync":
            return run("新闻情报", "刷新订阅", [("feeds", {"ids": data.get("ids")})])["result"]
        if path == "/api/investigate":
            return run("新闻情报", "核查原文", [("browser", data)])["result"]
        if path == "/api/query":
            return run("知识问答", "检索已选资料", [
                ("scope", {"keys": data.get("keys"), "versions": data.get("versions")}),
                ("retrieve", data)])["result"]
        if path == "/api/knowledge/compare":
            focus, baselines = data.get("focus"), data.get("baselines")
            versions, question = data.get("versions"), data.get("question", "")
            method, generator = data.get("method"), data.get("generator", "")
            if (not isinstance(focus, str) or not isinstance(baselines, list)
                    or not 1 <= len(baselines) <= 3 or any(not isinstance(k, str) for k in baselines)):
                raise ValueError("请选择一份新材料和 1 至 3 份基线。")
            keys = [focus, *baselines]
            if (len(set(keys)) != len(keys) or not isinstance(versions, dict)
                    or set(versions) != set(keys)
                    or any(type(v) is not int or v < 1 for v in versions.values())):
                raise ValueError("资料和版本必须一一对应且不能重复。")
            if (not isinstance(question, str) or len(question) > 400
                    or any(ord(c) < 32 and c not in "\n\t" for c in question)
                    or any(0xd800 <= ord(c) <= 0xdfff for c in question)
                    or not isinstance(method, str) or method not in ("bm25", "hybrid", "vector")
                    or not isinstance(generator, str) or len(generator) > 200):
                raise ValueError("对照问题或检索设置无效。")
            return run("知识对照", "研究对照", [("scope", {"keys": keys, "versions": versions}),
                       ("compare", {"question": question, "method": method, "generator": generator})])["result"]
        if path == "/api/knowledge/compare-demo":
            if set(data) != {"method"} or not isinstance(data["method"], str) or data["method"] not in ("bm25", "hybrid", "vector"):
                raise ValueError("请选择有效的检索方法。")
            return self._compare_demo(data["method"])
        if path == "/api/knowledge/note":
            return run("知识库", "新建笔记", [("store", {"kind":"note", "title":data.get("title"),
                       "text":data.get("text"), "space":_space(data), "tags":data.get("tags", [])})])["result"]
        if path == "/api/knowledge/news":
            return run("新闻情报", "保存报道", [("capture", {"id": data.get("id")}),
                          ("store", {"kind":"news", "space":_space(data)})])["result"]
        if path == "/api/knowledge/update":
            return {"item": self.store.update(data.get("id"), title=data.get("title"), tags=data.get("tags"),
                                    space=_space(data), revision=data.get("revision"), text=data.get("text"),
                                    **({'published': data['published']} if 'published' in data else {}))}
        if path == "/api/knowledge/archive":
            return {"item": self.store.archive(data.get("id"), data.get("archived"))}
        if path == "/api/knowledge/link":
            self.store.link(data.get("left"), data.get("right"), data.get("remove", False))
            return {"ok": True}
        if path == "/api/knowledge/samples":
            return self.samples()
        if path == "/api/runtime/toggle":
            self.runtime.enable(data.get("id"), data.get("enabled"))
            return {"ok": True}
        if path == "/api/runtime/cancel":
            self.runtime.cancel(data.get("id"))
            return {"ok": True}
        if path == "/api/runtime/collect":
            topic, count, feeds = data.get("topic"), data.get("limit"), data.get("feeds")
            if topic not in ("物理 AI", "具身智能", "AI 前沿") or type(count) is not int or not 1 <= count <= 5:
                raise ValueError("请选择研究方向和 1 至 5 条收录上限。")
            if not isinstance(feeds, list) or not feeds or any(i not in [s["id"] for s in SOURCES] for i in feeds):
                raise ValueError("请选择至少一个订阅来源。")
            plan = []
            if data.get("refresh") is True:
                plan.append(("feeds", {"ids":feeds}))
            plan.extend([("curate", {"topic":topic,"limit":count,"feeds":feeds}), ("capture", {}),
                         ("store", {"kind":"news","space":_space(data),"batch":True})])
            return run("新闻情报", "研究资料收录", plan, background=True)
        raise ValueError("未知操作。")
