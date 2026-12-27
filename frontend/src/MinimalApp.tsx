import { useCallback, useEffect, useRef, useState } from "react"
import {
  BookOpenText,
  ChevronDown,
  LibraryBig,
  Network,
  PanelLeft,
  Plus,
  Route,
  Settings2,
  Layers,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { Vault, KnowledgeAsk } from "./Vault"
import { ItemPanel } from "./ItemPanel"
import { Compare } from "./Compare"
import { Concepts } from "./Concepts"
import { ResearchSpace } from "./ResearchSpace"
import { RelationMap } from "./RelationMap"
import { reviewRows, type Proposal } from "./review"
import type { Memory } from "./TopicMemory"
import { Preferences, type Prefs } from "./Settings"
import { bjDay, checkFileSize, cloudName, problem, request, read, keep, type Desk, type Library } from "./desk"
import { spacesOf, type Catalog } from "./knowledge"

type Topic = { id: string; name: string; question: string; revision: number; pending?: number }
type Candidate = {
  id: string
  title: string
  source: string
  published: string
  summary: string
  url: string
  feed?: string
  reasons: string[]
}
type TopicView = {
  topic: Topic
  candidates: Candidate[]
  dismissed: Candidate[]
  memories?: Memory[]
  proposals?: Proposal[]
}
type Screen = "vault" | "inbox" | "space" | "answer" | "compare" | "concepts" | "graph"
type Destination = { page: Screen; id: string; state: any }
const screen = (): Screen => {
  const id = location.hash.slice(1).split("/")[0]
  if (id === "topics")
    return location.hash.split("/")[1] && location.hash.split("/")[1] !== "all" ? "space" : "inbox"
  return (["inbox", "space", "answer", "compare", "concepts", "graph"] as string[]).includes(id)
    ? (id as Screen)
    : "vault"
}
const hashId = () => {
  try {
    const id = decodeURIComponent(location.hash.split("/")[1] || "")
    return location.hash.startsWith("#topics/") && id === "all" ? "" : id
  } catch {
    return ""
  }
}
const safe = (url: string) => (/^https?:\/\/[^\s<>]+$/i.test(url) ? url : undefined)
export function MinimalApp() {
  const [page, setPage] = useState<Screen>(screen),
    [topicId, setTopicId] = useState(hashId),
    [topics, setTopics] = useState<Topic[]>([]),
    [views, setViews] = useState<TopicView[]>([])
  const [catalog, setCatalog] = useState<Catalog>({ items: [], archived: [], edges: [] }),
    [loaded, setLoaded] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("")
  const [desk, setDesk] = useState<Desk>(),
    [library, setLibrary] = useState<Library>({ embedder: null, generators: [], cloud: [], timeline: [] })
  const [options, setOptions] = useState<Prefs>(() => ({
    ...read<Prefs>("prefs", { feeds: [], auto: false, generator: "", method: "hybrid", limit: 3 }),
    generator: "",
    auto: false,
    browse: false,
  }))
  const [panel, setPanel] = useState<string | null | undefined>(),
    [modal, setModal] = useState<"add" | "topic" | "link" | "settings" | "models" | null>(null),
    [collapsed, setCollapsed] = useState(false)
  const [toolsOpen, setToolsOpen] = useState(() => ["concepts", "graph", "compare"].includes(screen()))
  const [space, setSpace] = useState(""),
    [newName, setNewName] = useState(""),
    [newQuestion, setNewQuestion] = useState(""),
    [pending, setPending] = useState(""),
    [refreshToken, setRefreshToken] = useState(0)
  const [askIds, setAskIds] = useState<string[]>(() => history.state?.ids || []),
    [askQuestion, setAskQuestion] = useState(() => history.state?.question || ""),
    [compareIds, setCompareIds] = useState<string[]>(() => history.state?.ids || []),
    [conceptName, setConceptName] = useState(() => history.state?.name || "")
  const [failedTopics, setFailedTopics] = useState<string[]>([])
  const [returnTo, setReturnTo] = useState<Destination | null>(() => history.state?.from || null)
  const [compareFocus, setCompareFocus] = useState(() => history.state?.focus || "")
  const [compareQuestion, setCompareQuestion] = useState(() => history.state?.compareQuestion || "")
  const [importResult, setImportResult] = useState<{ count: number; failures: string[] } | null>(null)
  const [initialGenerate, setInitialGenerate] = useState(false),
    [loadingTopics, setLoadingTopics] = useState(true)
  const file = useRef<HTMLInputElement>(null),
    seq = useRef(0),
    toast = useRef(0)
  const notify = (text: string) => {
    setNotice(text)
    clearTimeout(toast.current)
    toast.current = window.setTimeout(() => setNotice(""), 4000)
  }
  const load = useCallback(async () => {
    const token = ++seq.current
    setLoadingTopics(true)
    const [catalogResult, topicsResult] = await Promise.allSettled([
      request<Catalog>("knowledge"),
      request<{ topics: Topic[] }>("knowledge/topics?index=1"),
    ])
    if (token !== seq.current) return
    if (catalogResult.status === "fulfilled") setCatalog(catalogResult.value)
    else setError(problem(catalogResult.reason))
    setLoaded(true)
    if (topicsResult.status === "rejected") {
      setError(problem(topicsResult.reason))
      setLoadingTopics(false)
      setFailedTopics(["全部专题"])
      return
    }
    setTopics(topicsResult.value.topics)
    const results = await Promise.allSettled(
      topicsResult.value.topics.map((x) =>
        request<TopicView>("knowledge/topic?id=" + encodeURIComponent(x.id) + "&compact=1"),
      ),
    )
    if (token !== seq.current) return
    setLoadingTopics(false)
    setViews(results.flatMap((r) => (r.status === "fulfilled" ? [r.value] : [])))
    setFailedTopics(
      results.flatMap((r, i) => (r.status === "rejected" ? [topicsResult.value.topics[i].id] : [])),
    )
    if (catalogResult.status === "fulfilled") setError("")
  }, [])
  const retryTopic = async (id: string) => {
    setError("")
    if (id === "全部专题") {
      await load()
      return
    }
    const token = seq.current
    try {
      const view = await request<TopicView>("knowledge/topic?id=" + encodeURIComponent(id) + "&compact=1")
      if (token !== seq.current) return
      setViews((current) => [...current.filter((v) => v.topic.id !== id), view])
      setFailedTopics((current) => current.filter((x) => x !== id))
    } catch (e) {
      setError(problem(e))
    }
  }
  useEffect(() => {
    void load()
    void request<Desk>("desk?day=" + bjDay())
      .then(setDesk)
      .catch(() => {})
    void request<Library>("library")
      .then(setLibrary)
      .catch(() => {})
    const change = () => {
      const p = screen()
      setError("")
      setInitialGenerate(false)
      setReturnTo(history.state?.from || null)
      setCompareFocus(history.state?.focus || "")
      setCompareQuestion(history.state?.compareQuestion || "")
      setPage(p)
      if (["concepts", "graph", "compare"].includes(p)) setToolsOpen(true)
      setTopicId(hashId())
      setPanel(undefined)
      if (p === "answer") {
        setAskIds(history.state?.ids || [])
        setAskQuestion(history.state?.question || "")
      }
      if (p === "compare") setCompareIds(history.state?.ids || [])
      if (p === "concepts") setConceptName(history.state?.name || "")
    }
    window.addEventListener("hashchange", change)
    window.addEventListener("popstate", change)
    return () => {
      seq.current++
      window.removeEventListener("hashchange", change)
      window.removeEventListener("popstate", change)
    }
  }, [load])
  const go = (p: Screen, id = "", state: any = {}) => {
    setError("")
    history.pushState(
      state,
      "",
      p === "vault" ? "#vault" : "#" + p + (id ? "/" + encodeURIComponent(id) : ""),
    )
    setPage(p)
    if (["concepts", "graph", "compare"].includes(p)) setToolsOpen(true)
    setTopicId(id)
    setReturnTo(state.from || null)
    if (p === "answer") {
      setAskIds(state.ids || [])
      setAskQuestion(state.question || "")
      setInitialGenerate(false)
    }
    if (p === "compare") {
      setCompareIds(state.ids || [])
      setCompareFocus(state.focus || "")
      setCompareQuestion(state.compareQuestion || "")
    }
    if (p === "concepts") setConceptName(state.name || "")
    setPanel(undefined)
    window.scrollTo(0, 0)
  }
  const current = (): Destination => ({ page, id: topicId, state: history.state || {} })
  const back = () => (returnTo ? go(returnTo.page, returnTo.id, returnTo.state) : go("vault"))
  const backLabel =
    returnTo?.page === "space"
      ? `返回${topics.find((t) => t.id === returnTo.id)?.name || "专题"}`
      : returnTo?.page === "concepts"
        ? "返回概念沿革"
        : returnTo?.page === "graph"
          ? "返回知识图谱"
          : "返回知识库"
  const openModal = (name: "add" | "topic" | "link" | "settings" | "models") => {
    setError("")
    setImportResult(null)
    setModal(name)
  }
  const refresh = () => {
    setRefreshToken((x) => x + 1)
    void load()
  }
  const ask = (ids: string[], question: string) => {
    const cloud = cloudName(options.generator)
    if (question.trim() && cloud && !window.confirm(`提问会将问题和命中片段发送至 ${cloud}。继续吗？`)) return
    go("answer", "", { ids: ids.slice(0, 100), question, from: current() })
    setInitialGenerate(true)
  }
  const compare = (ids: string[], focus = "", question = "", conceptName = "") => {
    const from = current()
    if (from.page === "concepts" && conceptName) from.state = { ...from.state, name: conceptName }
    go("compare", "", { ids: ids.slice(0, 4), focus, compareQuestion: question, from })
  }
  const concept = (name?: string) => {
    go("concepts", "", { name: name || "", from: current() })
  }
  const candidateViews = topicId && page === "inbox" ? views.filter((v) => v.topic.id === topicId) : views
  const merge = (key: "candidates" | "dismissed") => {
    const found = new Map<string, { item: Candidate; scopes: Topic[] }>()
    candidateViews.forEach((v) =>
      v[key].forEach((item) => {
        const entry = found.get(item.id)
        if (entry) entry.scopes.push(v.topic)
        else found.set(item.id, { item, scopes: [v.topic] })
      }),
    )
    return [...found.values()]
  }
  const rows = merge("candidates"),
    hidden = merge("dismissed").filter((x) => !rows.some((y) => y.item.id === x.item.id))
  async function action(t: Topic, id: string, op: "save" | "dismiss" | "restore") {
    setPending(id + op)
    setError("")
    try {
      await request("knowledge/topic/action", { id: t.id, revision: t.revision, article: id, action: op })
      await load()
      notify(op === "save" ? "已收录到知识库" : op === "dismiss" ? "已跳过" : "已恢复")
    } catch (e) {
      setError(problem(e))
    } finally {
      setPending("")
    }
  }
  async function update(t: Topic) {
    setPending(t.id)
    setError("")
    try {
      const r = await request<{ addedCandidates: number; errors: { id: string; error: string }[] }>(
        "knowledge/topic/refresh",
        { id: t.id, revision: t.revision },
      )
      await load()
      notify(
        `新增 ${r.addedCandidates} 条候选` +
          (r.errors.length ? ` · ${r.errors.length} 个来源未完整更新` : ""),
      )
    } catch (e) {
      setError(problem(e))
    } finally {
      setPending("")
    }
  }
  async function create() {
    if (!newName.trim()) return
    setPending("create")
    try {
      const r = await request<{ topic: Topic }>("knowledge/topic/create", {
        name: newName.trim(),
        ...(newQuestion.trim() ? { question: newQuestion.trim() } : {}),
      })
      setModal(null)
      setNewName("")
      setNewQuestion("")
      await load()
      go("space", r.topic.id)
    } catch (e) {
      setError(problem(e))
    } finally {
      setPending("")
    }
  }
  async function linkTopic(t: Topic) {
    const item = catalog.items.find((i) => i.id === panel)
    if (!item) return
    setPending(t.id)
    try {
      await request("knowledge/topic/link", {
        id: t.id,
        revision: t.revision,
        item: item.id,
        itemRevision: item.revision,
      })
      setModal(null)
      refresh()
      notify("已关联专题")
    } catch (e) {
      setError(problem(e))
    } finally {
      setPending("")
    }
  }
  async function importFiles(files: File[]) {
    setPending("upload")
    setError("")
    let count = 0
    const failures: string[] = []
    for (const f of files) {
      try {
        checkFileSize(f)
        const res = await fetch(
          "/api/knowledge/import?name=" +
            encodeURIComponent(f.name) +
            "&space=" +
            encodeURIComponent("默认空间"),
          { method: "POST", headers: { "X-Lab": "1" }, body: f },
        )
        if (!res.ok) {
          const body = await res.json()
          throw Error(body.error || "导入失败")
        }
        count++
      } catch (e) {
        failures.push(`${f.name} · ${problem(e)}`)
      }
    }
    await load()
    setImportResult({ count, failures })
    setPending("")
  }
  const sets = { generator: options.generator, method: options.method, limit: options.limit, notify }
  const allCount = new Set(views.flatMap((v) => v.candidates.map((c) => c.id))).size
  return (
    <>
      <aside
        className={"fixed inset-y-0 left-0 z-10 border-r bg-neutral-50 " + (collapsed ? "w-16" : "w-60")}
      >
        <div className="flex h-full flex-col p-3">
          <div className={"flex items-center gap-2 px-2 py-3 " + (collapsed ? "flex-col" : "")}>
            <button
              onClick={() => go("vault")}
              aria-label="拾页首页"
              className="flex min-w-0 flex-1 items-center gap-2"
            >
              <img src="/mark.svg" alt="" className="size-7 shrink-0" />
              {!collapsed && <span className="text-lg font-medium">拾页</span>}
            </button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"}
              onClick={() => setCollapsed(!collapsed)}
            >
              <PanelLeft />
            </Button>
          </div>
          <nav className="mt-3 min-h-0 flex-1 overflow-y-auto">
            <button
              className="nav-item"
              aria-label="添加资料"
              title="添加资料"
              onClick={() => openModal("add")}
            >
              <Plus />
              {!collapsed && "添加资料"}
            </button>
            <button
              className="nav-item aria-[current=page]:bg-neutral-200"
              aria-label="知识库"
              title="知识库"
              aria-current={page === "vault" ? "page" : undefined}
              onClick={() => go("vault")}
            >
              <LibraryBig />
              {!collapsed && "知识库"}
            </button>
            <button
              className="nav-item aria-[current=page]:bg-neutral-200"
              aria-label="待阅读"
              title="待阅读"
              aria-current={page === "inbox" ? "page" : undefined}
              onClick={() => go("inbox")}
            >
              <BookOpenText />
              {!collapsed && (
                <>
                  待阅读
                  <span className="ml-auto text-xs text-neutral-500">
                    {loaded && !loadingTopics && !failedTopics.length ? allCount : "…"}
                  </span>
                </>
              )}
            </button>
            {!collapsed && (
              <>
                <div className="mt-6 flex items-center justify-between px-3 text-xs text-neutral-500">
                  研究专题
                  <button aria-label="新建专题" onClick={() => openModal("topic")}>
                    <Plus size={16} />
                  </button>
                </div>
                {topics.map((t) => (
                  <button
                    key={t.id}
                    className="nav-item mt-1 min-w-0 aria-[current=page]:bg-neutral-200"
                    title={t.name}
                    aria-current={page === "space" && topicId === t.id ? "page" : undefined}
                    onClick={() => go("space", t.id)}
                  >
                    <span className="min-w-0 flex-1 truncate">{t.name}</span>
                    {reviewRows(views.find((v) => v.topic.id === t.id) || {}).length > 0 && (
                      <span
                        className="ml-auto shrink-0 text-xs text-neutral-500"
                        aria-label={`待复核 ${reviewRows(views.find((v) => v.topic.id === t.id) || {}).length} 条`}
                      >
                        {reviewRows(views.find((v) => v.topic.id === t.id) || {}).length} 待复核
                      </span>
                    )}
                  </button>
                ))}
              </>
            )}
          </nav>
          <div className="shrink-0 border-t pt-2">
            <button
              className="nav-item text-neutral-500"
              aria-label="研究工具"
              aria-expanded={toolsOpen}
              title="研究工具"
              onClick={() => {
                if (collapsed) {
                  setCollapsed(false)
                  setToolsOpen(true)
                } else setToolsOpen(!toolsOpen)
              }}
            >
              <Network />
              {!collapsed && (
                <>
                  研究工具
                  <ChevronDown
                    className={"ml-auto transition-transform " + (toolsOpen ? "rotate-180" : "")}
                  />
                </>
              )}
            </button>
            {!collapsed && toolsOpen && (
              <div className="pl-3">
                <button
                  className="nav-item aria-[current=page]:bg-neutral-200"
                  aria-current={page === "concepts" ? "page" : undefined}
                  onClick={() => concept()}
                >
                  <Route />
                  概念沿革
                </button>
                <button
                  className="nav-item aria-[current=page]:bg-neutral-200"
                  aria-current={page === "graph" ? "page" : undefined}
                  onClick={() => go("graph")}
                >
                  <Network />
                  知识图谱
                </button>
                <button
                  className="nav-item aria-[current=page]:bg-neutral-200"
                  aria-current={page === "compare" ? "page" : undefined}
                  onClick={() => compare([])}
                >
                  <Layers />
                  研究对照
                </button>
              </div>
            )}
          </div>
          <button
            className="nav-item shrink-0 border-t"
            aria-label="设置"
            title="设置"
            onClick={() => openModal("settings")}
          >
            <Settings2 />
            {!collapsed && "设置"}
          </button>
        </div>
      </aside>
      <main className={"min-w-0 " + (collapsed ? "ml-16" : "ml-60")}>
        <div className="mx-auto max-w-[1112px] px-14 py-12">
          {error && (
            <div role="alert" className="mb-5 flex items-center gap-3 text-sm text-red-700">
              {error}
              <Button size="sm" variant="outline" onClick={() => void load()}>
                重试
              </Button>
            </div>
          )}
          {failedTopics.length > 0 && (
            <div role="alert" className="mb-5 text-sm text-neutral-600">
              专题读取失败，待阅读数量暂不完整。{" "}
              {failedTopics.map((id) => (
                <span key={id} className="mr-2">
                  {topics.find((t) => t.id === id)?.name || id}{" "}
                  <Button variant="outline" size="sm" onClick={() => void retryTopic(id)}>
                    重试
                  </Button>
                </span>
              ))}
            </div>
          )}
          {!loaded ? (
            <p role="status">正在读取知识库…</p>
          ) : (
            <>
              {page === "vault" && (
                <Vault
                  minimal
                  catalog={catalog}
                  open={setPanel}
                  refresh={async () => {
                    await load()
                  }}
                  notify={notify}
                  ask={(ids) => ask(ids, "")}
                  compare={compare}
                  news={[]}
                  goNews={() => go("inbox")}
                  story={() => {}}
                  space={space}
                  setSpace={setSpace}
                  onAdd={() => openModal("add")}
                />
              )}
              {page === "inbox" && (
                <>
                  <style>{`.inbox-summary-preview:has(+ details[open]) { display: none; }`}</style>
                  <div className="flex items-center justify-between">
                    <div>
                      <h1 className="text-[30px] font-medium">知识库</h1>
                      <p className="mt-2 text-sm text-neutral-500">
                        待阅读 ·{" "}
                        {topicId
                          ? `范围：${topics.find((t) => t.id === topicId)?.name || "专题"}`
                          : "范围：全部专题 · 同一报道只显示一次"}
                      </p>
                    </div>
                    <div className="ml-auto flex items-center gap-2">
                      <Button variant="ghost" onClick={() => go("vault")}>
                        全部资料
                      </Button>
                      <select
                        aria-label="待阅读范围"
                        value={topicId}
                        onChange={(e) => go("inbox", e.target.value)}
                        className="rounded-lg border px-3 py-2 text-sm"
                      >
                        <option value="">全部专题</option>
                        {topics.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.name}
                          </option>
                        ))}
                      </select>
                      <span title={!topicId ? "请先选择要更新的专题" : undefined}>
                        <Button
                          variant="outline"
                          disabled={!topicId || !!pending}
                          onClick={() => {
                            const t = topics.find((x) => x.id === topicId)
                            if (t) void update(t)
                          }}
                        >
                          更新
                        </Button>
                      </span>
                    </div>
                  </div>
                  <div className="mt-8 border-t">
                    {rows.length ? (
                      rows.map(({ item, scopes }) => (
                        <article key={item.id} className="border-b py-5">
                          <p className="text-xs text-neutral-500">
                            {item.source} · {item.published?.slice(0, 10) || "日期未知"} ·{" "}
                            {scopes.map((t) => t.name).join("、")}
                          </p>
                          <h2 className="mt-2 text-lg font-medium [overflow-wrap:anywhere]">{item.title}</h2>
                          <p className="inbox-summary-preview mt-2 line-clamp-2 text-sm leading-6 text-neutral-600 [overflow-wrap:anywhere]">
                            {item.summary || "订阅未附摘要，收录仅保留标题和出处。"}
                          </p>
                          {item.summary?.trim() && (
                            <details className="mt-2 text-sm text-neutral-600">
                              <summary className="cursor-pointer">查看原始摘要</summary>
                              <p className="mt-2 whitespace-pre-wrap leading-6 [overflow-wrap:anywhere]">
                                {item.summary}
                              </p>
                            </details>
                          )}
                          <div className="mt-3 flex flex-wrap items-center gap-2">
                            {safe(item.url) && (
                              <a
                                className="mr-auto text-xs underline"
                                href={safe(item.url)}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                打开来源
                              </a>
                            )}
                            {scopes.map((t) => (
                              <span
                                key={t.id}
                                role="group"
                                aria-label={"课题操作 " + t.name}
                                className="flex items-center gap-1 text-xs text-neutral-500"
                              >
                                {t.name}
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={!!pending}
                                  onClick={() => void action(t, item.id, "dismiss")}
                                >
                                  跳过
                                </Button>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={!!pending}
                                  onClick={() => void action(t, item.id, "save")}
                                >
                                  收录
                                </Button>
                              </span>
                            ))}
                            {candidateViews
                              .filter((v) => v.dismissed.some((c) => c.id === item.id))
                              .map((v) => (
                                <Button
                                  key={v.topic.id}
                                  size="sm"
                                  variant="outline"
                                  disabled={!!pending}
                                  onClick={() => void action(v.topic, item.id, "restore")}
                                >
                                  {v.topic.name} · 恢复
                                </Button>
                              ))}
                          </div>
                        </article>
                      ))
                    ) : (
                      <p className="py-12 text-sm text-neutral-500">
                        当前范围没有待阅读候选。选择专题后可主动更新。
                      </p>
                    )}
                  </div>
                  {hidden.length > 0 && (
                    <details className="mt-6">
                      <summary>已跳过 {hidden.length}</summary>
                      {hidden.map(({ item, scopes }) => (
                        <div key={item.id} className="flex items-center gap-3 border-b py-3">
                          <span className="min-w-0 flex-1">{item.title}</span>
                          {scopes.map((t) => (
                            <Button
                              key={t.id}
                              size="sm"
                              variant="outline"
                              disabled={!!pending}
                              onClick={() => void action(t, item.id, "restore")}
                            >
                              {t.name} · 恢复
                            </Button>
                          ))}
                        </div>
                      ))}
                    </details>
                  )}
                </>
              )}
              {page === "space" && !topicId && (
                <div role="alert" className="text-sm text-neutral-600">
                  专题地址无效。{" "}
                  <Button variant="outline" size="sm" onClick={() => go("vault")}>
                    返回知识库
                  </Button>
                </div>
              )}
              {page === "space" && topicId && (
                <ResearchSpace
                  topicId={topicId}
                  refreshToken={refreshToken}
                  generator={options.generator}
                  openModelSettings={() => openModal("models")}
                  open={setPanel}
                  inbox={(id) => go("inbox", id)}
                  ask={ask}
                  compare={compare}
                  concept={concept}
                  refresh={refresh}
                  notify={notify}
                />
              )}
              {page === "answer" && (
                <>
                  <h1 className="mb-6 text-3xl font-medium">知识问答</h1>
                  <KnowledgeAsk
                    key={JSON.stringify([askIds, askQuestion])}
                    catalog={catalog}
                    ids={askIds}
                    choose={(ids) => {
                      setInitialGenerate(false)
                      setAskIds(ids)
                    }}
                    open={setPanel}
                    back={back}
                    backLabel={backLabel}
                    settings={sets}
                    initialQuery={askQuestion}
                    initialGenerate={initialGenerate}
                  />
                </>
              )}
              {page === "compare" && (
                <>
                  <Button variant="ghost" className="mb-4" onClick={back}>
                    {backLabel}
                  </Button>
                  <h1 className="mb-6 text-3xl font-medium">研究对照</h1>
                  <Compare
                    catalog={catalog}
                    initialIds={compareIds}
                    initialFocus={compareFocus}
                    initialQuestion={compareQuestion}
                    minimal
                    method={options.method}
                    generator={options.generator}
                    refresh={async () => {
                      await load()
                    }}
                    openVault={() => go("vault")}
                    notify={notify}
                  />
                </>
              )}
              {page === "graph" && (
                <>
                  <h1 className="mb-3 text-3xl font-medium">知识图谱</h1>
                  <p className="mb-7 text-sm text-neutral-500">
                    连线表示手动关联或共同标签，是阅读线索，不代表事实推断。
                  </p>
                  <RelationMap catalog={catalog} open={setPanel} ask={(ids) => ask(ids, "")} />
                </>
              )}
              {page === "concepts" && (
                <Concepts
                  key={conceptName}
                  initialName={conceptName}
                  open={setPanel}
                  compare={(ids, focus, question, name) => compare(ids, focus, question, name)}
                  back={back}
                  backLabel={backLabel}
                  notify={notify}
                  refreshToken={refreshToken}
                />
              )}
            </>
          )}
        </div>
      </main>
      {panel !== undefined && (
        <>
          <ItemPanel
            key={panel || "new"}
            itemId={panel}
            items={catalog.items}
            edges={catalog.edges}
            spaces={spacesOf(catalog.items)}
            initialSpace="默认空间"
            onClose={() => setPanel(undefined)}
            onChanged={async () => {
              await load()
              setRefreshToken((x) => x + 1)
            }}
            onAsk={(id) => ask([id], "")}
            onCompare={(id) => compare([id], id)}
            onOpen={setPanel}
            notify={notify}
            onLinkTopic={() => openModal("link")}
          />
        </>
      )}
      <input
        ref={file}
        type="file"
        multiple
        accept=".pdf,.txt,.md"
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files || [])
          e.target.value = ""
          if (files.length) void importFiles(files)
        }}
      />
      {(modal === "add" || modal === "topic" || modal === "link") && (
        <Dialog
          open
          onOpenChange={(v) => {
            if (!v && !pending) setModal(null)
          }}
        >
          <DialogContent>
            <DialogTitle>
              {modal === "add" ? "添加资料" : modal === "topic" ? "新建专题" : "关联专题"}
            </DialogTitle>
            <DialogDescription>
              {modal === "add"
                ? "文本型 PDF 每份上限 40 MiB，TXT 和 Markdown 每份上限 10 MiB。"
                : modal === "topic"
                  ? "创建后可在专题中配置关键词和来源。"
                  : "选择要关联当前资料的专题。"}
            </DialogDescription>
            {modal === "add" ? (
              <div className="flex gap-2">
                <Button variant="outline" disabled={!!pending} onClick={() => file.current?.click()}>
                  导入文件
                </Button>
                <Button
                  onClick={() => {
                    setModal(null)
                    setPanel(null)
                  }}
                >
                  新建笔记
                </Button>
              </div>
            ) : modal === "topic" ? (
              <div className="grid gap-3">
                <Input
                  aria-label="专题名称"
                  placeholder="专题名称，例如机器人抓取"
                  maxLength={64}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                />
                <Input
                  aria-label="专题问题（可选）"
                  placeholder="关注的问题（可选）"
                  value={newQuestion}
                  onChange={(e) => setNewQuestion(e.target.value)}
                />
                <Button disabled={!!pending || !newName.trim()} onClick={() => void create()}>
                  创建专题
                </Button>
              </div>
            ) : (
              <div className="grid gap-2">
                {topics.map((t) => (
                  <Button key={t.id} variant="outline" disabled={!!pending} onClick={() => void linkTopic(t)}>
                    {t.name}
                  </Button>
                ))}
              </div>
            )}
            {modal === "add" && importResult && (
              <div role="status" className="text-sm">
                <p>
                  成功导入 {importResult.count} 份，失败 {importResult.failures.length} 份。
                </p>
                {importResult.failures.map((message, i) => (
                  <p key={i} className="mt-1 text-red-700">
                    {message}
                  </p>
                ))}
              </div>
            )}
            {error && (
              <p role="alert" className="text-sm text-red-700">
                {error}
              </p>
            )}
          </DialogContent>
        </Dialog>
      )}
      {modal === "settings" && (
        <Dialog open onOpenChange={() => setModal(null)}>
          <DialogContent>
            <DialogTitle>设置</DialogTitle>
            <DialogDescription>
              订阅来源由各专题分别配置，可进入专题后点击「专题设置」。模型和检索设置适用于知识问答与对照。
            </DialogDescription>
            <div className="flex gap-2">
              {topics.map((t) => (
                <Button
                  key={t.id}
                  variant="outline"
                  onClick={() => {
                    setModal(null)
                    go("space", t.id)
                  }}
                >
                  前往 {t.name}
                </Button>
              ))}
              <Button variant="outline" onClick={() => openModal("models")}>
                模型与检索
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
      {modal === "models" && desk && (
        <Preferences
          desk={desk}
          library={library}
          value={options}
          mode={modal}
          close={() => setModal(null)}
          rescan={async () => setLibrary(await request<Library>("library"))}
          apply={(v) => {
            setOptions(v)
            keep("prefs", { ...v, generator: "", browse: false })
            setModal(null)
          }}
        />
      )}
      {modal === "models" && !desk && (
        <Dialog open onOpenChange={() => setModal(null)}>
          <DialogContent>
            <DialogTitle>设置暂不可用</DialogTitle>
            <DialogDescription>未能读取本机设置，请重试。</DialogDescription>
            <Button
              onClick={() =>
                void request<Desk>("desk?day=" + bjDay())
                  .then(setDesk)
                  .catch((e) => setError(problem(e)))
              }
            >
              重试
            </Button>
          </DialogContent>
        </Dialog>
      )}
      {notice && (
        <div
          role="status"
          className="fixed bottom-6 left-1/2 z-100 -translate-x-1/2 rounded-2xl bg-neutral-900 px-5 py-3 text-sm text-white"
        >
          {notice}
        </div>
      )}
    </>
  )
}
