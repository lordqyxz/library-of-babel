import { useEffect, useRef, useState } from "react"
import { ArrowRight, ArrowUpRight, RefreshCw, Settings2 } from "lucide-react"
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
import { keep, problem, read, request } from "./desk"
import type { KnowledgeItem } from "./knowledge"

type TopicId = "physical" | "embodied"
type Topic = {
  id: TopicId
  name: string
  question: string
  keywords: string[]
  feeds: string[]
  revision: number
  updated: string
  lastRefresh?: string
  refreshErrors?: { id: string; error: string }[]
  pending: number
  saved: number
}
type Candidate = {
  id: string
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
type TopicData = { topic: Topic; candidates: Candidate[]; dismissed: Candidate[]; materials: Material[] }
type Feed = { id: string; name: string }
type Props = {
  open: (id: string) => void
  ask: (ids: string[]) => void
  compare: (ids: string[], focus: string, question: string) => void
  refreshKnowledge: () => Promise<void>
  refreshToken: number
  notify: (s: string) => void
}
const topicFromHash = (): TopicId =>
  window.location.hash.split("/")[1] === "embodied" ? "embodied" : "physical"
const link = (url: string) => (/^https?:\/\/[^\s<>]+$/i.test(url) ? url : undefined)
const stamp = (value: string) => (value ? value.slice(0, 10) : "日期未知")
const reasonsText = (reasons: string[]) => {
  const seen = new Set<string>()
  return reasons
    .filter((r) => r.startsWith("命中关键词："))
    .map((r) => r.slice("命中关键词：".length).trim())
    .filter((word) => {
      const key = word.toLocaleLowerCase()
      if (!word || seen.has(key)) return false
      seen.add(key)
      return true
    })
    .sort((a, b) => Number(/[\u3400-\u9fff]/.test(b)) - Number(/[\u3400-\u9fff]/.test(a)))
    .join("、")
}
const excerptText = (text: string) => {
  if (Array.from(text).length < 180) return text
  return text.replace(/[A-Za-z]+$/, "").trimEnd() + "…"
}
const viewFromHash = (): "candidates" | "materials" =>
  window.location.hash.split("/")[2] === "materials" ? "materials" : "candidates"

export function Topics({ open, ask, compare, refreshKnowledge, refreshToken, notify }: Props) {
  const [id, setId] = useState<TopicId>(topicFromHash),
    [data, setData] = useState<TopicData | null>(null),
    [feeds, setFeeds] = useState<Feed[]>([])
  const [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(""),
    [error, setError] = useState(""),
    [info, setInfo] = useState("")
  const [editing, setEditing] = useState(false),
    [question, setQuestion] = useState(""),
    [keywords, setKeywords] = useState(""),
    [allowed, setAllowed] = useState<string[]>([])
  const [view, setView] = useState<"candidates" | "materials">(viewFromHash)
  const [savedPrompt, setSavedPrompt] = useState(false)
  const [selectedBaselines, setSelectedBaselines] = useState<Record<string, string[]>>({})
  const [sort, setSort] = useState<"research" | "latest">(() =>
    read<string>("topic-sort", "research") === "latest" ? "latest" : "research",
  )
  const sequence = useRef(0)
  async function load(key: TopicId) {
    const token = ++sequence.current
    setLoading(true)
    setBusy("")
    setError("")
    setData(null)
    setInfo("")
    try {
      const [list, detail] = await Promise.all([
        request<{ topics: Topic[]; feeds: Feed[] }>("knowledge/topics"),
        request<TopicData>("knowledge/topic?id=" + key),
      ])
      if (token === sequence.current) {
        setFeeds(list.feeds)
        setData(detail)
      }
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setLoading(false)
    }
  }
  useEffect(() => {
    void load(id)
    return () => {
      sequence.current++
    }
  }, [id, refreshToken])
  useEffect(() => {
    setSelectedBaselines({})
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
  function choose(key: TopicId) {
    if (key === id) return
    window.history.pushState(null, "", "#topics/" + key)
    setEditing(false)
    setView("candidates")
    setSavedPrompt(false)
    setId(key)
  }
  function showView(next: "candidates" | "materials") {
    if (next !== view)
      window.history.pushState(null, "", "#topics/" + id + (next === "materials" ? "/materials" : ""))
    setView(next)
    setInfo("")
    setSavedPrompt(false)
  }
  async function act(action: "save" | "dismiss" | "restore", article: string) {
    if (!data || busy) return
    const key = id,
      token = sequence.current
    setBusy(action + article)
    setError("")
    setInfo("")
    try {
      const result = await request<TopicData>("knowledge/topic/action", {
        id: key,
        revision: data.topic.revision,
        article,
        action,
      })
      if (token === sequence.current) {
        setData(result)
        setSavedPrompt(action === "save")
        setInfo(
          action === "save"
            ? "已收录至知识库"
            : action === "dismiss"
              ? "已跳过，可在已跳过中撤销"
              : "已恢复候选",
        )
      }
      if (action === "save") await refreshKnowledge()
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setBusy("")
    }
  }
  async function update() {
    if (!data || busy) return
    const token = sequence.current
    setBusy("refresh")
    setError("")
    setInfo("")
    try {
      const result = await request<
        TopicData & { addedCandidates: number; added: number; errors: { id: string; error: string }[] }
      >("knowledge/topic/refresh", { id, revision: data.topic.revision })
      if (token === sequence.current) {
        setData(result)
        setInfo(
          `本次新增 ${result.addedCandidates} 条候选 · 新增 ${result.added} 篇报道` +
            (result.errors.length
              ? ` · ${result.errors.length} 个来源更新失败：` +
                result.errors.map((e) => `${e.id} ${e.error}`).join("；")
              : ""),
        )
      }
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setBusy("")
    }
  }
  function edit() {
    if (!data) return
    setQuestion(data.topic.question)
    setKeywords(data.topic.keywords.join("\n"))
    setAllowed(data.topic.feeds)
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
        id,
        revision: data.topic.revision,
        question: question.trim(),
        keywords: keywords
          .split(/[\n,，]/)
          .map((x) => x.trim())
          .filter(Boolean),
        feeds: allowed,
      })
      if (token === sequence.current) {
        setData(result)
        setEditing(false)
        setInfo("专题设置已保存")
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
          <span>{item.source || "来源未知"}</span>
          <span>{stamp(item.published)}</span>
          {!!reasonsText(item.reasons) && <span>匹配：{reasonsText(item.reasons)}</span>}
        </div>
        <h3 className="mt-2 text-[18px] leading-7 font-medium tracking-[-.01em] [overflow-wrap:anywhere]">
          {link(item.url) ? (
            <a href={link(item.url)} target="_blank" rel="noopener noreferrer" className="inline-flex max-w-full items-start gap-1 hover:underline">
              <span className="min-w-0">{item.title}</span>
              <ArrowUpRight aria-hidden="true" className="mt-1.5 size-3.5 shrink-0 text-neutral-400" />
            </a>
          ) : (
            item.title
          )}
        </h3>
        {item.summary && (
          <p className="mt-2 line-clamp-2 text-[15px] leading-6 text-neutral-600 [overflow-wrap:anywhere]">
            {item.summary}
          </p>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <details className="mr-auto text-xs text-neutral-500">
            <summary className="hover:text-neutral-900">查看原始摘要</summary>
            <p className="mt-2 max-w-3xl whitespace-pre-wrap leading-6 [overflow-wrap:anywhere]">
              {item.summary || "暂无摘要"}
            </p>
            {link(item.url) && (
              <a
                href={link(item.url)}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-1 inline-flex items-center gap-1 underline"
              >
                打开原始来源
                <ArrowUpRight size={12} />
              </a>
            )}
          </details>
          {skipped ? (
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
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <div role="tablist" aria-label="选择专题" className="flex items-baseline gap-4">
          {(
            [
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
        {data && (
          <div className="flex gap-1 sm:gap-2">
            <Button size="sm" variant="outline" className="rounded-full" disabled={!!busy} onClick={edit}>
              <Settings2 />
              编辑专题
            </Button>
            <Button size="sm" className="rounded-full" disabled={!!busy} onClick={() => void update()}>
              <RefreshCw className={busy === "refresh" ? "animate-spin" : ""} />
              更新候选
            </Button>
          </div>
        )}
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
                  ? `上次 ${data.topic.refreshErrors.length} 个来源失败`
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
              待筛选 {data.topic.pending}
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
            {view === "candidates" && (
              <label className="ml-auto flex items-center text-[13px] text-neutral-500">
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
              {data.candidates.length ? (
                (sort === "latest"
                  ? [...data.candidates].sort(
                      (a, b) => (Date.parse(b.published) || 0) - (Date.parse(a.published) || 0),
                    )
                  : data.candidates
                ).map((i) => card(i))
              ) : (
                <p className="py-10 text-sm leading-6 text-neutral-500">
                  当前没有待处理候选。可检查专题关键词或手动更新来源。
                </p>
              )}
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 py-4">
                <p className="text-[13px] leading-5 text-neutral-500">
                  推荐基线仅供参考，请核对原文并选择需要对照的材料。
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
                  const available = baselines.slice(0, 3)
                  const selected = (selectedBaselines[item.id] ?? available.map((b) => b.id)).filter((id) =>
                    available.some((b) => b.id === id),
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
                        {item.source || "来源未知"} · {stamp(item.published)} · v{item.revision}
                        {reasonsText(reasons) ? " · 匹配：" + reasonsText(reasons) : ""}
                      </p>
                      <p className="mt-2 line-clamp-2 text-sm leading-6 text-neutral-600 [overflow-wrap:anywhere]">
                        {excerptText(item.excerpt)}
                      </p>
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
                                      [item.id]: selected.includes(base.id)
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
                          onClick={() => compare([item.id, ...selected], item.id, data.topic.question)}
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
