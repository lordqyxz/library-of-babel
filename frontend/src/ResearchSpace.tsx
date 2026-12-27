import { useCallback, useEffect, useRef, useState } from "react"
import { ArrowRight, BookOpenText, Check, FileText, MessageCircle, Plus, Settings2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Textarea } from "@/components/ui/textarea"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { problem, request } from "./desk"
import type { KnowledgeItem } from "./knowledge"
import { TopicMemory, type Memory, type MemoryEvidence, type MemoryTopic, type TopicId } from "./TopicMemory"
import { reviewRows, type Proposal, type ReviewRow } from "./review"
import { SemanticReview } from "./SemanticReview"
import "./research-space.css"
type Topic = {
  id: string
  name: string
  question: string
  keywords: string[]
  feeds: string[]
  revision: number
  pending: number
  asOf?: string
  refreshErrors?: {
    id: string
    error: string
  }[]
}
type Material = {
  item: KnowledgeItem
  reasons: string[]
}
type Data = {
  topic: Topic
  materials: Material[]
  memories?: Memory[]
  proposals?: Proposal[]
  reviewScope?: { total: number; scanned: number; memoriesTotal?: number; memoriesScanned?: number }
  candidates: {
    id: string
  }[]
}
type Feed = {
  id: string
  name: string
}
type Concept = {
  id: string
  name: string
  aliases: string[]
}
type Props = {
  topicId: string
  initialSettings?: boolean
  refreshToken: number
  open: (id: string) => void
  inbox: (id: string) => void
  ask: (ids: string[], question: string) => void
  compare: (ids: string[]) => void
  concept: (name?: string) => void
  refresh: () => void
  notify: (message: string) => void
  generator: string
  openModelSettings: () => void
}
const date = (value: string) => (value ? value.replace("T", " ").slice(0, 10) : "日期未知")
const sourceLink = (value: string) => {
  try {
    const u = new URL(value)
    return (u.protocol === "http:" || u.protocol === "https:") && !u.username && !u.password
      ? u.href
      : undefined
  } catch {
    return undefined
  }
}
function shortMatch(value?: string) {
  const text = value?.trim() || ""
  if (!text.startsWith("共同线索「") && !text.startsWith("相关系列「")) return ""
  const end = text.indexOf("」")
  return end < 0 ? "" : text.slice(0, end + 1)
}
export function ResearchSpace({
  topicId,
  initialSettings = false,
  refreshToken,
  open,
  inbox,
  ask,
  compare,
  concept,
  refresh,
  notify,
  generator,
  openModelSettings,
}: Props) {
  const [data, setData] = useState<Data | null>(null)
  const [feeds, setFeeds] = useState<Feed[]>([])
  const [concepts, setConcepts] = useState<Concept[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [question, setQuestion] = useState("")
  const [keywords, setKeywords] = useState("")
  const [allowed, setAllowed] = useState<string[]>([])
  const [askText, setAskText] = useState("")
  const [selected, setSelected] = useState<
    {
      id: string
      revision: number
    }[]
  >([])
  const [showAllChanges, setShowAllChanges] = useState(false)
  const [draft, setDraft] = useState<{
    token: number
    memoryId?: string
    memoryRevision?: number
    evidenceId?: string
    evidence?: MemoryEvidence[]
    statement?: string
    reason?: string
    impact?: "initial" | "support" | "limit" | "refute" | "insufficient"
  }>()
  const seq = useRef(0)
  const activeTopic = useRef(topicId)
  activeTopic.current = topicId
  const draftSeq = useRef(0)
  const seenRefresh = useRef(refreshToken)
  const load = useCallback(async () => {
    const marker = ++seq.current
    setError("")
    try {
      const [detail, list, existing] = await Promise.all([
        request<Data>("knowledge/topic?id=" + encodeURIComponent(topicId) + "&compact=1"),
        request<{
          feeds: Feed[]
        }>("knowledge/topics?index=1"),
        request<{
          concepts: Concept[]
        }>("knowledge/concepts"),
      ])
      if (marker !== seq.current) return
      setData(detail)
      setFeeds(list.feeds)
      setConcepts(existing.concepts)
    } catch (e) {
      if (marker === seq.current) setError(problem(e))
    } finally {
      if (marker === seq.current) setLoading(false)
    }
  }, [topicId])
  useEffect(() => {
    seenRefresh.current = refreshToken
    setData(null)
    setLoading(true)
    setEditing(false)
    setSaving(false)
    setSelected([])
    setShowAllChanges(false)
    setAskText("")
    setDraft(undefined)
    void load()
    return () => {
      seq.current++
    }
  }, [load])
  useEffect(() => {
    if (seenRefresh.current === refreshToken) return
    seenRefresh.current = refreshToken
    void load()
  }, [refreshToken, load])
  useEffect(() => {
    if (!data || data.topic.id !== topicId) return
    const versions = new Map(data.materials.map((row) => [row.item.id, row.item.revision]))
    setSelected((old) => old.filter((item) => versions.get(item.id) === item.revision))
  }, [data, topicId])
  const items = data?.materials.map((row) => row.item) || []
  const validSelected = selected.filter((entry) =>
    items.some((item) => item.id === entry.id && item.revision === entry.revision),
  )
  const memories = data?.memories || []
  const ordered = [...memories].sort((a, b) =>
    (b.history[0]?.created || "").localeCompare(a.history[0]?.created || ""),
  )
  const pending = reviewRows(data || {})
  const keywordsContext = (
    data ? [data.topic.name, data.topic.question, ...data.topic.keywords, ...items.map((i) => i.title)] : []
  )
    .join(" ")
    .toLocaleLowerCase()
  const related = concepts.filter((c) =>
    [c.name, ...c.aliases].some(
      (term) => term.length >= 2 && keywordsContext.includes(term.toLocaleLowerCase()),
    ),
  )
  const memoryTopic: MemoryTopic | null = data
    ? {
        id: topicId as TopicId,
        name: data.topic.name,
        revision: data.topic.revision,
        asOf: data.topic.asOf,
        items,
        memories,
      }
    : null
  function startMemory(memoryId?: string, evidenceId?: string) {
    setDraft({ token: ++draftSeq.current, memoryId, evidenceId })
  }
  function review(row: ReviewRow) {
    const prior = row.kind === "memory" ? row.memory.history[0]?.evidence || [] : [row.proposal.evidence]
    setDraft({
      token: ++draftSeq.current,
      memoryId: row.kind === "memory" ? row.memory.id : undefined,
      statement: row.kind === "proposal" ? row.proposal.statement : undefined,
      evidenceId: row.evidence.id,
      evidence: [...prior, row.evidence],
      impact: row.kind === "memory" ? "insufficient" : "initial",
    })
  }
  function adopt(proposal: Proposal) {
    setDraft({
      token: ++draftSeq.current,
      statement: proposal.statement,
      evidenceId: proposal.evidence.id,
      evidence: [proposal.evidence],
      impact: "initial",
    })
  }
  function toggle(item: KnowledgeItem) {
    setSelected((old) =>
      old.some((x) => x.id === item.id)
        ? old.filter((x) => x.id !== item.id)
        : old.length < 4
          ? [...old, { id: item.id, revision: item.revision }]
          : old,
    )
  }
  const openedInitialSettings = useRef(false)
  useEffect(() => {
    if (initialSettings && data && data.topic.id === topicId && !openedInitialSettings.current) {
      openedInitialSettings.current = true
      startSettings()
    }
  }, [initialSettings, data, topicId])
  function startSettings() {
    if (!data) return
    setQuestion(data.topic.question)
    setKeywords(data.topic.keywords.join("\n"))
    setAllowed(data.topic.feeds)
    setError("")
    setEditing(true)
  }
  async function saveSettings() {
    if (!data || saving) return
    const targetTopic = topicId
    setSaving(true)
    setError("")
    try {
      await request("knowledge/topic/settings", {
        id: targetTopic,
        revision: data.topic.revision,
        question: question.trim(),
        keywords: keywords
          .split(/[\n,，]/)
          .map((v) => v.trim())
          .filter(Boolean),
        feeds: allowed,
      })
      if (activeTopic.current !== targetTopic) return
      setEditing(false)
      refresh()
      notify("关注设置已保存")
    } catch (e) {
      if (activeTopic.current === targetTopic) setError(problem(e))
    } finally {
      if (activeTopic.current === targetTopic) setSaving(false)
    }
  }
  function evidence(row: MemoryEvidence) {
    const url = sourceLink(row.url)
    return (
      <div className="rs-evidence" key={`${row.id}:${row.revision}:${row.page}`}>
        <button type="button" title="打开当前材料" onClick={() => open(row.id)} className="rs-text-button">
          {row.title}
        </button>
        <span className="rs-muted">
          {" "}
          · v{row.revision}
          {items.find((item) => item.id === row.id)?.kind === "file" && row.page > 0
            ? ` · 第 ${row.page} 页`
            : ""}{" "}
          · {date(row.published)}
        </span>
        {(row.stale || row.archived) && (
          <span className="rs-warning"> · {row.archived ? "已归档" : "版本已更新"}</span>
        )}
        {row.match && <p className="rs-muted rs-evidence-reason">{row.match}</p>}
        <p className="rs-excerpt">{row.excerpt}</p>
        {url && (
          <a href={url} target="_blank" rel="noopener noreferrer" className="rs-link">
            查看来源 ↗
          </a>
        )}
      </div>
    )
  }
  if (loading || (data && data.topic.id !== topicId))
    return (
      <div className="rs-loading" role="status">
        正在读取研究判断…
      </div>
    )
  if (!data)
    return (
      <div className="rs-loading">
        <p role="alert">{error || "无法读取研究判断。"}</p>
        <Button
          variant="outline"
          className="mt-4 rounded-full"
          onClick={() => {
            setLoading(true)
            void load()
          }}
        >
          重试
        </Button>
      </div>
    )
  return (
    <div className="research-space">
      <header className="rs-header">
        <div>
          <div className="rs-eyebrow">研究判断</div>
          <h1>{data.topic.name}</h1>
          <p className="rs-question">{data.topic.question}</p>
        </div>
        <Button variant="ghost" size="sm" className="rounded-full" onClick={startSettings}>
          <Settings2 />
          关注设置
        </Button>
      </header>
      {error && !editing && (
        <div role="alert" className="rs-error">
          {error}
          <Button variant="outline" size="sm" onClick={() => void load()}>
            重新加载
          </Button>
        </div>
      )}
      {!!data.topic.refreshErrors?.length && (
        <details className="rs-muted rs-refresh-note">
          <summary>上次更新有 {data.topic.refreshErrors.length} 个来源未完全成功</summary>
          <ul>
            {data.topic.refreshErrors.map((row, index) => (
              <li key={row.id + index}>
                {row.id} · {row.error}
              </li>
            ))}
          </ul>
          <button className="rs-link" onClick={() => inbox(topicId)}>
            前往动态查看并重试
          </button>
        </details>
      )}
      <section className="rs-section">
        <div className="rs-section-head">
          <div>
            <h2>主动复核</h2>
            <p className="rs-muted">资料线索供核对，不会自动改写研究者判断。</p>
          </div>
          <div className="flex items-center gap-2">
            <SemanticReview
              topicId={topicId}
              revision={data.topic.revision}
              items={items}
              memories={memories}
              generator={generator}
              refreshToken={refreshToken}
              openSettings={openModelSettings}
              openItem={open}
              useDraft={(value) => setDraft({ token: ++draftSeq.current, ...value })}
            />
            <Button variant="ghost" size="sm" className="rounded-full" onClick={() => inbox(topicId)}>
              动态 {data.topic.pending}
              <ArrowRight />
            </Button>
          </div>
        </div>
        {data.reviewScope && data.reviewScope.scanned < data.reviewScope.total && (
          <p className="rs-muted">
            已检查 {data.reviewScope.scanned} / {data.reviewScope.total} 份材料。
          </p>
        )}
        {data.reviewScope &&
          typeof data.reviewScope.memoriesScanned === "number" &&
          typeof data.reviewScope.memoriesTotal === "number" &&
          data.reviewScope.memoriesScanned < data.reviewScope.memoriesTotal && (
            <p className="rs-muted">
              已检查 {data.reviewScope.memoriesScanned} / {data.reviewScope.memoriesTotal} 条研究者判断。
            </p>
          )}
        {pending.length ? (
          <div className="rs-changes">
            {(showAllChanges ? pending : pending.slice(0, 1)).map((row, index) => {
              const prior = row.kind === "memory" ? row.memory.history[0] : row.proposal
              const priorEvidence =
                row.kind === "memory" ? row.memory.history[0]?.evidence || [] : [row.proposal.evidence]
              const match = shortMatch(row.evidence.match)
              return (
                <article
                  className="rs-change"
                  key={`${row.kind}:${row.kind === "memory" ? row.memory.id : row.proposal.evidence.id}:${row.evidence.id}:${row.evidence.revision}:${index}`}
                >
                  <div className="rs-review-source">
                    {row.kind === "memory" ? (
                      <span>
                        研究者判断 · 记录于 {date(row.memory.history[0]?.created || "")} ·{" "}
                        {priorEvidence.length} 份依据
                      </span>
                    ) : (
                      <>
                        <span>
                          资料中的发现 · 待确认 · {date(row.proposal.evidence.published)} · v
                          {row.proposal.evidence.revision} ·{" "}
                        </span>
                        <button
                          type="button"
                          title={row.proposal.evidence.title + " · 打开当前材料"}
                          onClick={() => open(row.proposal.evidence.id)}
                        >
                          {row.proposal.evidence.title}
                        </button>
                      </>
                    )}
                  </div>
                  <p className="rs-statement">{prior?.statement}</p>
                  <div className="rs-review-source">
                    <span>
                      新材料 · {date(row.evidence.published)} · v{row.evidence.revision} ·{" "}
                    </span>
                    <button
                      type="button"
                      title={row.evidence.title + " · 打开当前材料"}
                      onClick={() => open(row.evidence.id)}
                    >
                      {row.evidence.title}
                    </button>
                  </div>
                  <p className="rs-review-quote">{row.evidence.excerpt}</p>
                  <p className="rs-secondary">
                    {
                      (
                        {
                          limit: "可能存在限制",
                          support: "可能提供支持",
                          conflict: "可能存在冲突",
                          insufficient: "依据仍不足",
                        } as const
                      )[row.evidence.signal || "insufficient"]
                    }
                    {match && <> · {match}</>}
                  </p>
                  <details className="rs-details">
                    <summary>核查两侧依据</summary>
                    <p className="rs-muted">原有依据</p>
                    {priorEvidence.map(evidence)}
                    <p className="rs-muted">新材料</p>
                    {evidence(row.evidence)}
                  </details>
                  <div className="rs-actions">
                    <Button size="sm" variant="outline" className="rounded-full" onClick={() => review(row)}>
                      {row.kind === "memory" ? "复核并更新判断" : "复核并新建判断"}
                    </Button>
                  </div>
                </article>
              )
            })}
            {pending.length > 1 && (
              <Button
                variant="ghost"
                size="sm"
                className="rounded-full"
                onClick={() => setShowAllChanges(!showAllChanges)}
              >
                {showAllChanges ? "收起" : `查看其他 ${pending.length - 1} 条`}
              </Button>
            )}
          </div>
        ) : (
          <p className="rs-empty">暂无需要复核的新材料。</p>
        )}
        {!!data.proposals?.filter((p) => !p.pending.length).length && (
          <details className="rs-details">
            <summary>查看可采用的资料发现</summary>
            {data.proposals
              .filter((p) => !p.pending.length)
              .map((proposal, index) => (
                <article key={`${proposal.evidence.id}:${index}`} className="rs-change">
                  <p className="rs-muted">资料中的发现 · 待确认</p>
                  <p className="rs-statement">{proposal.statement}</p>
                  {proposal.reason && <p className="rs-secondary">{proposal.reason}</p>}
                  {evidence(proposal.evidence)}
                  <Button size="sm" variant="outline" onClick={() => adopt(proposal)}>
                    采用为判断
                  </Button>
                </article>
              ))}
          </details>
        )}
      </section>
      <section className="rs-section">
        <div className="rs-section-head">
          <div>
            <h2>当前认识</h2>
          </div>
          <Button size="sm" variant="outline" className="rounded-full" onClick={() => startMemory()}>
            <Plus />
            新建判断
          </Button>
        </div>
        {ordered.length === 0 ? (
          <p className="rs-empty">还没有记录判断。先阅读材料，再写下有证据支持的认识。</p>
        ) : (
          ordered.map((memory) => {
            const current = memory.history[0]
            if (!current) return null
            return (
              <article className="rs-judgment" key={memory.id}>
                <div className="rs-judgment-top">
                  <div className="rs-muted">
                    第 {current.revision} 版 · {date(current.created)}
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rounded-full"
                    onClick={() => startMemory(memory.id)}
                  >
                    更新判断
                  </Button>
                </div>
                <p className="rs-statement">{current.statement}</p>
                {current.reason && <p className="rs-secondary">{current.reason}</p>}
                <details className="rs-details">
                  <summary>依据与历史 · {memory.history.length} 版</summary>
                  {memory.history.map((entry) => (
                    <div key={entry.revision} className="rs-history">
                      <p className="rs-muted">
                        第 {entry.revision} 版 · {date(entry.created)} ·{" "}
                        {
                          (
                            {
                              initial: "初始判断",
                              support: "支持",
                              limit: "限制",
                              refute: "推翻",
                              insufficient: "依据不足",
                            } as const
                          )[entry.impact]
                        }
                      </p>
                      <p className="rs-history-text">{entry.statement}</p>
                      {entry.reason && <p className="rs-secondary">{entry.reason}</p>}
                      {entry.evidence.map(evidence)}
                    </div>
                  ))}
                </details>
              </article>
            )
          })
        )}
      </section>
      <section className="rs-section">
        <div className="rs-section-head">
          <div>
            <h2>概念沿革</h2>
          </div>
          <Button variant="ghost" size="sm" className="rounded-full" onClick={() => concept()}>
            打开全库概念
            <ArrowRight />
          </Button>
        </div>
        <p className="rs-muted rs-intro">概念沿革检索整个知识库，关联依据仅供参考。</p>
        {related.length ? (
          <div className="rs-concepts">
            {related.map((c) => (
              <button key={c.id} onClick={() => concept(c.name)}>
                <BookOpenText size={16} />
                <span>{c.name}</span>
                <ArrowRight size={14} />
              </button>
            ))}
          </div>
        ) : (
          <p className="rs-empty">暂无匹配的已保存概念。可打开全库概念，自行选择要追踪的词。</p>
        )}
      </section>
      <section className="rs-section">
        <div className="rs-section-head">
          <div>
            <h2>
              相关材料 <span className="rs-count">{items.length}</span>
            </h2>
          </div>
          {validSelected.length >= 2 && (
            <Button
              variant="outline"
              size="sm"
              className="rounded-full"
              onClick={() => compare(validSelected.map((item) => item.id))}
            >
              对照所选材料
              <ArrowRight />
            </Button>
          )}
        </div>
        {!items.length ? (
          <p className="rs-empty">还没有关注资料。可从动态收录报道，或在知识库中关联资料。</p>
        ) : (
          <div className="rs-materials">
            {data.materials.map(({ item, reasons }) => (
              <div className="rs-material" key={item.id}>
                <Checkbox
                  aria-label={"选择材料 " + item.title}
                  checked={validSelected.some((x) => x.id === item.id)}
                  disabled={!validSelected.some((x) => x.id === item.id) && validSelected.length >= 4}
                  onCheckedChange={() => toggle(item)}
                />
                <FileText size={17} className="rs-file-icon" />
                <div className="rs-material-body">
                  <button onClick={() => open(item.id)}>
                    <strong>{item.title}</strong>
                    <span>
                      {item.source || "来源未知"} · {date(item.published)} · v{item.revision}
                      {reasons.length
                        ? " · " +
                          (reasons.some((reason) => reason.includes("明确收录"))
                            ? "已收录"
                            : reasons.some((reason) => reason.startsWith("命中关键词"))
                              ? "关键词匹配"
                              : "相关线索")
                        : ""}
                    </span>
                  </button>
                  {reasons.length > 0 && (
                    <details className="rs-material-reasons">
                      <summary>查看匹配依据</summary>
                      <p>{reasons.join("、")}</p>
                    </details>
                  )}
                </div>
                <ArrowRight size={16} />
              </div>
            ))}
          </div>
        )}
        {validSelected.length > 0 && (
          <p className="rs-muted rs-selection">
            已选择 {validSelected.length} / 4 份材料。选择至少两份可进行对照。
          </p>
        )}
      </section>
      <section className="rs-ask">
        <div className="rs-ask-head">
          <MessageCircle size={17} />
          <strong>向关注资料提问</strong>
        </div>
        <Textarea
          aria-label="向关注资料提问"
          placeholder="基于这组材料，你想了解什么？"
          value={askText}
          maxLength={400}
          onChange={(e) => setAskText(e.target.value)}
        />
        <div className="rs-ask-footer">
          <span>
            {items.length
              ? `范围：${Math.min(items.length, 100)} 份关注资料${items.length > 100 ? "（前 100 份）" : ""}`
              : "先添加关注资料，再开始提问。"}
          </span>
          <Button
            className="rounded-full"
            size="sm"
            disabled={!items.length || !askText.trim()}
            onClick={() =>
              ask(
                items.slice(0, 100).map((i) => i.id),
                askText.trim(),
              )
            }
          >
            提问
            <ArrowRight />
          </Button>
        </div>
      </section>
      {memoryTopic && (
        <TopicMemory
          key={topicId}
          compact
          scope={topicId as TopicId}
          topics={[memoryTopic]}
          open={open}
          reload={async () => {
            setData(null)
            setLoading(true)
            refresh()
          }}
          initialDraft={draft}
          onDraftConsumed={() => setDraft(undefined)}
        />
      )}
      <Dialog
        open={editing}
        onOpenChange={(v) => {
          if (!saving) {
            setEditing(v)
            setError("")
          }
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>关注设置</DialogTitle>
            <DialogDescription>调整研究问题、关键词和来源，保存后重新匹配已有资料。</DialogDescription>
          </DialogHeader>
          <label className="grid gap-2 text-sm">
            研究问题
            <Textarea
              aria-label="研究问题"
              value={question}
              maxLength={400}
              onChange={(e) => setQuestion(e.target.value)}
            />
          </label>
          <label className="grid gap-2 text-sm">
            关键词 <span className="text-xs text-neutral-500">每行一项，也可用逗号分隔</span>
            <Textarea
              aria-label="关注关键词"
              value={keywords}
              onChange={(e) => setKeywords(e.target.value)}
            />
          </label>
          <fieldset>
            <legend className="mb-2 text-sm">订阅来源</legend>
            <div className="grid max-h-44 gap-2 overflow-y-auto sm:grid-cols-2">
              {feeds.map((feed) => (
                <label key={feed.id} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={allowed.includes(feed.id)}
                    onCheckedChange={() =>
                      setAllowed((old) =>
                        old.includes(feed.id) ? old.filter((id) => id !== feed.id) : [...old, feed.id],
                      )
                    }
                  />
                  {feed.name}
                </label>
              ))}
            </div>
          </fieldset>
          {error && (
            <p role="alert" className="text-sm text-red-700">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" disabled={saving} onClick={() => setEditing(false)}>
              取消
            </Button>
            <Button disabled={saving || !question.trim()} onClick={() => void saveSettings()}>
              <Check />
              保存设置
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
