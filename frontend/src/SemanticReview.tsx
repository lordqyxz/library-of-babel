import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { cloudName, problem, request } from "./desk"
import type { KnowledgeItem } from "./knowledge"
import type { Memory, MemoryEvidence } from "./TopicMemory"

const invalidResultMessage = "模型返回格式或引用无效，请核对后重试。"
class ModelValidationError extends Error {}
type Impact = "limit" | "refute" | "support" | "insufficient"
type Baseline = {
  token: string
  statement: string
  observation?: string
  falsifier?: string
  evidence: MemoryEvidence[]
  memoryId?: string
  memoryRevision?: number
}
type Suggestion = {
  impact: Impact
  statement: string
  reason: string
  evidence: MemoryEvidence[]
  addition?: string
}
type Result = { baseline: Baseline; suggestion: Suggestion; source: string; study: boolean }
type Props = {
  topicId: string
  revision: number
  items: KnowledgeItem[]
  memories: Memory[]
  generator: string
  refreshToken: number
  openSettings: () => void
  openItem: (id: string) => void
  useDraft: (result: {
    memoryId?: string
    memoryRevision?: number
    statement: string
    reason: string
    impact: Impact
    evidence: MemoryEvidence[]
  }) => void
}
const labels: Record<Impact, string> = {
  refute: "可能需要修正",
  limit: "可能需要补充条件",
  support: "可能提供支持",
  insufficient: "依据不足 · 保留原认识",
}
const rank: Record<Impact, number> = { refute: 0, limit: 1, support: 3, insufficient: 4 }
const hasAddition = (suggestion: Suggestion) =>
  suggestion.impact === "insufficient" && !!suggestion.addition?.trim() && suggestion.evidence.length > 0
const resultRank = (suggestion: Suggestion) => (hasAddition(suggestion) ? 2 : rank[suggestion.impact])
const clip = (text: string, max: number) => {
  const chars = Array.from(text)
  return chars.length > max ? chars.slice(0, max).join("") + "…" : text
}
const visibleReason = (reason: string) => {
  const text = reason.trimStart()
  const prefix = "原判断保持不变。"
  const remainder = text.startsWith(prefix) ? text.slice(prefix.length).trimStart() : ""
  return remainder || reason
}
const day = (value?: string) => {
  const text = value?.slice(0, 10) || ""
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return ""
  const parsed = new Date(text + "T00:00:00Z")
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === text ? text : ""
}
const itemDay = (item: KnowledgeItem) => day(item.published)
const validEvidence = (value: MemoryEvidence) =>
  !!value &&
  typeof value.id === "string" &&
  Number.isInteger(value.revision) &&
  typeof value.title === "string" &&
  typeof value.excerpt === "string" &&
  typeof value.url === "string" &&
  typeof value.published === "string" &&
  Number.isInteger(value.page)
const safe = (url: string) => {
  try {
    const u = new URL(url)
    return ["https:", "http:"].includes(u.protocol) && !u.username && !u.password ? u.href : undefined
  } catch {
    return undefined
  }
}

