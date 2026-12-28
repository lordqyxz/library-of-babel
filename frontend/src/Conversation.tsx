import { useEffect, useRef, useState } from "react"
import { ArrowUp, LoaderCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"
import { cloudName, problem, request } from "./desk"
import type { Catalog, KnowledgeDetail } from "./knowledge"
import type { ResearchProps } from "./Research"
import { ResearchResult } from "./ResearchResult"
import { Tracking, type Track } from "./Tracking"
import { DomainStudy } from "./DomainStudy"
import type { Study } from "./ResearchResult"

type Evidence = { id: string; revision: number; title: string; page: number | null; excerpt: string; published?: string | null }
type Claim = {
  text: string
  kind: "fact" | "inference" | "excerpt"
  evidence: Evidence[]
  confirmed: boolean
  needsReview: boolean
  superseded?: boolean
  canResolveReview?: boolean
}
type Turn = {
  id: string
  query: string
  status: "answered" | "insufficient" | "clarify" | "conflict"
  message: string
  claims: Claim[]
  method: string
  generator: string
  warnings: string[]
  created: string
  studies?: Study[]
  reviewOf?: string
  reviewSource?: QAReview
  reviewResolved?: boolean
  canKeepOriginal?: boolean
  keptOriginal?: boolean
  assessment?: "conditional" | "updated" | "conflict" | ""
}
type Thread = { id: string; keys: string[]; versions: Record<string, number>; turns: Turn[]; stale: boolean }
type Change = { id: string; title: string; revision: number; kind: "updated" | "archived" | "new"; published?: string | null }
export type QAReview = {
  threadId: string
  turnId: string
  index: number
  query: string
  text: string
  reason: string
  changes: Change[]
  draftId?: string
}
type Listing = {
  tracks?: Track[]
  threads: { id: string; title: string; updated: string; keys: string[]; stale: boolean; isReview: boolean }[]
  reviews: QAReview[]
}
type Props = {
  catalog: Catalog
  ids: string[]
  choose: (ids: string[]) => void
  open: (id: string) => void
  back: () => void
  settings: ResearchProps
  initialQuery?: string
  backLabel?: string
  threadId?: string
  review?: { turnId: string; index: number }
  onResearchSaved?: () => void
}

const publicationDate = (value?: string | null) => {
  const match = typeof value === "string" ? value.match(/^(\d{4}-\d{2}-\d{2})(?:$|[T ])/): null
  return match ? match[1] : ""
}

export function Conversation({
  catalog,
  ids,
  choose,
  back,
  settings,
  initialQuery = "",
  backLabel,
  threadId,
  review,
  onResearchSaved,
}: Props) {
  const [thread, setThread] = useState<Thread | null>(null)
  const [listing, setListing] = useState<Listing>({ threads: [], reviews: [] })
  const listingRequest = useRef(0)
  const [query, setQuery] = useState(initialQuery)
  const [picker, setPicker] = useState(false)
  const [keyword, setKeyword] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [selectedReview, setSelectedReview] = useState<{ turnId: string; index: number } | undefined>(review)
  const submitting = useRef(false)
  const historyMenu = useRef<HTMLDetailsElement>(null)
  const latestReply = useRef<HTMLDivElement>(null)
  const citationMark = useRef<HTMLElement>(null)
  const scrollNext = useRef(false)
  const persistThread = (id?: string, selected?: { turnId: string; index: number }) => {
    if (location.hash.split("/")[0] === "#answer") {
      const scope = location.hash.split("/")[1] || ""
      history.replaceState(
        { ...history.state, threadId: id, review: selected, ...(id ? {} : { question: "" }) },
        "",
        id ? `#answer/${scope}/${id}` : (scope ? `#answer/${scope}` : "#answer"),
      )
    }
  }
  const evidenceRequest = useRef(0)
  const [citation, setCitation] = useState<{
    evidence: Evidence
    item?: KnowledgeDetail
    error?: string
  } | null>(null)
  const showCitation = async (evidence: Evidence) => {
    const token = ++evidenceRequest.current
    setCitation({ evidence })
    try {
      const data = await request<{ versions: KnowledgeDetail[] }>(
        "knowledge/history?id=" + encodeURIComponent(evidence.id),
      )
      const item = data.versions.find((v) => v.revision === evidence.revision)
      if (token === evidenceRequest.current)
        setCitation({ evidence, item, error: item ? undefined : "所引用的版本不可用。" })
    } catch (e) {
      if (token === evidenceRequest.current) setCitation({ evidence, error: problem(e) })
    }
  }
  const selected = catalog.items.filter((i) => ids.includes(i.id))
  const refreshList = async () => {
    const requestId = ++listingRequest.current
    try {
      const data = await request<Listing>("knowledge/qa")
      if (requestId === listingRequest.current) setListing(data)
    } catch (e) {
      if (requestId === listingRequest.current) throw e
    }
  }
  const load = async (id: string, selected?: { turnId: string; index: number }) => {
    if (submitting.current) return
    submitting.current = true
    setBusy(true)
    setError("")
    try {
      const data = await request<{ thread: Thread }>("knowledge/qa?id=" + encodeURIComponent(id))
      setThread(data.thread)
      persistThread(data.thread.id, selected)
    } catch (e) {
      setError(problem(e))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }
  useEffect(() => {
    void refreshList().catch((e) => setError(problem(e)))
    if (threadId) void load(threadId, review)
  }, [threadId])
  const permission = () => {
    const cloud = cloudName(settings.generator)
    return (
      !cloud ||
      window.confirm(
        `将问题、必要的历史问题与所选资料发送至 ${cloud}。短资料可能全文发送；复核时也会发送所需的新材料。同意后才会发送，最多进行两次推理。继续吗？`,
      )
    )
  }
  const ask = async (text: string) => {
    if (!text.trim() || submitting.current || busy || thread?.stale || (!thread && !selected.length)) return
    submitting.current = true
    if (!permission()) {
      submitting.current = false
      return
    }
    setBusy(true)
    setError("")
    try {
      const data = await request<{ thread: Thread }>("knowledge/qa/ask", {
        query: text.trim(),
        keys: thread?.keys || selected.map((i) => i.id),
        versions: thread?.versions || Object.fromEntries(selected.map((i) => [i.id, i.revision])),
        method: settings.method,
        limit: settings.limit,
        generator: settings.generator,
        cloudConfirmed: !!cloudName(settings.generator),
        ...(thread ? { threadId: thread.id, parentId: thread.turns.at(-1)?.id } : {}),
      })
      scrollNext.current = true
      setThread(data.thread)
      persistThread(data.thread.id)
      setQuery((draft) => (draft === text ? "" : draft))
      // The answer fixes the parent turn. A slow sidebar refresh must not
      // swallow Enter on the next question, or overwrite a newer list.
      void refreshList().catch((e) => setError("回答已保存，会话列表更新失败。" + problem(e)))
    } catch (e) {
      setError(problem(e))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }
  const runStudy = async (turn: Turn) => {
    if (!thread || submitting.current || busy) return
    if (!settings.generator) {
      setError("请先在设置中选择生成模型，再进行主动研究。")
      return
    }
    if (!window.confirm(`主动研究将把本轮问题、旧结论、所选资料的必要片段和新摘要交给所选模型（${settings.generator}）；公开文献服务会收到检索词及公开论文编号。最多进行三次推理、检索 16 篇公开摘要。结果和实际引用的资料将自动保存在本机，不改写原文和个人判断。继续吗？`)) return
    submitting.current = true
    setBusy(true)
    setError("")
    try {
      const data = await request<{ thread: Thread }>("knowledge/qa/research", {
        threadId: thread.id, turnId: turn.id, generator: settings.generator, cloudConfirmed: true,
        expectedVersion: turn.studies?.at(-1)?.version ?? 0,
      })
      setThread(data.thread)
      onResearchSaved?.()
      await refreshList()
    } catch (e) {
      setError(`主动研究未完成：${problem(e)}。请检查主动研究插件是否启用及模型设置，然后刷新对话后重试。`)
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }
  const runReview = async (item: QAReview) => {
    if (submitting.current || busy) return
    submitting.current = true
    if (!permission()) {
      submitting.current = false
      return
    }
    setBusy(true)
    setError("")
    try {
      const data = await request<{ thread: Thread }>("knowledge/qa/review", {
        threadId: item.threadId,
        autoReview: true,
        turnId: item.turnId,
        index: item.index,
        method: settings.method,
        limit: settings.limit,
        generator: settings.generator,
        cloudConfirmed: !!cloudName(settings.generator),
        changes: item.changes.map(({ id, revision, kind }) => ({ id, revision, kind })),
      })
      scrollNext.current = true
      setThread(data.thread)
      persistThread(data.thread.id)
      setSelectedReview(undefined)
      await refreshList()
    } catch (e) {
      setError(problem(e))
      try {
        await refreshList()
      } catch {
        /* 保留原始错误 */
      }
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }
  useEffect(() => {
    if (!scrollNext.current) return
    scrollNext.current = false
    requestAnimationFrame(() => latestReply.current?.scrollIntoView({ behavior: "instant", block: "end" }))
  }, [thread])
  useEffect(() => {
    if (citation?.item) requestAnimationFrame(() => citationMark.current?.scrollIntoView({ block: "center" }))
  }, [citation])
  const cleanReason = (reason: string) => reason.replace(/\b(?:id|name):[^\s；，、]+/gi, "来源线索")
  const activeReview = listing.reviews.find(
    (r) =>
      r.threadId === thread?.id && r.turnId === selectedReview?.turnId && r.index === selectedReview?.index,
  )
  return (
    <section className="mx-auto max-w-[760px]">
      <div className="mb-6 flex flex-wrap items-center gap-2">
        <Button variant="ghost" size="sm" onClick={back}>
          {backLabel || "返回知识库"}
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() => {
            setThread(null)
            persistThread()
            setSelectedReview(undefined)
            setQuery("")
            setError("")
          }}
        >
          新对话
        </Button>
        <details ref={historyMenu} className="relative text-sm">
          <summary className="cursor-pointer rounded-md px-3 py-2 hover:bg-neutral-100">
            历史对话 ({listing.threads.length})
          </summary>
          <div className="absolute z-10 mt-1 max-h-64 w-80 overflow-auto rounded-lg border bg-white p-2 shadow-lg">
            {listing.threads.length ? (
              listing.threads.map((t) => (
                <button
                  key={t.id}
                  className="block w-full rounded p-2 text-left hover:bg-neutral-100"
                  onClick={() => {
                    setSelectedReview(undefined)
                    if (historyMenu.current) historyMenu.current.open = false
                    void load(t.id)
                  }}
                >
                  {t.title || "未命名对话"}
                  {t.isReview && <span className="ml-2 text-xs text-neutral-500">复核</span>}
                  {t.stale && <span className="ml-2 text-amber-700">资料已变化</span>}
                  <span className="block text-xs text-neutral-500">{t.updated?.slice(0, 10)}</span>
                </button>
              ))
            ) : (
              <p className="p-2 text-neutral-500">暂无历史对话</p>
            )}
          </div>
        </details>
      </div>
      <div className="mb-6 text-sm">
        {thread ? (
          <>
            <details className="text-neutral-600">
              <summary className="cursor-pointer text-xs">固定资料 · {thread.keys.length} 份</summary>
              <p className="mt-2 leading-6">
                {thread.keys
                  .map(
                    (id) =>
                      `${[...catalog.items, ...catalog.archived].find((i) => i.id === id)?.title || "资料"} · v${thread.versions[id]}`,
                  )
                  .join("、")}
              </p>
            </details>
            {thread.stale && (
              <p className="mt-2 text-amber-700">
                资料版本已变化。原对话仍可查看；请新建对话使用当前版本，或从待复核入口检查变化。
              </p>
            )}
          </>
        ) : (
          <>
            <div className="flex items-center gap-2">
              <strong className="font-medium">
                已选 {selected.length} / {catalog.items.length} 条知识
              </strong>
              <Button variant="outline" size="sm" onClick={() => setPicker(!picker)}>
                {picker ? "完成选择" : "更改范围"}
              </Button>
            </div>
            {picker ? (
              <div className="mt-3">
                <Input
                  placeholder="搜索标题或空间"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                />
                <div className="mt-2 max-h-52 overflow-auto">
                  {catalog.items
                    .filter((i) => (i.title + i.space).toLowerCase().includes(keyword.toLowerCase()))
                    .map((i) => (
                      <label
                        key={i.id}
                        className="flex cursor-pointer items-center gap-3 rounded p-2 hover:bg-neutral-50"
                      >
                        <Checkbox
                          checked={ids.includes(i.id)}
                          disabled={!ids.includes(i.id) && selected.length >= 100}
                          onCheckedChange={() =>
                            choose(ids.includes(i.id) ? ids.filter((k) => k !== i.id) : [...ids, i.id])
                          }
                        />
                        <span>{i.title}</span>
                      </label>
                    ))}
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => choose(selected.length ? [] : catalog.items.slice(0, 100).map((i) => i.id))}
                >
                  {selected.length ? "清空选择" : "选择前 100 条"}
                </Button>
              </div>
            ) : (
              <details className="mt-2 text-xs text-neutral-500">
                <summary className="cursor-pointer">查看所选资料</summary>
                <p className="mt-2 leading-6">
                  {selected.map((i) => i.title).join("、") || "请选择资料后提问。"}
                </p>
              </details>
            )}
          </>
        )}
      </div>
      {activeReview && (
        <section className="mb-8 rounded-2xl bg-neutral-50 p-5 text-sm" aria-label="待复核">
          <h2 className="font-medium">待复核：{activeReview.query}</h2>
          <p className="mt-2">原回答：{activeReview.text}</p>
          <p className="mt-2 text-neutral-600">{cleanReason(activeReview.reason)}</p>
          <ul className="mt-2 list-inside list-disc text-neutral-600">
            {activeReview.changes.map((c, i) => (
              <li key={i}>
                {c.title} · v{c.revision} ·{" "}
                {c.kind === "updated" ? "已更新" : c.kind === "archived" ? "已归档" : "新增"}
                {publicationDate(c.published) && ` · 发表 ${publicationDate(c.published)}`}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-neutral-500">原回答和依据保留，复核将创建独立对话。</p>
          {activeReview.draftId && (
            <Button
              className="mt-3 mr-2"
              size="sm"
              disabled={busy}
              onClick={() => {
                setSelectedReview(undefined)
                void load(activeReview.draftId!)
              }}
            >
              查看复核结果
            </Button>
          )}
          <Button
            className="mt-3"
            variant={activeReview.draftId ? "outline" : "default"}
            size="sm"
            disabled={busy}
            onClick={() => void runReview(activeReview)}
          >
            {activeReview.draftId ? "重新复核" : "开始复核"}
          </Button>
          <Button
            className="mt-3"
            variant="ghost"
            size="sm"
            onClick={() => {
              setSelectedReview(undefined)
              persistThread(thread?.id)
            }}
          >
            暂不复核
          </Button>
        </section>
      )}
      {selectedReview && !activeReview && (
        <p className="mb-4 text-sm text-neutral-500">这条提醒已变化或不再需要复核。请刷新列表查看最新状态。</p>
      )}
      {thread?.turns.map((turn) => (
        <article key={turn.id} aria-label="问答结果" className="mb-9 text-sm">
          <div className="mb-6 flex justify-end">
            <h2 className="max-w-[85%] rounded-[22px] bg-neutral-100 px-5 py-3 text-[15px] font-normal leading-6 [overflow-wrap:anywhere]">
              {turn.query}
            </h2>
          </div>
          {turn.reviewSource && (
            <div className="mb-5 rounded-xl bg-neutral-50 p-4 text-neutral-600">
              <p>原结论：{turn.reviewSource.text}</p>
              <p className="mt-1">变化：{cleanReason(turn.reviewSource.reason)}</p>
              <ul className="mt-1">
                {turn.reviewSource.changes.map((c, i) => (
                  <li key={i}>
                    {c.title} · v{c.revision} ·{" "}
                    {c.kind === "updated" ? "已更新" : c.kind === "archived" ? "已归档" : "新增"}
                    {publicationDate(c.published) && ` · 发表 ${publicationDate(c.published)}`}
                  </li>
                ))}
              </ul>
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                onClick={() => {
                  setSelectedReview(undefined)
                  void load(turn.reviewSource!.threadId)
                }}
              >
                回到原对话
              </Button>
              {turn.keptOriginal && turn.reviewResolved && (
                <span className="ml-2 text-xs text-neutral-500">已保留原结论</span>
              )}
            </div>
          )}
          {!!turn.studies?.length && <ResearchResult studies={turn.studies} showCitation={showCitation} />}
          <details className={turn.studies?.length ? "mt-4" : ""} open={turn.studies?.length ? undefined : true}>
            <summary className={turn.studies?.length ? "cursor-pointer text-xs text-neutral-500" : "hidden"}>查看原回答</summary>
            <div className={turn.studies?.length ? "mt-3" : ""}>
          {(turn.status !== "answered" ||
            !turn.claims.length ||
            ![
              "找到可能相关的原文，请结合上下文核对。",
              "以下内容依据所选资料整理，请查看引用上下文。",
            ].includes(turn.message)) && <p className="whitespace-pre-wrap leading-7">{turn.message}</p>}
          <p className="mt-2 text-xs text-neutral-400">
            {turn.generator
              ? `${turn.status === "answered" || turn.status === "conflict" ? "模型" : "配置模型"}：${turn.generator}`
              : turn.status === "answered"
                ? "本机摘录"
                : "本机检索"}{" "}
            ·{" "}
            {({ bm25: "关键词检索 · BM25", vector: "向量检索", hybrid: "混合检索" } as Record<string, string>)[
              turn.method
            ] || turn.method}
          </p>
          {turn.assessment && (
            <p className="mt-2 text-xs text-neutral-500">
              {({ conditional: "适用条件不同", updated: "结论随时间变化", conflict: "来源有分歧" } as const)[turn.assessment]}
            </p>
          )}
          {turn.status !== "answered" && !(turn.status === "conflict" && turn.assessment === "conflict") && (
            <p className="mt-2 text-xs text-neutral-500">
              {turn.status === "insufficient"
                ? "依据不足"
                : turn.status === "clarify"
                  ? "需要澄清"
                  : "存在冲突"}
            </p>
          )}
          {turn.claims.map((claim, index) => (
            <div key={index} className="mt-4">
              <p className="leading-7">{claim.text}</p>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-500">
                <span>
                  {claim.kind === "fact" ? "事实" : claim.kind === "excerpt" ? "摘录" : "推断"}
                  {claim.confirmed ? " · 已确认" : ""}
                  {claim.superseded ? " · 已被复核" : ""}
                </span>
                {claim.evidence.map((e, i) => (
                  <details key={i} className="relative text-neutral-600">
                    <summary className="cursor-pointer text-xs">
                      查看引用片段{claim.evidence.length > 1 ? ` ${i + 1}` : ""}
                    </summary>
                    <blockquote className="mt-2 max-w-xl rounded-xl bg-neutral-50 p-3 text-sm">
                      <button
                        className="text-left underline underline-offset-4"
                        onClick={() => void showCitation(e)}
                      >
                        {e.title} · v{e.revision}
                        {e.page != null && e.page > 0 ? ` · 第 ${e.page} 页` : ""}
                        {publicationDate(e.published) && ` · 发表 ${publicationDate(e.published)}`}
                      </button>
                      <p className="mt-1 whitespace-pre-wrap leading-6">“{e.excerpt}”</p>
                    </blockquote>
                  </details>
                ))}
                {claim.needsReview &&
                  listing.reviews.some(
                    (r) => r.threadId === thread.id && r.turnId === turn.id && r.index === index,
                  ) && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-auto p-0 text-xs"
                      onClick={() => {
                        const selected = { turnId: turn.id, index }
                        setSelectedReview(selected)
                        persistThread(thread.id, selected)
                      }}
                    >
                      待复核
                    </Button>
                  )}
              </div>
            </div>
          ))}
            </div>
          </details>
          <Button variant="ghost" size="sm" className="mt-3 px-0 text-xs text-neutral-500" disabled={busy} onClick={() => void runStudy(turn)}>
            {turn.studies?.length ? "再次主动研究 · 联网" : "主动研究 · 联网"}
          </Button>
          {turn.claims.some((c) => c.evidence.length) && turn.status !== "conflict" && (
            <Tracking threadId={thread.id} turnId={turn.id} generator={settings.generator}
              busy={busy} stale={thread.stale} showCitation={showCitation}
              autoOpen={history.state?.trackingTurn === turn.id}
              initial={listing.tracks?.find((t) => t.threadId === thread.id && t.turnId === turn.id)}
              onChange={(track) => {
                listingRequest.current++
                setListing((prev) => ({
                  ...prev, tracks: [track, ...(prev.tracks || []).filter((t) => t.turnId !== track.turnId)],
                }))
              }}
            />
          )}
          <DomainStudy threadId={thread.id} turnId={turn.id} generator={settings.generator} busy={busy} />
          {turn.warnings?.map((w, i) => (
            <p key={i} className="mt-2 text-neutral-500">
              {w}
            </p>
          ))}
        </article>
      ))}
      {busy && (
        <p role="status" className="mb-5 flex items-center gap-2 text-sm text-neutral-500">
          <LoaderCircle className="size-4 animate-spin" />
          正在处理…
        </p>
      )}
      <div ref={latestReply} />
      {error && (
        <div role="alert" className="mb-4 text-sm text-red-700">
          {error}{" "}
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => {
              void refreshList().catch((e) => setError(problem(e)))
              if (thread) void load(thread.id)
            }}
          >
            刷新后重试
          </Button>
        </div>
      )}
      <Dialog
        open={!!citation}
        onOpenChange={(open) => {
          if (!open) {
            evidenceRequest.current++
            setCitation(null)
          }
        }}
      >
        <DialogContent className="min-w-0 sm:max-w-[720px]">
          <DialogHeader>
            <DialogTitle>{citation?.evidence.title}</DialogTitle>
            <DialogDescription>
              第 {citation?.evidence.revision} 版
              {citation?.evidence.page ? ` · 第 ${citation.evidence.page} 页` : ""}
              {publicationDate(citation?.evidence.published) && ` · 发表 ${publicationDate(citation?.evidence.published)}`}
            </DialogDescription>
          </DialogHeader>
          {citation?.error ? (
            <p role="alert">{citation.error}</p>
          ) : !citation?.item ? (
            <p role="status">正在读取原文…</p>
          ) : (
            (() => {
              const page = citation.evidence.page
              const pages = page ? citation.item.pages.filter((p) => p.page === page) : citation.item.pages
              return (
                <div className="max-h-[55dvh] overflow-auto whitespace-pre-wrap text-sm leading-7">
                  {pages.length ? (
                    pages.map((p) => (
                      <section key={p.page}>
                        {page && <h3 className="font-medium">第 {p.page} 页</h3>}
                        <p>
                          {(() => {
                            const at = p.text.indexOf(citation.evidence.excerpt)
                            return at < 0 ? (
                              p.text
                            ) : (
                              <>
                                {p.text.slice(0, at)}
                                <mark ref={citationMark} className="rounded bg-amber-100 text-inherit">
                                  {citation.evidence.excerpt}
                                </mark>
                                {p.text.slice(at + citation.evidence.excerpt.length)}
                              </>
                            )
                          })()}
                        </p>
                      </section>
                    ))
                  ) : (
                    <p role="alert">所引用的页码在此版本中不可用。</p>
                  )}
                </div>
              )
            })()
          )}
        </DialogContent>
      </Dialog>
      <div className="rounded-[24px] border border-neutral-200 bg-white p-2 shadow-[0_4px_24px_rgba(0,0,0,0.07)]">
        <label htmlFor="qa-query" className="sr-only">
          {thread ? "继续追问" : "输入问题"}
        </label>
        <Textarea
          id="qa-query"
          className="min-h-[72px] resize-y border-0 px-3 py-3 shadow-none focus-visible:ring-0"
          placeholder={thread ? "继续追问…" : "向所选资料提问…"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
              e.preventDefault()
              void ask(query)
            }
          }}
        />
        <div className="flex items-center justify-between px-3 pb-1">
          <span className="text-xs text-neutral-500">
            {settings.generator || "本机摘录"} · {thread ? "使用固定资料版本" : "提交后固定资料版本"}
          </span>
          <Button
            aria-label="提交问题"
            size="icon-sm"
            className="rounded-full"
            disabled={busy || !query.trim() || (!thread && !selected.length) || !!thread?.stale}
            onClick={() => void ask(query)}
          >
            {busy ? <LoaderCircle className="animate-spin" /> : <ArrowUp />}
          </Button>
        </div>
      </div>
    </section>
  )
}
