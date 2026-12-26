import { useEffect, useRef, useState } from "react"
import { ArrowRight, ArrowUpRight, RefreshCw, Settings2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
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
import { keep, problem, read, request } from "./desk"
import type { KnowledgeItem } from "./knowledge"
import { TopicMemory, type Memory, type TopicId } from "./TopicMemory"

type TopicScope = TopicId | "all"
type Topic = {
  id: TopicId
  name: string
  question: string
  keywords: string[]
  feeds: string[]
  revision: number
  updated: string
  lastRefresh?: string
  asOf?: string
  refreshErrors?: { id: string; error: string }[]
  pending: number
  saved: number
}
type Candidate = {
  id: string
  feed?: string
  title: string
  url: string
  source: string
  published: string
  summary: string
  reasons: string[]
}
type Material = {
  item: KnowledgeItem
  reasons: string[]
  baselines: { id: string; title: string; reason: string }[]
}
type TopicData = {
  topic: Topic
  candidates: Candidate[]
  dismissed: Candidate[]
  materials: Material[]
  memories?: Memory[]
}
type Feed = { id: string; name: string }
type Props = {
  open: (id: string) => void
  ask: (ids: string[]) => void
  compare: (ids: string[], focus: string, question: string) => void
  refreshKnowledge: () => Promise<void>
  refreshToken: number
  notify: (s: string) => void
}
const topicFromHash = (): TopicScope => {
  const key = window.location.hash.split("/")[1]
  return key === "embodied" || key === "physical" ? key : "all"
}
const link = (url: string) => (/^https?:\/\/[^\s<>]+$/i.test(url) ? url : undefined)
const stamp = (value: string) => (value ? value.slice(0, 10) : "日期未知")
const reasonsText = (reasons: string[]) => {
  const seen = new Set<string>()
  return reasons
    .filter((r) => r.startsWith("命中关键词：") && !r.startsWith("命中关键词：默认研究语境："))
    .map((r) =>
      r
        .slice("命中关键词：".length)
        .trim()
        .replace(/（匹配 /g, "（对应 "),
    )
    .filter((word) => {
      const key = word.toLocaleLowerCase()
      if (!word || seen.has(key)) return false
      seen.add(key)
      return true
    })
    .sort((a, b) => Number(/[\u3400-\u9fff]/.test(b)) - Number(/[\u3400-\u9fff]/.test(a)))
    .join("、")
}
const contextText = (reasons: string[]) => [
  ...new Set(
    reasons
      .map((r) => r.replace(/^命中关键词：/, ""))
      .filter((r) => r.startsWith("默认研究语境："))
      .map((r) => r.replace(/^默认研究语境：/, "研究语境：")),
  ),
]
const excerptText = (text: string) => {
  if (Array.from(text).length < 180) return text
  return text.replace(/[A-Za-z]+$/, "").trimEnd() + "…"
}
type CandidateKind = "all" | "news" | "preprint"
const kindOf = (item: Candidate): Exclude<CandidateKind, "all"> =>
  item.feed === "arxiv_ro" ? "preprint" : "news"
const beijingDay = (value: string) => {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value
  const time = Date.parse(value)
  return Number.isFinite(time) ? new Date(time + 8 * 60 * 60 * 1000).toISOString().slice(0, 10) : ""
}
const validDay = (value: string) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const time = Date.parse(value + "T00:00:00Z")
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === value
}
const viewFromHash = (): "candidates" | "materials" | "memories" => {
  const view = window.location.hash.split("/")[2]
  return view === "materials" || view === "memories" ? view : "candidates"
}