export function SemanticReview({
  topicId,
  revision,
  items,
  memories,
  generator,
  refreshToken,
  openSettings,
  openItem,
  useDraft,
}: Props) {
  const memoryDay = (memory: Memory) => {
    const evidence = memory.history[0]?.evidence || []
    if (
      !evidence.length ||
      evidence.length > 3 ||
      evidence.some(
        (e) =>
          e.stale ||
          e.archived ||
          !day(e.published) ||
          !items.some(
            (item) =>
              item.id === e.id && item.revision === e.revision && !item.archived && day(item.published),
          ),
      )
    )
      return ""
    return (
      evidence
        .map((e) => day(e.published))
        .sort()
        .at(-1) || ""
    )
  }
  const sorted = [...items]
    .filter((item) => itemDay(item))
    .sort((a, b) => itemDay(a).localeCompare(itemDay(b)) || a.id.localeCompare(b.id))
  const judgments = [...memories]
    .filter((m) => memoryDay(m) && m.history[0])
    .sort((a, b) => memoryDay(b).localeCompare(memoryDay(a)) || a.id.localeCompare(b.id))
  const [opened, setOpened] = useState(false)
  const [setupOpen, setSetupOpen] = useState(true)
  const [study, setStudy] = useState(false)
  const [mode, setMode] = useState<"memories" | "materials">(judgments.length ? "memories" : "materials")
  const [oldIds, setOldIds] = useState<string[]>([]),
    [newIds, setNewIds] = useState<string[]>([])
  const [busy, setBusy] = useState(false),
    [status, setStatus] = useState(""),
    [error, setError] = useState("")
  const [results, setResults] = useState<Result[]>([]),
    [showAll, setShowAll] = useState(false)
  const [invalidResults, setInvalidResults] = useState<string[]>([])
  const [hasRun, setHasRun] = useState(false)
  const run = useRef(0),
    controller = useRef<AbortController | null>(null)
  const signature = JSON.stringify([
    topicId,
    revision,
    refreshToken,
    generator,
    items.map((i) => [i.id, i.revision]),
    memories.map((m) => [m.id, m.revision]),
  ])
  const activeSignature = useRef(signature)
  activeSignature.current = signature
  const selectedOld =
    mode === "memories"
      ? judgments.filter((m) => oldIds.includes(m.id))
      : sorted.filter((i) => oldIds.includes(i.id))
  const selectedNew = sorted.filter((i) => newIds.includes(i.id))
  const oldDays =
    mode === "memories"
      ? judgments.filter((m) => oldIds.includes(m.id)).map(memoryDay)
      : sorted.filter((i) => oldIds.includes(i.id)).map(itemDay)
  const eligibleNew = sorted.filter(
    (i) =>
      oldDays.length > 0 &&
      oldDays.every((d) => d < itemDay(i)) &&
      !(mode === "materials" && oldIds.includes(i.id)),
  )
  const valid =
    selectedOld.length > 0 &&
    selectedNew.length > 0 &&
    oldDays.every((d) => selectedNew.every((i) => d < itemDay(i)))
  const calls = selectedOld.length * 2
  const modelCalls = selectedOld.length * (mode === "memories" ? 1 : 2)
  const stop = () => {
    run.current++
    controller.current?.abort()
    controller.current = null
    setBusy(false)
    setStatus("已停止后续请求。已发送的请求可能仍在处理。")
  }
  useEffect(
    () => () => {
      run.current++
      controller.current?.abort()
    },
    [],
  )
  useEffect(() => {
    if (busy) stop()
    setResults([])
    setInvalidResults([])
    setHasRun(false)
    setStudy(false)
    setError("")
    if (opened) {
      defaults(judgments.length ? "memories" : "materials")
      setStatus("专题、模型或材料版本已变化，请重新确认范围。")
      setSetupOpen(true)
    }
  }, [signature])
  function defaults(next: "memories" | "materials") {
    const latestDay = itemDay(sorted.at(-1) || ({} as KnowledgeItem))
    const old =
      next === "memories"
        ? judgments
            .filter((m) => memoryDay(m) < latestDay)
            .slice(0, 4)
            .map((m) => m.id)
        : sorted
            .filter((i) => itemDay(i) < latestDay)
            .slice(0, 4)
            .map((i) => i.id)
    const days =
      next === "memories"
        ? judgments.filter((m) => old.includes(m.id)).map(memoryDay)
        : sorted.filter((i) => old.includes(i.id)).map(itemDay)
    const maxDay = [...days].sort().at(-1) || ""
    setMode(next)
    setOldIds(old)
    setNewIds(
      sorted
        .filter((i) => !old.includes(i.id) && itemDay(i) > maxDay)
        .slice(0, 6)
        .map((i) => i.id),
    )
    setResults([])
    setInvalidResults([])
    setHasRun(false)
    setError("")
  }
  function openDialog() {
    if (!hasRun) {
      defaults(judgments.length ? "memories" : "materials")
      setStatus("")
      setShowAll(false)
    }
    setSetupOpen(!results.length)
    setOpened(true)
  }
  function toggle(id: string, side: "old" | "new") {
    const current = side === "old" ? oldIds : newIds
    const max = side === "old" ? 4 : 6
    const next = current.includes(id)
      ? current.filter((x) => x !== id)
      : current.length < max
        ? [...current, id]
        : current
    if (side === "old") {
      setOldIds(next)
      const days =
        mode === "memories"
          ? judgments.filter((m) => next.includes(m.id)).map(memoryDay)
          : sorted.filter((i) => next.includes(i.id)).map(itemDay)
      setNewIds(
        newIds.filter((id) => {
          const item = sorted.find((i) => i.id === id)
          return (
            !!item &&
            days.length > 0 &&
            days.every((d) => d < itemDay(item)) &&
            !(mode === "materials" && next.includes(id))
          )
        }),
      )
    } else setNewIds(next)
    setResults([])
    setInvalidResults([])
    setHasRun(false)
  }
  async function post(body: object, signal: AbortSignal) {
    const response = await fetch("/api/knowledge/topic/semantic", {
      method: "POST",
      headers: { "X-Lab": "1", "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    })
    const value = await response.json().catch(() => ({ error: "本机服务无响应，请重试。" }))
    if (!response.ok) {
      if ((response.status === 400 || response.status === 422) && value.error === invalidResultMessage)
        throw new ModelValidationError(invalidResultMessage)
      throw new Error(value.error || "模型复核失败。")
    }
    return value
  }
  async function start() {
    if (!valid || !generator || busy) return
    const token = ++run.current,
      snapshot = signature,
      abort = new AbortController()
    controller.current = abort
    const common = {
      id: topicId,
      revision,
      generator,
      cloudConfirmed: true,
      ...(study ? { study: true } : {}),
    }
    const previous =
      mode === "memories"
        ? judgments
            .filter((m) => oldIds.includes(m.id))
            .map((m) => ({
              id: m.id,
              revision: m.revision,
              name: m.history[0].statement,
              kind: "memory" as const,
            }))
        : sorted
            .filter((i) => oldIds.includes(i.id))
            .map((i) => ({ id: i.id, revision: i.revision, name: i.title, kind: "source" as const }))
    const newer = selectedNew.map((i) => ({ id: i.id, revision: i.revision, name: i.title }))
    const isActive = () =>
      token === run.current && activeSignature.current === snapshot && !abort.signal.aborted
    setBusy(true)
    setError("")
    setResults([])
    setInvalidResults([])
    setHasRun(true)
    setShowAll(false)
    setStatus("正在建立旧认识…")
    let invalidCount = 0
    let noProposalCount = 0
    const skipInvalid = (label: string) => {
      invalidCount++
      setInvalidResults((current) => [...current, label])
    }
    try {
      const bases: { baseline: Baseline; source: string }[] = []
      for (const old of previous) {
        if (!isActive()) return
        setStatus(`建立旧认识：${old.name}`)
        let value
        try {
          value = await post(
            { ...common, mode: "baseline", [old.kind]: { id: old.id, revision: old.revision } },
            abort.signal,
          )
        } catch (e) {
          if (!isActive()) return
          if (e instanceof ModelValidationError) {
            skipInvalid(`建立旧认识：${old.name}`)
            continue
          }
          throw e
        }
        if (!isActive()) return
        if (value.baseline === null) {
          noProposalCount++
          continue
        }
        const baseline = value.baseline as Baseline | undefined
        if (
          !baseline ||
          typeof baseline.token !== "string" ||
          !baseline.token ||
          typeof baseline.statement !== "string" ||
          (study &&
            old.kind === "source" &&
            (typeof baseline.observation !== "string" || typeof baseline.falsifier !== "string")) ||
          !Array.isArray(baseline.evidence) ||
          !baseline.evidence.every(validEvidence) ||
          (old.kind === "memory" &&
            (baseline.memoryId !== old.id || baseline.memoryRevision !== old.revision)) ||
          (old.kind === "source" &&
            (baseline.evidence.length !== 1 ||
              !baseline.evidence.every((e) => e.id === old.id && e.revision === old.revision))) ||
          (old.kind === "memory" &&
            (!baseline.evidence.length ||
              baseline.evidence.length > 3 ||
              !baseline.evidence.every((e) =>
                judgments
                  .find((m) => m.id === old.id)
                  ?.history[0]?.evidence.some((prior) => prior.id === e.id && prior.revision === e.revision),
              )))
        )
          throw Error("旧认识返回格式或版本不符，已停止后续复核。")
        bases.push({ baseline, source: old.name })
      }
      if (!bases.length) {
        setStatus(
          invalidCount === previous.length
            ? "全部旧认识均未通过校验，没有可采用的结果。"
            : `没有形成可复核的旧认识：${noProposalCount} 条无提案，${invalidCount} 条未通过校验。`,
        )
        return
      }
      let completed = 0
      for (const base of bases) {
        if (!isActive()) return
        setStatus(`复核 ${completed + 1} / ${bases.length}：${base.source}`)
        let value
        try {
          value = await post(
            {
              ...common,
              mode: "review",
              token: base.baseline.token,
              materials: newer.map(({ id, revision }) => ({ id, revision })),
            },
            abort.signal,
          )
        } catch (e) {
          if (!isActive()) return
          if (e instanceof ModelValidationError) {
            skipInvalid(`复核结果：${base.source}`)
            continue
          }
          throw e
        }
        if (!isActive()) return
        const suggestion = value.suggestion as Suggestion | undefined
        if (
          !suggestion ||
          !Object.hasOwn(labels, suggestion.impact) ||
          typeof suggestion.statement !== "string" ||
          typeof suggestion.reason !== "string" ||
          (suggestion.addition !== undefined && typeof suggestion.addition !== "string") ||
          !Array.isArray(suggestion.evidence) ||
          !suggestion.evidence.every(
            (e) => validEvidence(e) && newer.some((n) => n.id === e.id && n.revision === e.revision),
          )
        )
          throw Error("模型结果格式或证据版本不符，已停止后续复核。")
        setResults((current) => [...current, { ...base, suggestion, study }])
        setSetupOpen(false)
        completed++
      }
      if (isActive())
        setStatus(
          completed
            ? `已完成 ${completed} 条旧认识的复核；${noProposalCount} 条无提案，${invalidCount} 条未通过校验。`
            : `没有可采用的复核结果：${noProposalCount} 条无提案，${invalidCount} 条未通过校验。`,
        )
    } catch (e) {
      if (isActive()) {
        setError(problem(e))
        setStatus("复核中断，已完成的结果仍可查看。")
      }
    } finally {
      if (token === run.current) {
        controller.current = null
        setBusy(false)
      }
    }
  }
  async function draft(result: Result, addition = false, preserve = false) {
    if (addition && (result.study || !hasAddition(result.suggestion))) return
    if (
      preserve &&
      (!result.study ||
        result.baseline.memoryId ||
        !["support", "insufficient"].includes(result.suggestion.impact))
    )
      return
    if (
      result.study &&
      !preserve &&
      (result.suggestion.impact === "support" || result.suggestion.impact === "insufficient")
    )
      return
    setError("")
    const marker = run.current
    try {
      const latest = await request<{
        topic: { revision: number }
        materials: { item: KnowledgeItem }[]
        memories?: Memory[]
      }>("knowledge/topic?id=" + encodeURIComponent(topicId) + "&compact=1")
      if (marker !== run.current) return
      if (activeSignature.current !== signature || latest.topic.revision !== revision)
        throw Error("专题已变化，请重新进行模型复核。")
      if (
        result.baseline.memoryId &&
        !latest.memories?.some(
          (m) => m.id === result.baseline.memoryId && m.revision === result.baseline.memoryRevision,
        )
      )
        throw Error("判断版本已变化，请刷新后重新复核。")
      const all = preserve
        ? result.baseline.evidence
        : [...result.baseline.evidence, ...result.suggestion.evidence]
      const seen = new Map<string, MemoryEvidence>()
      for (const entry of all) {
        const previous = seen.get(entry.id)
        if (
          previous &&
          (previous.revision !== entry.revision ||
            previous.page !== entry.page ||
            previous.excerpt !== entry.excerpt)
        )
          throw Error("同一材料包含多个不同摘录，请先核查，再手动记录判断。")
        seen.set(entry.id, entry)
      }
      if (
        all.some(
          (e) =>
            !latest.materials.some(
              (m) => m.item.id === e.id && m.item.revision === e.revision && !m.item.archived,
            ),
        )
      )
        throw Error("证据版本已变化或归档，请刷新后重新复核。")
      setOpened(false)
      useDraft({
        ...(!addition && !preserve
          ? { memoryId: result.baseline.memoryId, memoryRevision: result.baseline.memoryRevision }
          : {}),
        statement: preserve
          ? `待验证：${result.baseline.statement}\n检验条件：${result.baseline.falsifier}`
          : addition
            ? result.suggestion.addition!
            : result.suggestion.statement,
        reason: preserve
          ? `原文观察：${result.baseline.observation}`
          : result.study
            ? `原预测：${clip(result.baseline.statement, 850)}\n复核原因：${clip(result.suggestion.reason, 850)}`
            : result.suggestion.reason,
        impact: result.suggestion.impact,
        evidence: all,
      })
    } catch (e) {
      if (marker === run.current) setError(problem(e))
    }
  }
  function evidence(e: MemoryEvidence) {
    const item = items.find((i) => i.id === e.id),
      url = safe(e.url)
    return (
      <div key={`${e.id}:${e.revision}:${e.page}`} className="border-t py-3 text-sm">
        <button
          className="text-left font-medium hover:underline"
          onClick={() => {
            if (busy) stop()
            setOpened(false)
            openItem(e.id)
          }}
          title="打开当前材料"
        >
          {e.title}
        </button>
        <span className="text-xs text-neutral-500">
          {" "}
          · {day(e.published) || "日期未知"} · v{e.revision}
          {item?.kind === "file" && e.page > 0 ? ` · 第 ${e.page} 页` : ""}
        </span>
        <p className="mt-2 whitespace-pre-wrap leading-6 text-neutral-600 [overflow-wrap:anywhere]">
          {e.excerpt}
        </p>
        {url && (
          <a href={url} target="_blank" rel="noopener noreferrer" className="text-xs underline">
            查看来源 ↗
          </a>
        )}
      </div>
    )
  }
  const ordered = [...results].sort(
    (a, b) =>
      (a.study ? rank[a.suggestion.impact] : resultRank(a.suggestion)) -
      (b.study ? rank[b.suggestion.impact] : resultRank(b.suggestion)),
  )
  return (
    <>
      <Button variant="ghost" size="sm" className="rounded-full" onClick={openDialog}>
        模型复核
      </Button>
      <Dialog
        open={opened}
        onOpenChange={(v) => {
          if (!v && busy) stop()
          setOpened(v)
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>模型复核</DialogTitle>
            <DialogDescription>
              先建立旧认识，再逐条结合新材料核查。个别结果未通过校验会跳过，不自动重试；不会自动保存判断。
            </DialogDescription>
          </DialogHeader>
          {!generator ? (
            <div className="space-y-3 text-sm">
              <p>尚未选择生成模型。</p>
              <Button
                variant="outline"
                onClick={() => {
                  setOpened(false)
                  openSettings()
                }}
              >
                前往模型与检索
              </Button>
            </div>
          ) : (
            <>
              {ordered.length > 0 && (
                <div className="border-t pt-4 space-y-4">
                  {(showAll ? ordered : ordered.slice(0, 1)).map((result, index) => (
                    <article key={index} className="border-b pb-4 text-sm">
                      <p className="text-xs text-neutral-500">
                        {!result.study && hasAddition(result.suggestion)
                          ? "原认识保留 · 可补充"
                          : result.study && result.suggestion.impact === "insufficient"
                            ? "依据不足 · 待验证"
                            : labels[result.suggestion.impact]}
                      </p>
                      {result.study && result.baseline.observation && (
                        <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
                          <strong>原文观察：</strong>
                          {result.baseline.observation}
                        </p>
                      )}
                      <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
                        <strong>
                          {result.study && !result.baseline.memoryId ? "待验证判断：" : "原认识："}
                        </strong>
                        {result.baseline.statement}
                      </p>
                      {result.study && result.baseline.falsifier && (
                        <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
                          <strong>可能推翻的条件：</strong>
                          {result.baseline.falsifier}
                        </p>
                      )}
                      {result.suggestion.impact !== "insufficient" &&
                        (!result.study || result.suggestion.impact !== "support") &&
                        result.suggestion.statement.trim() !== result.baseline.statement.trim() && (
                          <p className="mt-2">
                            <strong>建议：</strong>
                            {result.suggestion.statement}
                          </p>
                        )}
                      {!result.study && hasAddition(result.suggestion) && (
                        <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
                          <strong>补充认识：</strong>
                          {result.suggestion.addition}
                        </p>
                      )}
                      <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
                        <strong>原因：</strong>
                        {visibleReason(result.suggestion.reason)}
                      </p>
                      <details className="mt-3">
                        <summary className="cursor-pointer">核查两侧依据</summary>
                        <p className="mt-3 text-xs text-neutral-500">原认识的依据</p>
                        {result.baseline.evidence.map(evidence)}
                        <p className="mt-3 text-xs text-neutral-500">新材料</p>
                        {result.suggestion.evidence.length ? (
                          result.suggestion.evidence.map(evidence)
                        ) : (
                          <p className="mt-2 text-xs text-neutral-500">未选出可引用的新原句</p>
                        )}
                      </details>
                      {!result.study && hasAddition(result.suggestion) && (
                        <Button
                          size="sm"
                          variant="outline"
                          className="mt-3"
                          disabled={busy}
                          onClick={() => void draft(result, true)}
                        >
                          另存补充认识
                        </Button>
                      )}
                      {result.study &&
                        !result.baseline.memoryId &&
                        (result.suggestion.impact === "support" ||
                          result.suggestion.impact === "insufficient") && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="mt-3"
                            disabled={busy}
                            onClick={() => void draft(result, false, true)}
                          >
                            保留为待验证判断
                          </Button>
                        )}
                      {result.suggestion.impact !== "insufficient" &&
                        (!result.study || result.suggestion.impact !== "support") && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="mt-3"
                            disabled={busy}
                            onClick={() => void draft(result)}
                          >
                            {result.baseline.memoryId ? "复核并更新判断" : "复核并新建判断"}
                          </Button>
                        )}
                    </article>
                  ))}
                  {ordered.length > 1 && (
                    <Button variant="ghost" size="sm" onClick={() => setShowAll(!showAll)}>
                      {showAll ? "收起" : `查看其他 ${ordered.length - 1} 条`}
                    </Button>
                  )}
                </div>
              )}
              <details
                open={setupOpen}
                onToggle={(event) => setSetupOpen(event.currentTarget.open)}
                className="space-y-3"
              >
                <summary className="cursor-pointer text-sm">
                  {ordered.length ? "查看或调整复核范围" : "复核范围与发送说明"}
                </summary>
                <label className="flex items-start gap-2 text-sm">
                  <Checkbox
                    aria-label="从全文检验预测"
                    checked={study}
                    disabled={busy}
                    onCheckedChange={(checked) => {
                      setStudy(checked === true)
                      setResults([])
                      setInvalidResults([])
                      setHasRun(false)
                      setStatus("")
                      setError("")
                    }}
                  />
                  <span>从全文检验预测</span>
                </label>
                <p className="text-sm">
                  模型：{generator}。
                  {cloudName(generator) ? `开始后发送至 ${cloudName(generator)}：` : "开始后发送："}
                  {study
                    ? "逐页在本机选择的全文片段，每份最多 12000 个正文字符和标题；复核时还包含旧判断与依据。"
                    : "所选标题、前 4000 字内可用原句及必要的旧判断摘录。"}
                </p>
                <label className="grid gap-1 text-sm">
                  旧认识来源
                  <select
                    aria-label="旧认识来源"
                    disabled={busy}
                    value={mode}
                    onChange={(e) => defaults(e.target.value as "memories" | "materials")}
                    className="rounded-md border p-2"
                  >
                    <option value="memories" disabled={!judgments.length}>
                      已有判断
                    </option>
                    <option value="materials">资料</option>
                  </select>
                </label>
                <p className="text-xs text-neutral-500">按发布日期选择最多 4 条旧认识与 6 份较新的材料。</p>
                {(sorted.length < items.length || judgments.length < memories.length) && (
                  <p className="text-xs text-neutral-500">
                    未列出无可靠发布日期的材料，以及依据缺少日期、已归档、已过期或超过 3
                    份的判断。可在文件编辑中补填发表日期。
                  </p>
                )}
                <div className="grid gap-4 sm:grid-cols-2">
                  <fieldset>
                    <legend className="text-sm font-medium">旧认识（{oldIds.length}/4）</legend>
                    <div className="mt-2 max-h-44 overflow-y-auto border-t">
                      {mode === "memories"
                        ? judgments.map((m) => (
                            <label key={m.id} className="flex items-start gap-2 border-b py-2 text-sm">
                              <Checkbox
                                checked={oldIds.includes(m.id)}
                                disabled={busy || (!oldIds.includes(m.id) && oldIds.length >= 4)}
                                onCheckedChange={() => toggle(m.id, "old")}
                              />
                              <span className="min-w-0">
                                <span className="block text-xs text-neutral-500">{memoryDay(m)}</span>
                                <span
                                  className="line-clamp-2 [overflow-wrap:anywhere]"
                                  title={m.history[0].statement}
                                >
                                  {m.history[0].statement}
                                </span>
                              </span>
                            </label>
                          ))
                        : sorted.map((i) => (
                            <label key={i.id} className="flex items-start gap-2 border-b py-2 text-sm">
                              <Checkbox
                                checked={oldIds.includes(i.id)}
                                disabled={
                                  busy ||
                                  newIds.includes(i.id) ||
                                  (!oldIds.includes(i.id) && oldIds.length >= 4)
                                }
                                onCheckedChange={() => toggle(i.id, "old")}
                              />
                              <span className="min-w-0">
                                <span className="block text-xs text-neutral-500">
                                  {itemDay(i)} · v{i.revision}
                                </span>
                                <span className="line-clamp-2 [overflow-wrap:anywhere]" title={i.title}>
                                  {i.title}
                                </span>
                              </span>
                            </label>
                          ))}
                    </div>
                  </fieldset>
                  <fieldset>
                    <legend className="text-sm font-medium">新材料（{newIds.length}/6）</legend>
                    <div className="mt-2 max-h-44 overflow-y-auto border-t">
                      {eligibleNew.map((i) => (
                        <label key={i.id} className="flex items-start gap-2 border-b py-2 text-sm">
                          <Checkbox
                            checked={newIds.includes(i.id)}
                            disabled={
                              busy ||
                              (mode === "materials" && oldIds.includes(i.id)) ||
                              (!newIds.includes(i.id) && newIds.length >= 6)
                            }
                            onCheckedChange={() => toggle(i.id, "new")}
                          />
                          <span className="min-w-0">
                            <span className="block text-xs text-neutral-500">
                              {itemDay(i)} · v{i.revision}
                            </span>
                            <span className="line-clamp-2 [overflow-wrap:anywhere]" title={i.title}>
                              {i.title}
                            </span>
                          </span>
                        </label>
                      ))}
                    </div>
                  </fieldset>
                </div>
                {!valid && (
                  <p className="text-sm text-amber-800">
                    请选择有严格先后日期的旧认识和新材料。同一天或日期未知的材料无法确定先后，仍可使用本机复核。
                  </p>
                )}
                <p className="text-xs text-neutral-500">
                  最多 {modelCalls} 次模型调用（{calls} 次请求）：先建立 {selectedOld.length}{" "}
                  条旧认识，再各复核一次所选新材料。
                </p>
              </details>
              {status && (
                <p role="status" className="text-sm text-neutral-600">
                  {status}
                </p>
              )}
              {invalidResults.length > 0 && (
                <div className="text-sm text-neutral-600">
                  <p>未通过校验，以下结果未采用：</p>
                  <ul className="mt-1 list-disc pl-5">
                    {invalidResults.map((label, index) => (
                      <li key={index} className="[overflow-wrap:anywhere]">
                        {label}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {error && (
                <p role="alert" className="text-sm text-red-700">
                  {error}
                </p>
              )}

              <DialogFooter>
                {busy ? (
                  <Button variant="outline" onClick={stop}>
                    停止后续复核
                  </Button>
                ) : (
                  <Button disabled={!valid} onClick={() => void start()}>
                    {hasRun ? "重新复核" : "开始复核"}
                  </Button>
                )}
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
