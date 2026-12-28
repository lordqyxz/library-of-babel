import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react"
import { BookOpenText, LibraryBig, PanelLeft, Plus, Settings2, UserMinus } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { Vault, KnowledgeAsk } from "./Vault"
import type { QAReview } from "./Conversation"
import { ItemPanel } from "./ItemPanel"
import { Compare } from "./Compare"
import { Concepts } from "./Concepts"
import { ResearchSpace } from "./ResearchSpace"
import { ActivityFeed } from "./ActivityFeed"
import { TraceView } from "./TraceView"
import type { StreamData, Follow } from "./stream"
import { Preferences, type Prefs } from "./Settings"
import {
  bjDay,
  checkFileSize,
  problem,
  request,
  read,
  keep,
  type Desk,
  type Library,
  type Sync,
} from "./desk"
import { spacesOf, type Catalog } from "./knowledge"

import type { Track } from "./Tracking"

const PublicStudy = lazy(() => import("./PublicStudy").then((m) => ({ default: m.PublicStudy })))
const PluginKernels = lazy(() => import("./PluginKernels").then((m) => ({ default: m.PluginKernels })))
type Topic = Follow

type Screen = "vault" | "inbox" | "space" | "answer" | "compare" | "concepts" | "graph"
type Destination = { page: Screen; id: string; state: any }
type StudyLink = {
  threadId: string; turnId: string; question: string; keys: string[]
  status: "revised" | "retained" | "uncertain"; stale: boolean
}
const publicRoute = () => {
  const match = location.hash.match(/^#answer\/[^/]*\/public(?:\/([a-f0-9]{32}))?$/)
  return match ? match[1] || "" : null
}
const linkedThread = () => location.hash.match(/^#answer\/[^/]*\/([a-f0-9]{32})$/)?.[1]
const screen = (): Screen => {
  const id = location.hash.slice(1).split("/")[0]
  if (id === "activity") return "inbox"
  if (id === "topics") return "inbox"
  return (["vault", "inbox", "space", "answer", "compare", "concepts", "graph"] as string[]).includes(id)
    ? (id as Screen)
    : "inbox"
}
const hashId = () => {
  try {
    const id = decodeURIComponent(location.hash.split("/")[1] || "")
    return location.hash.startsWith("#topics/") && id === "all" ? "" : id
  } catch {
    return "__invalid_focus__"
  }
}
export function MinimalApp() {
  const [page, setPage] = useState<Screen>(screen),
    [topicId, setTopicId] = useState(hashId),
    [topics, setTopics] = useState<Topic[]>([]),
    [stream, setStream] = useState<StreamData | null>(null)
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
  const [space, setSpace] = useState(""),
    [newName, setNewName] = useState(""),
    [newQuestion, setNewQuestion] = useState(""),
    [pending, setPending] = useState(""),
    [refreshToken, setRefreshToken] = useState(0)
  const [publicId, setPublicId] = useState(publicRoute)
  const [askIds, setAskIds] = useState<string[]>(() => history.state?.ids || []),
    [askQuestion, setAskQuestion] = useState(() => history.state?.question || ""),
    [compareIds, setCompareIds] = useState<string[]>(() => history.state?.ids || []),
    [conceptName, setConceptName] = useState(() => history.state?.name || "")
  const [qaReviews, setQaReviews] = useState<QAReview[]>([])
  const [tracks, setTracks] = useState<Track[]>([])
  const [studyLinks, setStudyLinks] = useState<StudyLink[]>([])
  const [qaFailed, setQaFailed] = useState(false)
  const [qaRetry, setQaRetry] = useState(0)
  useEffect(() => {
    if (page !== "inbox" || !stream) return
    let current = true
    setQaReviews([])
    setTracks([])
    setStudyLinks([])
    void request<{ reviews: QAReview[]; threads: { id: string; keys: string[] }[]; tracks?: Track[]; studies?: StudyLink[] }>("knowledge/qa")
      .then(({ reviews, threads, studies = [], tracks = [] }) => {
        if (!current) return
        const members = new Set(stream.views.find((v) => v.topic.id === topicId)?.materialIds)
        const matches = new Set(threads.filter((t) => t.keys.some((k) => members.has(k))).map((t) => t.id))
        const active = tracks.filter((t) => t.active && (!topicId || matches.has(t.threadId)))
        setTracks(active)
        setQaReviews(topicId ? reviews.filter((r) => matches.has(r.threadId)) : reviews)
        setStudyLinks(studies.filter((s) => !topicId || matches.has(s.threadId) || s.keys.some((k) => members.has(k))).slice(0, 3))
        setQaFailed(false)
      })
      .catch(() => {
        if (current) setQaFailed(true)
      })
    return () => { current = false }
  }, [page, topicId, stream, qaRetry])
  const [failedTopics, setFailedTopics] = useState<string[]>([])
  const [returnTo, setReturnTo] = useState<Destination | null>(() => history.state?.from || null)
  const [compareFocus, setCompareFocus] = useState(() => history.state?.focus || "")
  const [compareQuestion, setCompareQuestion] = useState(() => history.state?.compareQuestion || "")
  const [importResult, setImportResult] = useState<{ count: number; failures: string[] } | null>(null)
  const locationRef = useRef({ page, topicId, returnTo })
  locationRef.current = { page, topicId, returnTo }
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
    try {
      const data = await request<StreamData>("knowledge/stream")
      if (token !== seq.current) return
      setStream(data)
      setCatalog(data.catalog)
      setTopics([
        ...data.views.map((v) => v.topic),
        ...data.failed.map((f) => ({ ...f, question: "", revision: 0, keywords: [], feeds: [] })),
      ])
      setFailedTopics(data.failed.map((x) => x.id))
      setError("")
    } catch (e) {
      if (token !== seq.current) return
      setStream(null)
      setError(problem(e))
      setFailedTopics(["全部关注"])
    } finally {
      if (token === seq.current) {
        setLoaded(true)
      }
    }
  }, [])
  const retryTopic = async (_id: string) => {
    await load()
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
      setReturnTo(history.state?.from || null)
      setCompareFocus(history.state?.focus || "")
      setCompareQuestion(history.state?.compareQuestion || "")
      setPage(p)
      setPublicId(publicRoute())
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
    history.pushState(state, "", "#" + p + (id ? "/" + encodeURIComponent(id) : ""))
    setPage(p)
    setPublicId(null)
    setTopicId(id)
    setReturnTo(state.from || null)
    if (p === "answer") {
      setAskIds(state.ids || [])
      setAskQuestion(state.question || "")
    }
    if (p === "compare") {
      setCompareIds(state.ids || [])
      setCompareFocus(state.focus || "")
      setCompareQuestion(state.compareQuestion || "")
    }
    if (p === "concepts") setConceptName(state.name || "")
    setPanel(undefined)
    window.scrollTo(0, 0)
    if (state.scroll) window.requestAnimationFrame(() => window.scrollTo(0, state.scroll))
  }
  const chooseFocus = (id: string) => {
    if (page === "graph") {
      const previous = returnTo?.page === "vault" ? "vault" : "inbox"
      go("graph", id, { from: { page: previous, id, state: {} } })
    } else go(page === "vault" ? "vault" : "inbox", id)
  }
  const current = (): Destination => ({
    page,
    id: topicId,
    state: { ...history.state, scroll: window.scrollY },
  })
  const back = () => (returnTo ? go(returnTo.page, returnTo.id, returnTo.state) : go("inbox", topicId))
  const backLabel =
    returnTo?.page === "space"
      ? `返回${topics.find((t) => t.id === returnTo.id)?.name || "关注"}`
      : returnTo?.page === "concepts"
        ? "返回概念沿革"
        : returnTo?.page === "graph"
          ? "返回研究脉络"
          : returnTo?.page === "inbox"
            ? "返回动态"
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
  const openPublic = (studyId = "", replace = false) => {
    const from = publicId === null ? current() : returnTo
    const url = "#answer/" + encodeURIComponent(topicId) + "/public" + (studyId ? "/" + studyId : "")
    if (replace) history.replaceState({ from }, "", url)
    else history.pushState({ from }, "", url)
    setReturnTo(from)
    setError("")
    setPage("answer")
    setPublicId(studyId)
    window.scrollTo(0, 0)
  }
  const ask = (ids: string[], question: string) => {
    go("answer", topicId, { ids: ids.slice(0, 100), question, from: current() })
  }
  const compare = (ids: string[], focus = "", question = "", conceptName = "") => {
    const from = current()
    if (from.page === "concepts" && conceptName) from.state = { ...from.state, name: conceptName }
    go("compare", topicId, { ids: ids.slice(0, 4), focus, compareQuestion: question, from })
  }
  const concept = (name?: string) => {
    go("concepts", topicId, { name: name || "", from: current() })
  }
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
    if (!t.feeds.length) {
      setError("请先在关注设置中选择订阅来源。")
      return
    }
    setPending(t.id)
    setError("")
    try {
      const r = await request<{ addedCandidates: number; errors: { id: string; error: string }[] }>(
        "knowledge/topic/refresh",
        { id: t.id, revision: t.revision },
      )
      await load()
      notify(
        `新增 ${r.addedCandidates} 条候选` + (r.errors.length ? ` · ${r.errors.length} 个来源未完整更新` : ""),
      )
    } catch (e) {
      setError(problem(e))
    } finally {
      setPending("")
    }
  }
  async function updateAll() {
    if (failedTopics.length) {
      setError("部分关注未能读取，请先重试，再更新全部来源。")
      return
    }
    const ids = [...new Set(topics.flatMap((t) => t.feeds))]
    if (!ids.length) {
      setError("尚未为关注配置订阅来源，请先打开关注设置。")
      return
    }
    setPending("sync")
    setError("")
    try {
      const result = await request<Sync>("sync", { ids })
      await load()
      if (result.errors.length)
        setError(
          `新增 ${result.added} 篇报道；${result.errors.length} 个来源更新失败：${result.errors.map((e) => `${e.id} · ${e.error}`).join("；")}`,
        )
      else notify(`新增 ${result.added} 篇报道`)
    } catch (e) {
      setError(problem(e))
    } finally {
      setPending("")
    }
  }
  async function setFollowing(t: { id: string; name: string; revision: number }, following: boolean) {
    if (pending) return
    if (
      !following &&
      !window.confirm(`取消关注「${t.name}」？已收录的资料和研究判断会保留，可在添加关注中重新关注。`)
    )
      return
    setPending("follow:" + t.id)
    setError("")
    try {
      const result = await request<{ ok: boolean }>("knowledge/topic/follow", {
        id: t.id,
        revision: t.revision,
        following,
      })
      if (!result.ok) throw new Error("关注状态未更新，请重试。")
      const now = locationRef.current
      if (!following && now.topicId === t.id) {
        const destination = now.page === "vault" || now.returnTo?.page === "vault" ? "vault" : "inbox"
        go(destination)
      }
      if (following) {
        setModal(null)
        if (!now.topicId || now.topicId === t.id) go(now.page === "vault" ? "vault" : "inbox", t.id)
      }
      await load()
      notify(following ? "已重新关注，原资料和判断已保留" : "已取消关注，资料和判断仍保留")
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
      go("inbox", r.topic.id)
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
      notify("已关联关注")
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
  const selectedView = stream?.views.find((v) => v.topic.id === topicId)
  const memberIds = new Set(selectedView?.materialIds)
  const scopedCatalog: Catalog = topicId
    ? {
        items: catalog.items.filter((i) => memberIds.has(i.id)),
        archived: [],
        edges: catalog.edges.filter(([a, b]) => memberIds.has(a) && memberIds.has(b)),
      }
    : catalog
  return (
    <>
      <aside className={"fixed inset-y-0 left-0 z-10 border-r bg-neutral-50 " + (collapsed ? "w-16" : "w-60")}>
        <div className="flex h-full flex-col p-3">
          <div className={"flex items-center gap-2 px-2 py-3 " + (collapsed ? "flex-col" : "")}>
            <button
              onClick={() => go("inbox", topicId)}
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
              className="nav-item aria-[current=page]:bg-neutral-200"
              aria-current={page === "inbox" ? "page" : undefined}
              onClick={() => go("inbox", topicId)}
              title="动态"
            >
              <BookOpenText />
              {!collapsed && "动态"}
            </button>
            <button
              className="nav-item aria-[current=page]:bg-neutral-200"
              aria-current={page === "vault" ? "page" : undefined}
              onClick={() => go("vault", topicId)}
              title="知识库"
            >
              <LibraryBig />
              {!collapsed && "知识库"}
            </button>
            <button
              className="nav-item mt-2 !h-9 !text-sm text-neutral-500"
              onClick={() => openModal("add")}
              title="添加资料"
            >
              <Plus />
              {!collapsed && "添加资料"}
            </button>
            {!collapsed && (
              <>
                <div className="mt-6 flex items-center justify-between px-3 text-xs text-neutral-500">
                  关注
                  <button aria-label="添加关注" onClick={() => openModal("topic")}>
                    <Plus size={16} />
                  </button>
                </div>
                {topics.map((t) => (
                  <div key={t.id} className="group relative mt-1 min-w-0">
                    <button
                      className="nav-item min-w-0 pr-10 aria-[current=true]:bg-neutral-200"
                      title={t.name}
                      aria-current={topicId === t.id ? "true" : undefined}
                      onClick={() => chooseFocus(t.id)}
                    >
                      <span className="min-w-0 flex-1 truncate">{t.name}</span>
                    </button>
                    <button
                      type="button"
                      aria-label={"取消关注 " + t.name}
                      title="取消关注（资料和判断保留）"
                      disabled={!!pending || failedTopics.includes(t.id)}
                      onClick={() => void setFollowing(t, false)}
                      className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-neutral-500 opacity-0 hover:bg-neutral-300 hover:text-neutral-900 focus:opacity-100 focus-visible:outline-2 group-hover:opacity-100 group-focus-within:opacity-100 disabled:cursor-not-allowed"
                    >
                      <UserMinus size={15} />
                    </button>
                  </div>
                ))}
                {topicId && (
                  <button className="nav-item text-neutral-500" onClick={() => chooseFocus("")}>
                    清除关注筛选
                  </button>
                )}
              </>
            )}
          </nav>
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
              关注读取失败，结果可能不完整。{" "}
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
              {page === "vault" && !stream ? (
                <div role="alert">
                  知识库暂不可用。
                  <Button variant="outline" size="sm" onClick={() => void load()}>
                    重试
                  </Button>
                </div>
              ) : page === "vault" && topicId && !selectedView ? (
                <div role="alert">
                  关注资料暂不可用，请重试。
                  <Button variant="outline" size="sm" onClick={() => void retryTopic(topicId)}>
                    重试
                  </Button>
                </div>
              ) : (
                page === "vault" && (
                  <Vault
                    headerActions={
                      <div className="flex min-w-0 flex-wrap items-center justify-end gap-1.5">
                        {selectedView && (
                          <span
                            className="mr-2 max-w-52 truncate text-sm text-neutral-600"
                            title={selectedView.topic.name}
                          >
                            关注：{selectedView.topic.name}
                          </span>
                        )}
                        {(!!topicId || !!scopedCatalog.items.length || !!scopedCatalog.archived.length) && (
                          <Button size="sm" onClick={() => openPublic()}>
                            从问题开始
                          </Button>
                        )}
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => go("graph", topicId, { from: current() })}
                        >
                          研究脉络
                        </Button>
                        {topicId && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => go("space", topicId, { from: current() })}
                          >
                            研究判断与关注设置
                          </Button>
                        )}
                        <Button variant="ghost" size="sm" onClick={() => concept()}>
                          概念沿革
                        </Button>
                      </div>
                    }
                    key={topicId}
                    scoped={!!topicId}
                    minimal
                    catalog={scopedCatalog}
                    open={setPanel}
                    refresh={async () => {
                      await load()
                    }}
                    notify={notify}
                    ask={(ids) => ask(ids, "")}
                    compare={compare}
                    news={[]}
                    onStudy={() => openPublic()}
                    goNews={() => go("inbox", topicId)}
                    story={() => {}}
                    space={space}
                    setSpace={setSpace}
                    onAdd={() => openModal("add")}
                  />
                )
              )}
              {page === "inbox" && topicId && !selectedView && (
                <div role="alert">
                  关注不存在或读取失败。
                  <Button variant="outline" size="sm" onClick={() => void load()}>
                    重试
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => go("inbox")}>
                    清除筛选
                  </Button>
                </div>
              )}
              {page === "inbox" && stream && (!topicId || selectedView) && (
                <>
                {tracks.length > 0 && (
                  <section className="mb-6 border-b border-neutral-200 pb-4" aria-label="追踪中的问题">
                    <h2 className="mb-2 text-xs text-neutral-500">追踪中的问题</h2>
                    {tracks.map((track) => (
                      <button key={track.turnId} className="flex w-full items-center gap-4 rounded-lg py-2 text-left text-sm hover:bg-neutral-50"
                        onClick={() => go("answer", topicId, { threadId: track.threadId, trackingTurn: track.turnId, from: current() })}>
                        <span className="min-w-0 flex-1 truncate">{track.question}</span>
                        <span className="shrink-0 text-xs text-neutral-500">
                          {track.stale ? "旧依据已变化" : track.changed ? `${track.changed} 份资料待复核` : "暂无新资料"}
                        </span>
                      </button>
                    ))}
                  </section>
                )}
                {studyLinks.length > 0 && (
                  <section className="mb-6 border-b border-neutral-200 pb-4" aria-label="近期研究">
                    <h2 className="mb-2 text-xs text-neutral-500">近期研究</h2>
                    {studyLinks.map((study) => (
                      <button key={study.turnId} className="flex w-full items-baseline gap-4 py-1.5 text-left text-sm hover:underline"
                        onClick={() => go("answer", topicId, { threadId: study.threadId, from: current() })}>
                        <span className="shrink-0 text-neutral-500">{study.stale ? "依据有变化" :
                          { revised: "认识有变化", retained: "暂维持原结论", uncertain: "尚不确定" }[study.status]}</span>
                        <span className="truncate">{study.question}</span>
                      </button>
                    ))}
                  </section>
                )}
                {qaFailed ? (
                  <Button variant="ghost" size="sm" onClick={() => setQaRetry((n) => n + 1)}>
                    未能读取复核提醒，点击重试
                  </Button>
                ) : qaReviews.length > 0 && (
                  <section className="mb-8 rounded-2xl bg-neutral-50 px-5 py-4" aria-label="待复核的回答">
                    <h2 className="text-sm font-medium">待复核的回答</h2>
                    {qaReviews.map((item) => (
                      <button
                        key={`${item.threadId}:${item.turnId}:${item.index}`}
                        className="mt-3 block w-full text-left text-sm [overflow-wrap:anywhere] hover:underline"
                        onClick={() => go("answer", topicId, {
                          threadId: item.threadId, review: { turnId: item.turnId, index: item.index }, from: current(),
                        })}
                      >
                        <span>{item.query}</span>
                        <span className="ml-2 text-neutral-500">
                          {item.changes.map((change) => change.title).join("、")} · 查看变化 →
                        </span>
                      </button>
                    ))}
                  </section>
                )}
                <ActivityFeed
                  startStudy={() => openPublic()}
                  key={topicId}
                  data={stream}
                  focus={topicId}
                  open={setPanel}
                  research={(id) => go("space", id, { from: current() })}
                  trace={(center) => go("graph", topicId, { from: current(), center })}
                  action={action}
                  pending={pending}
                  update={update}
                  updateAll={updateAll}
                  manage={(id) => go("space", id, { from: current(), settings: true })}
                  add={() => openModal("topic")}
                  selectFocus={(id) => go("inbox", id)}
                />
                </>
              )}
              {page === "space" && !topicId && (
                <div role="alert" className="text-sm text-neutral-600">
                  关注地址无效。{" "}
                  <Button variant="outline" size="sm" onClick={() => go("vault")}>
                    返回知识库
                  </Button>
                </div>
              )}
              {page === "space" && topicId && !selectedView && (
                <div role="alert">
                  关注不存在、已取消关注或读取失败。
                  <Button variant="outline" size="sm" onClick={() => void load()}>
                    重试
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => go("inbox")}>
                    返回动态
                  </Button>
                </div>
              )}
              {page === "space" && topicId && selectedView && (
                <>
                  <Button variant="ghost" className="mb-4" onClick={back}>
                    {returnTo ? backLabel : "返回动态"}
                  </Button>
                  <ResearchSpace
                    topicId={topicId}
                    initialSettings={!!history.state?.settings}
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
                </>
              )}
              {page === "answer" && publicId !== null && (
                <Suspense fallback={<p role="status">正在读取研究记录…</p>}>
                  <PublicStudy
                    key={publicId}
                    studyId={publicId}
                    terraAvailable={library.generators.includes("OpenAI · gpt-6.1-terra")}
                    generator={options.generator}
                    openModelSettings={() => openModal("models")}
                    back={() => returnTo ? back() : go("vault", topicId)}
                    backLabel={backLabel}
                    navigate={openPublic}
                  />
                </Suspense>
              )}
              {page === "answer" && publicId === null && (
                <>
                  <h1 className="mx-auto mb-6 max-w-[760px] text-3xl font-medium">知识问答</h1>
                  <KnowledgeAsk
                    catalog={scopedCatalog}
                    ids={askIds}
                    choose={(ids) => {
                      setAskIds(ids)
                      history.replaceState({ ...history.state, ids }, "")
                    }}
                    open={setPanel}
                    back={back}
                    backLabel={backLabel}
                    settings={sets}
                    initialQuery={askQuestion}
                    threadId={history.state?.threadId || linkedThread()}
                    onResearchSaved={refresh}
                    review={history.state?.review}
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
                    catalog={scopedCatalog}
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
              {page === "graph" && topicId && !selectedView && (
                <div role="alert">
                  关注不存在或读取失败。
                  <Button variant="outline" size="sm" onClick={() => void load()}>
                    重试
                  </Button>
                  <Button variant="ghost" size="sm" onClick={back}>
                    返回
                  </Button>
                </div>
              )}
              {page === "graph" && stream && (!topicId || selectedView) && (
                <TraceView
                  generators={library.generators}
                  generator={options.generator}
                  openModels={() => openModal("models")}
                  data={stream}
                  focus={topicId}
                  center={history.state?.center || ""}
                  open={setPanel}
                  research={(id) => go("space", id, { from: current() })}
                  back={back}
                  ask={(ids) => ask(ids, "")}
                  selectFocus={(id) => go("graph", id, { ...history.state })}
                />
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
            items={scopedCatalog.items}
            edges={scopedCatalog.edges}
            spaces={spacesOf(scopedCatalog.items)}
            initialSpace="默认空间"
            onClose={() => setPanel(undefined)}
            onChanged={async () => {
              await load()
              setRefreshToken((x) => x + 1)
            }}
            onAsk={(id) => ask([id], "")}
            onCompare={(id) => compare([id], id)}
            onTrace={(id) => go("graph", topicId, { from: current(), center: "item:" + id })}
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
              {modal === "add" ? "添加资料" : modal === "topic" ? "添加关注" : "关联关注"}
            </DialogTitle>
            <DialogDescription>
              {modal === "add"
                ? "文本型 PDF 每份上限 40 MiB，TXT 和 Markdown 每份上限 10 MiB。"
                : modal === "topic"
                  ? "创建后可配置关键词和来源。"
                  : "选择要关联当前资料的关注。"}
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
                  aria-label="关注名称"
                  placeholder="关注名称，例如机器人抓取"
                  maxLength={64}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                />
                <Input
                  aria-label="关注问题（可选）"
                  placeholder="关注的问题（可选）"
                  value={newQuestion}
                  onChange={(e) => setNewQuestion(e.target.value)}
                />
                <Button disabled={!!pending || !newName.trim()} onClick={() => void create()}>
                  创建关注
                </Button>
                {!!stream?.unfollowed?.length && (
                  <div className="mt-2 border-t pt-4">
                    <p className="mb-2 text-sm font-medium">重新关注</p>
                    <p className="mb-2 text-xs text-neutral-500">恢复原有关注，资料和判断继续保留。</p>
                    <div className="max-h-44 space-y-1 overflow-y-auto">
                      {stream.unfollowed.map((t) => (
                        <div key={t.id} className="flex min-w-0 items-center gap-2 py-1">
                          <span className="min-w-0 flex-1 break-all text-sm">{t.name}</span>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={!!pending}
                            onClick={() => void setFollowing(t, true)}
                            aria-label={"重新关注 " + t.name}
                          >
                            重新关注
                          </Button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="grid gap-2">
                {topics.map((t) => (
                  <Button
                    key={t.id}
                    variant="outline"
                    className="h-auto whitespace-normal break-all"
                    disabled={!!pending}
                    onClick={() => void linkTopic(t)}
                  >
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
              订阅来源由各关注分别配置，可进入关注后点击「关注设置」。模型和检索设置适用于知识问答与对照。
            </DialogDescription>
            <div className="flex max-h-64 flex-wrap gap-2 overflow-y-auto">
              {topics.map((t) => (
                <Button
                  key={t.id}
                  variant="outline"
                  onClick={() => {
                    setModal(null)
                    go("space", t.id, { from: current(), settings: true })
                  }}
                >
                  前往 {t.name}
                </Button>
              ))}
              <Button variant="outline" onClick={() => openModal("models")}>
                模型与检索
              </Button>
            </div>
            <Suspense fallback={<p className="text-sm text-neutral-500">载入插件设置…</p>}>
              <PluginKernels />
            </Suspense>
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