export function Topics({ open, ask, compare, refreshKnowledge, refreshToken, notify }: Props) {
  const [id, setId] = useState<TopicScope>(topicFromHash),
    [allData, setAllData] = useState<Partial<Record<TopicId, TopicData>>>({}),
    [feeds, setFeeds] = useState<Feed[]>([])
  const [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(""),
    [error, setError] = useState(""),
    [info, setInfo] = useState("")
  const [editing, setEditing] = useState(false),
    [question, setQuestion] = useState(""),
    [keywords, setKeywords] = useState(""),
    [allowed, setAllowed] = useState<string[]>([])
  const [view, setView] = useState<"candidates" | "materials" | "memories">(viewFromHash)
  const [editId, setEditId] = useState<TopicId>("physical")
  const [savedPrompt, setSavedPrompt] = useState(false)
  const [kind, setKind] = useState<CandidateKind>("all")
  const [days, setDays] = useState<7 | 30>(30)
  const [selectedBaselines, setSelectedBaselines] = useState<Record<string, string[]>>({})
  const [selectedTopic, setSelectedTopic] = useState<Record<string, TopicId>>({})
  const [sort, setSort] = useState<"research" | "latest">(() =>
    read<string>("topic-sort", "research") === "latest" ? "latest" : "research",
  )
  const sequence = useRef(0)
  async function fetchTopics(scope: TopicScope) {
    const keys: TopicId[] = scope === "all" ? ["physical", "embodied"] : [scope]
    const rows = await Promise.all(keys.map((key) => request<TopicData>("knowledge/topic?id=" + key)))
    return Object.fromEntries(keys.map((key, index) => [key, rows[index]])) as Partial<
      Record<TopicId, TopicData>
    >
  }
  async function load(key: TopicScope) {
    const token = ++sequence.current
    setLoading(true)
    setBusy("")
    setError("")
    setAllData({})
    setInfo("")
    try {
      const [list, details] = await Promise.all([
        request<{ topics: Topic[]; feeds: Feed[] }>("knowledge/topics"),
        fetchTopics(key),
      ])
      if (token === sequence.current) {
        setFeeds(list.feeds)
        setAllData(details)
      }
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setLoading(false)
    }
  }
  async function refreshTopics() {
    const token = ++sequence.current
    try {
      const details = await fetchTopics(id)
      if (token === sequence.current) setAllData(details)
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    }
  }
  const topicKeys: TopicId[] = id === "all" ? ["physical", "embodied"] : [id]
  const candidateTopics = (article: string, status: "candidates" | "dismissed") =>
    topicKeys.filter((k) => allData[k]?.[status].some((row) => row.id === article))
  const materialTopics = (item: string) =>
    topicKeys.filter((k) => allData[k]?.materials.some((row) => row.item.id === item))
  const mergeCandidates = (status: "candidates" | "dismissed") => {
    const byId = new Map<string, { item: Candidate; rank: number }>()
    for (const key of topicKeys) {
      for (const [rank, row] of (allData[key]?.[status] || []).entries()) {
        const existing = byId.get(row.id)
        if (existing) {
          existing.rank = Math.min(existing.rank, rank)
          existing.item.reasons = [...new Set([...existing.item.reasons, ...row.reasons])]
        } else byId.set(row.id, { item: { ...row, reasons: [...row.reasons] }, rank })
      }
    }
    const rows = [...byId.values()]
    if (id === "all" && status === "candidates")
      rows.sort(
        (a, b) =>
          a.rank - b.rank ||
          (Date.parse(b.item.published) || 0) - (Date.parse(a.item.published) || 0) ||
          (a.item.id < b.item.id ? -1 : a.item.id > b.item.id ? 1 : 0),
      )
    const result = rows.map((row) => row.item)
    return status === "dismissed"
      ? result.filter((row) => !candidateTopics(row.id, "candidates").length)
      : result
  }
  const mergeMaterials = () => {
    const result: Material[] = []
    for (const key of topicKeys)
      for (const row of allData[key]?.materials || []) {
        const existing = result.find((x) => x.item.id === row.item.id)
        if (existing) {
          existing.reasons = [...new Set([...existing.reasons, ...row.reasons])]
          existing.baselines = [
            ...existing.baselines,
            ...row.baselines.filter((b) => !existing.baselines.some((x) => x.id === b.id)),
          ]
        } else result.push({ ...row, reasons: [...row.reasons], baselines: [...row.baselines] })
      }
    return result
  }
  const data: TopicData | null = topicKeys.every((k) => allData[k])
    ? {
        topic: allData[topicKeys[0]]!.topic,
        candidates: mergeCandidates("candidates"),
        dismissed: mergeCandidates("dismissed"),
        materials: mergeMaterials(),
      }
    : null
  useEffect(() => {
    void load(id)
    return () => {
      sequence.current++
    }
  }, [id, refreshToken])
  useEffect(() => {
    setSelectedBaselines({})
    setSelectedTopic({})
  }, [id])
  useEffect(() => {
    if (!info) return
    const timer = window.setTimeout(() => {
      setInfo("")
      setSavedPrompt(false)
    }, 6000)
    return () => window.clearTimeout(timer)
  }, [info])
  useEffect(() => {
    const changed = () => {
      setId(topicFromHash())
      setView(viewFromHash())
      setEditing(false)
    }
    window.addEventListener("hashchange", changed)
    return () => window.removeEventListener("hashchange", changed)
  }, [])
  function choose(key: TopicScope) {
    if (key === id) return
    window.history.pushState(null, "", "#topics/" + key + (view === "candidates" ? "" : "/" + view))
    setEditing(false)
    setSavedPrompt(false)
    setId(key)
  }
  function showView(next: "candidates" | "materials" | "memories") {
    if (next !== view)
      window.history.pushState(null, "", "#topics/" + id + (next === "candidates" ? "" : "/" + next))
    setView(next)
    setInfo("")
    setSavedPrompt(false)
  }
  async function act(action: "save" | "dismiss" | "restore", article: string, target?: TopicId) {
    if (!data || busy) return
    const key = target || (id === "all" ? undefined : id)
    if (!key || !allData[key]) return
    const token = sequence.current
    setBusy(action + article)
    setError("")
    setInfo("")
    try {
      const result = await request<TopicData>("knowledge/topic/action", {
        id: key,
        revision: allData[key]!.topic.revision,
        article,
        action,
      })
      if (token === sequence.current) {
        setAllData((old) => ({ ...old, [key]: { ...result, memories: old[key]?.memories || [] } }))
        setSavedPrompt(action === "save")
        setInfo(
          (id === "all" ? allData[key]!.topic.name + "：" : "") +
            (action === "save"
              ? "已收录至知识库"
              : action === "dismiss"
                ? "已跳过，可在已跳过中撤销"
                : "已恢复候选"),
        )
      }
      if (action === "save") await refreshKnowledge()
      if (token === sequence.current) {
        await refreshTopics()
        setBusy("")
      }
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setBusy("")
    }
  }
  async function update(target?: TopicId) {
    if (!data || busy) return
    const key = target || (id === "all" ? undefined : id)
    if (!key || !allData[key]) return
    const token = sequence.current
    setBusy("refresh")
    setError("")
    setInfo("")
    try {
      const result = await request<
        TopicData & { addedCandidates: number; added: number; errors: { id: string; error: string }[] }
      >("knowledge/topic/refresh", { id: key, revision: allData[key]!.topic.revision })
      if (token === sequence.current) {
        setAllData((old) => ({ ...old, [key]: { ...result, memories: old[key]?.memories || [] } }))
        setInfo(
          `本次新增 ${result.addedCandidates} 条候选 · 新增 ${result.added} 篇报道` +
            (result.errors.length
              ? ` · ${result.errors.length} 个来源未完整更新：` +
                result.errors.map((e) => `${e.id} ${e.error}`).join("；")
              : ""),
        )
      }
      if (token === sequence.current) {
        await refreshTopics()
        setBusy("")
      }
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setBusy("")
    }
  }
  function edit(target?: TopicId) {
    const key = target || (id === "all" ? undefined : id)
    if (!key || !allData[key]) return
    setEditId(key)
    setQuestion(allData[key]!.topic.question)
    setKeywords(allData[key]!.topic.keywords.join("\n"))
    setAllowed(allData[key]!.topic.feeds)
    setError("")
    setEditing(true)
  }
  async function saveSettings() {
    if (!data || busy) return
    const token = sequence.current
    setBusy("settings")
    setError("")
    try {
      const result = await request<TopicData>("knowledge/topic/settings", {
        id: editId,
        revision: allData[editId]!.topic.revision,
        question: question.trim(),
        keywords: keywords
          .split(/[\n,，]/)
          .map((x) => x.trim())
          .filter(Boolean),
        feeds: allowed,
      })
      if (token === sequence.current) {
        setAllData((old) => ({ ...old, [editId]: { ...result, memories: old[editId]?.memories || [] } }))
        setEditing(false)
        setInfo("专题设置已保存")
      }
      if (token === sequence.current) {
        await refreshTopics()
        setBusy("")
      }
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setBusy("")
    }
  }
  function card(item: Candidate, skipped = false) {
    return (
      <article key={item.id} className="border-b border-neutral-200 py-5 sm:py-6">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-neutral-500 [overflow-wrap:anywhere]">
          {id === "all" &&
            [
              ...new Set([
                ...candidateTopics(item.id, "candidates"),
                ...candidateTopics(item.id, "dismissed"),
              ]),
            ].map((key) => (
              <span key={key} className="rounded bg-neutral-100 px-2 py-0.5 text-neutral-600">
                {allData[key]?.topic.name}
              </span>
            ))}
          <span>{item.source || "来源未知"}</span>
          <span>{item.feed === "arxiv_ro" ? "预印本" : item.feed ? "新闻与博客" : "来源类型未知"}</span>
          <span>{stamp(item.published)}</span>
          {!!reasonsText(item.reasons) && <span>匹配：{reasonsText(item.reasons)}</span>}
          {contextText(item.reasons).map((r, index) => (
            <span key={index}>{r}</span>
          ))}
        </div>
        {item.reasons
          .filter((r) => /展示|预告|传闻|弱相关|接受度|使用意愿|商业推广|榜单/.test(r))
          .map((reason, index) => (
            <p key={index} className="mt-1 text-[13px] leading-5 text-amber-800">
              {reason}
            </p>
          ))}
        <h3 className="mt-2 text-[18px] leading-7 font-medium tracking-[-.01em] [overflow-wrap:anywhere]">
          {link(item.url) ? (
            <a
              href={link(item.url)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex max-w-full items-start gap-1 hover:underline"
            >
              <span className="min-w-0">{item.title}</span>
              <ArrowUpRight aria-hidden="true" className="mt-1.5 size-3.5 shrink-0 text-neutral-400" />
            </a>
          ) : (
            item.title
          )}
        </h3>
        {item.summary?.trim() ? (
          <p className="mt-2 line-clamp-2 text-[15px] leading-6 text-neutral-600 [overflow-wrap:anywhere]">
            {item.summary}
          </p>
        ) : (
          <p className="mt-2 text-[13px] leading-5 text-neutral-500">订阅未附摘要，收录仅保留标题和出处。</p>
        )}
        <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
          {item.summary?.trim() ? (
            <details className="mr-auto text-xs text-neutral-500">
              <summary className="hover:text-neutral-900">查看原始摘要</summary>
              <p className="mt-2 max-w-3xl whitespace-pre-wrap leading-6 [overflow-wrap:anywhere]">
                {item.summary}
              </p>
              {link(item.url) && (
                <a
                  href={link(item.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1 inline-flex items-center gap-1 underline"
                >
                  打开原始来源 <ArrowUpRight size={12} />
                </a>
              )}
            </details>
          ) : link(item.url) ? (
            <a
              href={link(item.url)}
              target="_blank"
              rel="noopener noreferrer"
              className="mr-auto inline-flex items-center gap-1 text-xs text-neutral-500 underline hover:text-neutral-900"
            >
              打开原始来源 <ArrowUpRight size={12} />
            </a>
          ) : null}
          {id === "all" ? (
            <div className="flex flex-wrap justify-end gap-2">
              {topicKeys
                .filter(
                  (key) =>
                    candidateTopics(item.id, "candidates").includes(key) ||
                    candidateTopics(item.id, "dismissed").includes(key),
                )
                .map((key) => {
                  const dismissed = candidateTopics(item.id, "dismissed").includes(key)
                  return (
                    <div
                      key={key}
                      role="group"
                      aria-label={"课题操作 " + allData[key]?.topic.name}
                      className="flex items-center gap-1"
                    >
                      <span className="text-xs text-neutral-500">{allData[key]?.topic.name}</span>
                      {dismissed ? (
                        <Button
                          size="sm"
                          variant="outline"
                          className="rounded-full"
                          disabled={!!busy}
                          onClick={() => void act("restore", item.id, key)}
                        >
                          撤销跳过
                        </Button>
                      ) : (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="rounded-full"
                            disabled={!!busy}
                            onClick={() => void act("dismiss", item.id, key)}
                          >
                            跳过
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="rounded-full"
                            disabled={!!busy}
                            onClick={() => void act("save", item.id, key)}
                          >
                            收录
                          </Button>
                        </>
                      )}
                    </div>
                  )
                })}
            </div>
          ) : skipped ? (
            <Button
              size="sm"
              variant="outline"
              className="rounded-full"
              disabled={!!busy}
              onClick={() => void act("restore", item.id)}
            >
              撤销跳过
            </Button>
          ) : (
            <>
              <Button
                size="sm"
                variant="ghost"
                className="rounded-full"
                disabled={!!busy}
                onClick={() => void act("dismiss", item.id)}
              >
                跳过
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="rounded-full"
                disabled={!!busy}
                onClick={() => void act("save", item.id)}
              >
                收录
              </Button>
            </>
          )}
        </div>
      </article>
    )
  }
  const today = beijingDay(new Date().toISOString())
  const asOf = data?.topic.asOf && validDay(data.topic.asOf) ? data.topic.asOf : today
  const cutoff = new Date(Date.parse(asOf + "T00:00:00Z") - (days - 1) * 86400000).toISOString().slice(0, 10)
  const inRange =
    data?.candidates.filter((i) => {
      const day = beijingDay(i.published)
      return validDay(day) && day >= cutoff && day <= asOf
    }) ?? []
  const total = inRange.length
  const preprints = inRange.filter((i) => kindOf(i) === "preprint").length
  const unknownCount = inRange.filter((i) => !i.feed).length
  const visible = inRange.filter((i) => kind === "all" || kindOf(i) === kind)
  const ordered =
    sort === "latest"
      ? [...visible].sort((a, b) => (Date.parse(b.published) || 0) - (Date.parse(a.published) || 0))
      : visible
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <div role="tablist" aria-label="选择专题" className="flex items-baseline gap-4">
          {(
            [
              ["all", "全部课题"],
              ["physical", "物理 AI"],
              ["embodied", "具身智能"],
            ] as const
          ).map(([key, name]) => (
            <button
              key={key}
              role="tab"
              aria-selected={id === key}
              onClick={() => choose(key)}
              className={
                "py-1 text-[19px] sm:text-[26px] leading-tight tracking-tight " +
                (id === key
                  ? "font-medium text-neutral-950"
                  : "font-normal text-neutral-400 hover:text-neutral-700")
              }
            >
              {name}
            </button>
          ))}
        </div>
        {data &&
          (id === "all" ? (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="outline" className="rounded-full" disabled={!!busy}>
                  课题操作
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {topicKeys.map((key) => (
                  <div key={key}>
                    <DropdownMenuItem onSelect={() => edit(key)}>
                      编辑{allData[key]?.topic.name}
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => void update(key)}>
                      更新{allData[key]?.topic.name}
                    </DropdownMenuItem>
                  </div>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : (
            <div className="flex gap-1 sm:gap-2">
              <Button
                size="sm"
                variant="outline"
                className="rounded-full"
                disabled={!!busy}
                onClick={() => edit()}
              >
                <Settings2 />
                编辑专题
              </Button>
              <Button size="sm" className="rounded-full" disabled={!!busy} onClick={() => void update()}>
                <RefreshCw className={busy === "refresh" ? "animate-spin" : ""} />
                更新候选
              </Button>
            </div>
          ))}
      </div>
      {loading ? (
        <p role="status" className="py-12 text-sm text-neutral-500">
          正在读取专题…
        </p>
      ) : !data ? (
        <div className="py-12 text-sm">
          <p role="alert" className="text-red-700">
            {error || "无法读取专题"}
          </p>
          <Button variant="outline" className="mt-4 rounded-full" onClick={() => void load(id)}>
            重试
          </Button>
        </div>
      ) : (
        <>
          {id === "all" ? (
            <details className="mt-3 text-sm text-neutral-600">
              <summary className="cursor-pointer text-neutral-500 hover:text-neutral-900">查看跟踪问题</summary>
              <div className="mt-2 grid gap-2">{topicKeys.map((key) => (
                <p key={key} className="leading-6 [overflow-wrap:anywhere]">
                  <span className="mr-2 text-neutral-900">{allData[key]?.topic.name}</span>
                  {allData[key]?.topic.question}
                </p>
              ))}</div>
            </details>
          ) : (
            <>
              <p className="mt-3 text-[15px] leading-6 text-neutral-700 [overflow-wrap:anywhere]">
                {data.topic.question || "尚未设置关注问题"}
              </p>
              <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[13px] leading-5 text-neutral-500">
                <span>
                  {data.topic.lastRefresh
                    ? "最近联网检查 " + data.topic.lastRefresh.replace("T", " ").slice(0, 16) + "（北京时间）"
                    : "尚未联网检查"}
                </span>
                <details>
                  <summary className="cursor-pointer hover:text-neutral-800">
                    {data.topic.refreshErrors?.length
                      ? `上次 ${data.topic.refreshErrors.length} 个来源未完整更新`
                      : "更新说明"}
                  </summary>
                  <p className="mt-1 max-w-3xl [overflow-wrap:anywhere]">
                    显示本机已有报道。点击更新候选才会联网。
                    {data.topic.refreshErrors
                      ?.map((e) => `${feeds.find((f) => f.id === e.id)?.name || e.id}：${e.error}`)
                      .join("；")}
                  </p>
                </details>
              </div>
            </>
          )}
          {info && (
            <div
              role="status"
              className="mt-2 flex flex-wrap items-center gap-2 text-sm text-neutral-600 [overflow-wrap:anywhere]"
            >
              <span>{info}</span>
              {savedPrompt && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="rounded-full"
                  onClick={() => showView("materials")}
                >
                  查看专题材料 <ArrowRight />
                </Button>
              )}
            </div>
          )}
          {error && !editing && (
            <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm text-red-700">
              <span>{error}</span>
              <Button size="sm" variant="outline" onClick={() => void load(id)}>
                刷新专题
              </Button>
            </div>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-5 border-b border-neutral-200">
            <button
              onClick={() => showView("candidates")}
              aria-pressed={view === "candidates"}
              className={
                "border-b-2 py-3 text-sm " +
                (view === "candidates"
                  ? "border-neutral-900 font-medium"
                  : "border-transparent text-neutral-500")
              }
            >
              待筛选 {kind === "all" ? total : `${visible.length} / ${total}`}
            </button>
            <button
              onClick={() => showView("materials")}
              aria-pressed={view === "materials"}
              className={
                "border-b-2 py-3 text-sm " +
                (view === "materials"
                  ? "border-neutral-900 font-medium"
                  : "border-transparent text-neutral-500")
              }
            >
              专题材料 {data.materials.length}
            </button>
            <button
              onClick={() => showView("memories")}
              aria-pressed={view === "memories"}
              className={
                "border-b-2 py-3 text-sm " +
                (view === "memories"
                  ? "border-neutral-900 font-medium"
                  : "border-transparent text-neutral-500")
              }
            >
              研究记忆 {topicKeys.reduce((n, key) => n + (allData[key]?.memories?.length || 0), 0)}
            </button>
            {view === "candidates" && (
              <label className="ml-auto flex items-center text-[13px] text-neutral-500">
                <span className="sr-only">候选时间</span>
                <select
                  aria-label="候选时间"
                  value={days}
                  className="max-w-28 bg-transparent py-2 text-neutral-600"
                  onChange={(e) => setDays(e.target.value === "7" ? 7 : 30)}
                >
                  <option value={30}>近 30 天</option>
                  <option value={7}>近 7 天</option>
                </select>
              </label>
            )}
            {view === "candidates" && (
              <label className="flex items-center text-[13px] text-neutral-500">
                <span className="sr-only">候选排序</span>
                <select
                  aria-label="候选排序"
                  value={sort}
                  className="max-w-28 bg-transparent py-2 text-neutral-600"
                  onChange={(e) => {
                    const value = e.target.value === "latest" ? "latest" : "research"
                    setSort(value)
                    try {
                      keep("topic-sort", value)
                    } catch {
                      /* Keep the choice for this session. */
                    }
                  }}
                >
                  <option value="research">研究优先</option>
                  <option value="latest">最新发布</option>
                </select>
              </label>
            )}
          </div>
          {view === "candidates" ? (
            <>
              {data.dismissed.length > 0 && (
                <details className="border-b border-neutral-100 py-3 text-sm">
                  <summary className="text-neutral-600">已跳过 {data.dismissed.length}</summary>
                  {data.dismissed.map((i) => card(i, true))}
                </details>
              )}
              <div
                role="group"
                aria-label="候选类型"
                className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-neutral-100 py-2 text-[13px]"
              >
                {(
                  [
                    ["all", `全部 ${total}`],
                    ["news", `新闻与博客 ${total - preprints}`],
                    ["preprint", `预印本 ${preprints}`],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={kind === value}
                    onClick={() => setKind(value)}
                    className={
                      kind === value
                        ? "font-medium text-neutral-900"
                        : "text-neutral-500 hover:text-neutral-900"
                    }
                  >
                    {label}
                  </button>
                ))}
                {kind === "preprint" && <span className="text-neutral-500">预印本的同行评审状态未知</span>}
                {unknownCount > 0 && (
                  <span className="text-neutral-500">新闻与博客含 {unknownCount} 条来源类型未知</span>
                )}
              </div>
              {ordered.length ? (
                ordered.map((i) => card(i))
              ) : kind === "all" && days === 30 ? (
                <p className="py-10 text-sm leading-6 text-neutral-500">
                  当前没有待处理候选（近 30 天）。可检查专题关键词或手动更新来源。
                </p>
              ) : (
                <p className="py-10 text-sm leading-6 text-neutral-500">
                  {kind === "all" ? "近 7 天没有待筛选候选。" : "此类型暂无待筛选候选（当前时间范围）。"}
                  <button
                    className="ml-2 underline"
                    onClick={() => {
                      setKind("all")
                      setDays(30)
                    }}
                  >
                    显示全部
                  </button>
                </p>
              )}
            </>
          ) : view === "memories" ? (
            <TopicMemory
              scope={id}
              topics={topicKeys.map((key) => ({
                id: key,
                name: allData[key]!.topic.name,
                revision: allData[key]!.topic.revision,
                asOf: allData[key]!.topic.asOf,
                items: allData[key]!.materials.map((m) => m.item).filter(
                  (i) =>
                    !i.archived &&
                    (!i.published || i.published.slice(0, 10) <= (allData[key]!.topic.asOf || today)),
                ),
                memories: allData[key]!.memories || [],
              }))}
              open={open}
              reload={refreshTopics}
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 py-4">
                <p className="text-[13px] leading-5 text-neutral-500">
                  推荐基线仅供参考，请核对原文并选择需要对照的材料。
                  {id === "all" && "材料按知识条目去重，标签区分课题匹配与明确收录。"}
                  {data.materials.length > 100 && " 本次问答将选择列表前 100 条。"}
                </p>
                <Button
                  size="sm"
                  variant="outline"
                  className="rounded-full"
                  disabled={!data.materials.length}
                  onClick={() => ask(data.materials.slice(0, 100).map((m) => m.item.id))}
                >
                  向专题材料提问
                </Button>
              </div>
              {data.materials.length ? (
                data.materials.map(({ item, reasons, baselines }) => {
                  const scopes = materialTopics(item.id)
                  const target: TopicId | undefined =
                    id === "all"
                      ? selectedTopic[item.id] || (scopes.length === 1 ? scopes[0] : undefined)
                      : id
                  const available = (
                    target
                      ? allData[target]?.materials.find((m) => m.item.id === item.id)?.baselines || []
                      : baselines.length && id !== "all"
                        ? baselines
                        : []
                  ).slice(0, 3)
                  const selectionKey = item.id + ":" + (target || "")
                  const selected = (selectedBaselines[selectionKey] ?? available.map((b) => b.id)).filter(
                    (id) => available.some((b) => b.id === id),
                  )
                  return (
                    <article key={item.id} className="border-t border-neutral-200 py-5">
                      <button
                        className="text-left text-base leading-6 font-medium hover:underline [overflow-wrap:anywhere]"
                        onClick={() => open(item.id)}
                      >
                        {item.title}
                        {"\u00a0"}
                        <ArrowUpRight className="inline size-4 text-neutral-400" />
                      </button>
                      <p className="mt-1 text-xs text-neutral-500 [overflow-wrap:anywhere]">
                        {id === "all" &&
                          scopes
                            .map((key) => {
                              const row = allData[key]?.materials.find((m) => m.item.id === item.id)
                              return (
                                allData[key]?.topic.name +
                                (row?.reasons.includes("已明确收录到此专题") ? "（已收录）" : "（匹配）")
                              )
                            })
                            .join(" · ") + " · "}
                        {item.source || "来源未知"} · {stamp(item.published)} · v{item.revision}
                        {reasonsText(reasons) ? " · 匹配：" + reasonsText(reasons) : ""}
                        {contextText(reasons)
                          .map((r) => " · " + r)
                          .join("")}
                      </p>
                      <p className="mt-2 line-clamp-2 text-sm leading-6 text-neutral-600 [overflow-wrap:anywhere]">
                        {excerptText(item.excerpt)}
                      </p>
                      {id === "all" && scopes.length > 1 && (
                        <label className="mt-3 flex items-center gap-2 text-[13px] text-neutral-600">
                          对照课题
                          <select
                            aria-label={"对照所属课题 " + item.title}
                            className="rounded-lg border bg-white px-2 py-1"
                            value={target || ""}
                            onChange={(e) =>
                              setSelectedTopic((old) => ({ ...old, [item.id]: e.target.value as TopicId }))
                            }
                          >
                            <option value="">请选择课题</option>
                            {scopes.map((key) => (
                              <option key={key} value={key}>
                                {allData[key]?.topic.name}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                      {available.length ? (
                        <div className="mt-4">
                          <p className="text-[13px] font-medium text-neutral-600">推荐旧材料</p>
                          <ul className="mt-2 space-y-2">
                            {available.map((base) => (
                              <li key={base.id} className="flex items-start gap-2.5 text-[13px] leading-5">
                                <Checkbox
                                  className="mt-0.5"
                                  aria-label={"选择基线 " + base.title}
                                  checked={selected.includes(base.id)}
                                  onCheckedChange={() =>
                                    setSelectedBaselines((old) => ({
                                      ...old,
                                      [selectionKey]: selected.includes(base.id)
                                        ? selected.filter((id) => id !== base.id)
                                        : [...selected, base.id],
                                    }))
                                  }
                                />
                                <div className="min-w-0">
                                  <button
                                    className="text-left text-neutral-800 hover:underline [overflow-wrap:anywhere]"
                                    onClick={() => open(base.id)}
                                  >
                                    {base.title}
                                  </button>
                                  <p className="text-neutral-500 [overflow-wrap:anywhere]">
                                    {base.reason.replace(/，仅为建议，请核对原文$/, "")}
                                  </p>
                                </div>
                              </li>
                            ))}
                          </ul>
                        </div>
                      ) : (
                        <p className="mt-3 text-[13px] text-neutral-500">
                          暂无推荐基线，可在对照中手动选择。
                        </p>
                      )}
                      <div className="mt-3 flex justify-end">
                        <Button
                          size="sm"
                          variant="outline"
                          className="rounded-full"
                          disabled={!target}
                          onClick={() =>
                            target &&
                            compare([item.id, ...selected], item.id, allData[target]!.topic.question)
                          }
                        >
                          研究对照
                          <ArrowRight />
                        </Button>
                      </div>
                    </article>
                  )
                })
              ) : (
                <p className="border-t py-10 text-sm text-neutral-500">
                  尚无专题材料。收录候选后可在这里继续研究。
                </p>
              )}
            </>
          )}
          <Dialog
            open={editing}
            onOpenChange={(v) => {
              if (!busy) {
                setEditing(v)
                setError("")
              }
            }}
          >
            <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
              <DialogHeader>
                <DialogTitle>编辑专题</DialogTitle>
                <DialogDescription>
                  修改跟踪问题、双语关键词和允许的来源。保存后按新设置匹配本机报道。
                </DialogDescription>
              </DialogHeader>
              <label className="grid gap-2 text-sm">
                关注问题
                <Textarea
                  aria-label="关注问题"
                  value={question}
                  maxLength={400}
                  onChange={(e) => setQuestion(e.target.value)}
                />
              </label>
              <label className="grid gap-2 text-sm">
                关键词 <span className="text-xs text-neutral-500">每行一项，支持中文和英文</span>
                <Textarea
                  aria-label="关键词"
                  value={keywords}
                  onChange={(e) => setKeywords(e.target.value)}
                  className="min-h-28"
                />
              </label>
              <fieldset>
                <legend className="mb-2 text-sm">允许来源</legend>
                <div className="grid max-h-40 gap-2 overflow-y-auto sm:grid-cols-2">
                  {feeds.map((f) => (
                    <label key={f.id} className="flex items-center gap-2 text-sm">
                      <Checkbox
                        checked={allowed.includes(f.id)}
                        onCheckedChange={() =>
                          setAllowed((old) =>
                            old.includes(f.id) ? old.filter((x) => x !== f.id) : [...old, f.id],
                          )
                        }
                      />
                      <span className="min-w-0 [overflow-wrap:anywhere]">{f.name}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              {error && (
                <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-red-700">
                  <span>{error}</span>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setEditing(false)
                      void load(id)
                    }}
                  >
                    刷新专题
                  </Button>
                </div>
              )}
              <DialogFooter>
                <Button variant="outline" disabled={!!busy} onClick={() => setEditing(false)}>
                  取消
                </Button>
                <Button
                  disabled={!!busy || !question.trim() || !allowed.length || !keywords.trim()}
                  onClick={() => void saveSettings()}
                >
                  保存设置
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </>
      )}
    </div>
  )
}
