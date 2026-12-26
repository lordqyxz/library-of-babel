import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Textarea } from "@/components/ui/textarea"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { problem, request } from "./desk"
import type { KnowledgeDetail, KnowledgeItem } from "./knowledge"

export type TopicId = "physical" | "embodied" | `user-${string}`
export type MemoryEvidence = {
  id: string
  revision: number
  title: string
  url: string
  published: string
  excerpt: string
  page: number
  stale?: boolean
  archived?: boolean
  match?: string
}
type Impact = "initial" | "support" | "limit" | "refute" | "insufficient"
export type Memory = {
  id: string
  topic: TopicId
  revision: number
  history: {
    revision: number
    statement: string
    reason: string
    impact: Impact
    created: string
    evidence: MemoryEvidence[]
  }[]
  pending: MemoryEvidence[]
}
export type MemoryTopic = {
  id: TopicId
  name: string
  revision: number
  asOf?: string
  items: KnowledgeItem[]
  memories: Memory[]
}
type Props = {
  scope: TopicId | "all"
  topics: MemoryTopic[]
  open: (id: string) => void
  reload: (memory?: Memory) => Promise<void>
  compact?: boolean
  onDraftConsumed?: () => void
  initialDraft?: {
    token: number
    memoryId?: string
    memoryRevision?: number
    evidenceId?: string
    evidence?: MemoryEvidence[]
    statement?: string
    reason?: string
    impact?: Impact
  }
}
const impacts: Record<Impact, string> = {
  initial: "初始判断",
  support: "支持",
  limit: "限制",
  refute: "推翻",
  insufficient: "依据不足",
}
const safe = (url: string) => (/^https?:\/\/[^\s<>]+$/i.test(url) ? url : undefined)

type Draft = {
  topic: TopicId | ""
  memory?: Memory
  statement: string
  reason: string
  impact: Impact
  ids: string[]
  versions: Record<string, number>
  page: Record<string, string>
  excerpt: Record<string, string>
}
export function TopicMemory({
  scope,
  topics,
  open,
  reload,
  compact = false,
  initialDraft,
  onDraftConsumed,
}: Props) {
  const [draft, setDraft] = useState<Draft | null>(null),
    [confirm, setConfirm] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("")
  const [preview, setPreview] = useState<KnowledgeDetail | null>(null),
    [loading, setLoading] = useState("")
  const previewVersion = useRef(0)
  useEffect(
    () => () => {
      previewVersion.current++
    },
    [],
  )
  const visible = topics.filter((t) => scope === "all" || t.id === scope)
  const current = topics.find((t) => t.id === draft?.topic)
  const selected =
    current?.items.filter((i) => draft?.ids.includes(i.id) && draft.versions[i.id] === i.revision) || []
  const staleSelection = !!draft && selected.length !== draft.ids.length
  function start(memory?: Memory) {
    previewVersion.current++
    setDraft({
      topic: memory?.topic || (scope === "all" ? "" : scope),
      memory,
      statement: memory?.history[0]?.statement || "",
      reason: "",
      impact: memory ? "support" : "initial",
      ids: [],
      versions: {},
      page: {},
      excerpt: {},
    })
    setError("")
    setPreview(null)
    setConfirm(false)
  }
  function change(p: Partial<Draft>) {
    if (p.topic !== undefined) {
      previewVersion.current++
      setLoading("")
      setPreview(null)
    }
    setDraft((old) => (old ? { ...old, ...p } : old))
    setError("")
  }
  async function showPreview(item: KnowledgeItem) {
    const token = ++previewVersion.current
    setLoading(item.id)
    setError("")
    try {
      const { item: detail } = await request<{ item: KnowledgeDetail }>(
        "knowledge/item?id=" + encodeURIComponent(item.id),
      )
      if (detail.revision !== item.revision || detail.archived)
        throw Error("材料版本已变化，请关闭并刷新专题后重试。")
      if (token === previewVersion.current) setPreview(detail)
    } catch (e) {
      if (token === previewVersion.current) setError(problem(e))
    } finally {
      if (token === previewVersion.current) setLoading("")
    }
  }
  async function save() {
    if (!draft || !current || busy || staleSelection) return
    setBusy(true)
    setError("")
    try {
      const evidence = selected.map((i) => ({
        id: i.id,
        revision: i.revision,
        ...(draft.page[i.id]?.trim() ? { page: Number(draft.page[i.id]) } : {}),
        ...(draft.excerpt[i.id]?.trim() ? { excerpt: draft.excerpt[i.id] } : {}),
      }))
      const saved = await request<{ memory: Memory }>("knowledge/topic/memory", {
        id: current.id,
        revision: current.revision,
        ...(draft.memory ? { memoryId: draft.memory.id, memoryRevision: draft.memory.revision } : {}),
        statement: draft.statement,
        reason: draft.reason,
        impact: draft.memory ? draft.impact : "initial",
        evidence,
      })
      setDraft(null)
      setConfirm(false)
      await reload(saved.memory)
    } catch (e) {
      setError(problem(e))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (!initialDraft || !initialDraft.token) return
    const topic = topics.find((t) => t.id === scope)
    if (!topic) return
    const memory = initialDraft.memoryId
      ? topic.memories.find((m) => m.id === initialDraft.memoryId)
      : undefined
    if (
      initialDraft.memoryId &&
      (!memory ||
        (initialDraft.memoryRevision !== undefined && memory.revision !== initialDraft.memoryRevision))
    ) {
      setError("判断版本已变化，请刷新后重新复核。")
      onDraftConsumed?.()
      return
    }
    start(memory)
    const available = new Map(topic.items.map((item) => [item.id, item]))
    const original = (memory?.history[0]?.evidence || [])
      .filter((e) => !e.stale && !e.archived && available.get(e.id)?.revision === e.revision)
      .map((e) => e.id)
    const suggestion =
      initialDraft.evidenceId && available.has(initialDraft.evidenceId) ? initialDraft.evidenceId : undefined
    const ids = [
      ...new Set([
        ...original.filter((id) => id !== suggestion).slice(0, suggestion ? 19 : 20),
        ...(suggestion ? [suggestion] : []),
      ]),
    ]
    const suggested = (initialDraft.evidence || []).filter(
      (e) => !e.stale && !e.archived && available.get(e.id)?.revision === e.revision,
    )
    const combined = [...new Set([...ids, ...suggested.map((e) => e.id)])].slice(0, 20)
    const versions = Object.fromEntries(combined.map((id) => [id, available.get(id)!.revision]))
    const page = Object.fromEntries(
      suggested
        .filter((e) => combined.includes(e.id) && available.get(e.id)?.kind === "file" && e.page > 0)
        .map((e) => [e.id, String(e.page)]),
    )
    const excerpt = Object.fromEntries(
      suggested.filter((e) => combined.includes(e.id) && e.excerpt).map((e) => [e.id, e.excerpt]),
    )
    setDraft((old) =>
      old
        ? {
            ...old,
            ids: combined,
            versions,
            page,
            excerpt,
            statement: initialDraft.statement ?? old.statement,
            reason: initialDraft.reason ?? old.reason,
            impact: old.memory ? (initialDraft.impact ?? old.impact) : "initial",
          }
        : old,
    )
    onDraftConsumed?.()
  }, [initialDraft?.token])

  function evidence(e: MemoryEvidence) {
    const item = topics.flatMap((t) => t.items).find((i) => i.id === e.id)
    return (
      <div key={e.id + ":" + e.revision + ":" + e.page} className="border-t border-neutral-100 py-3 text-sm">
        <div className="flex flex-wrap items-baseline gap-2">
          <button
            onClick={() => open(e.id)}
            title="打开当前材料"
            className="text-left font-medium hover:underline [overflow-wrap:anywhere]"
          >
            {e.title}
          </button>
          <span className="text-xs text-neutral-500">
            v{e.revision}
            {item?.kind === "file" && e.page > 0 ? ` · 第 ${e.page} 页` : ""}
            {e.published ? ` · ${e.published.slice(0, 10)}` : " · 日期未知"}
          </span>
          {(e.stale || e.archived) && (
            <span className="text-xs text-amber-800">{e.archived ? "已归档" : "当前版本已变化"}</span>
          )}
        </div>
        {e.match && <p className="mt-1 text-xs text-neutral-500">{e.match}</p>}
        <p className="mt-2 whitespace-pre-wrap leading-6 text-neutral-600 [overflow-wrap:anywhere]">
          {e.excerpt}
        </p>
        {safe(e.url) && (
          <a
            className="mt-1 inline-block text-xs text-neutral-500 underline"
            href={safe(e.url)}
            target="_blank"
            rel="noopener noreferrer"
          >
            打开来源
          </a>
        )}
      </div>
    )
  }
  return (
    <section className={compact ? "" : "pt-5"}>
      {!compact && (
        <div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm leading-6 text-neutral-500">
              记录有证据的判断。新材料仅提示复核，不会自动改写判断。
            </p>
            <Button className="rounded-full" onClick={() => start()}>
              新建判断
            </Button>
          </div>
          {visible.flatMap((t) => t.memories.map((m) => ({ topic: t, memory: m }))).length === 0 ? (
            <p className="border-t py-10 text-sm text-neutral-500">
              还没有研究记忆。选择专题材料，建立第一个有依据的判断。
            </p>
          ) : (
            visible.flatMap((t) =>
              t.memories.map((m) => (
                <article key={m.id} className="border-t border-neutral-200 py-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <span className="text-xs text-neutral-500">
                        {t.name} · 第 {m.revision} 版 · {impacts[m.history[0].impact]}
                      </span>
                      <h3 className="mt-2 whitespace-pre-wrap text-base leading-7 font-medium [overflow-wrap:anywhere]">
                        {m.history[0].statement}
                      </h3>
                      {m.history[0].reason && (
                        <p className="mt-2 text-sm leading-6 text-neutral-600">{m.history[0].reason}</p>
                      )}
                    </div>
                    <Button size="sm" variant="outline" className="rounded-full" onClick={() => start(m)}>
                      更新判断
                    </Button>
                  </div>
                  <details className="mt-3 text-sm">
                    <summary className="text-neutral-600">当前证据 {m.history[0].evidence.length}</summary>
                    {m.history[0].evidence.map(evidence)}
                  </details>
                  {m.pending.length > 0 && (
                    <details className="mt-3 text-sm">
                      <summary className="text-amber-800">待复核材料 {m.pending.length}</summary>
                      <p className="mt-2 text-xs text-neutral-500">匹配仅供参考，请核实是否改变判断。</p>
                      {m.pending.map(evidence)}
                    </details>
                  )}
                  <details className="mt-3 text-sm">
                    <summary className="text-neutral-600">历史版本 {m.history.length}</summary>
                    {m.history.map((entry) => (
                      <div key={entry.revision} className="mt-3 rounded-xl bg-neutral-50 p-4">
                        <p className="text-xs text-neutral-500">
                          第 {entry.revision} 版 · {impacts[entry.impact]} ·{" "}
                          {entry.created.replace("T", " ").slice(0, 16)}
                        </p>
                        <p className="mt-2 whitespace-pre-wrap leading-6">{entry.statement}</p>
                        {entry.reason && <p className="mt-2 text-neutral-600">原因：{entry.reason}</p>}
                        {entry.evidence.map(evidence)}
                      </div>
                    ))}
                  </details>
                </article>
              )),
            )
          )}
        </div>
      )}
      <Dialog
        open={!!draft}
        onOpenChange={(v) => {
          if (!v && !busy) {
            previewVersion.current++
            setDraft(null)
            setConfirm(false)
          }
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{draft?.memory ? "更新判断" : "新建判断"}</DialogTitle>
            <DialogDescription>判断和所选材料的版本、摘录将作为快照保存。确认前不会写入。</DialogDescription>
          </DialogHeader>
          {draft &&
            (!confirm ? (
              <div className="grid gap-4 text-sm">
                <label className="grid gap-2">
                  所属课题
                  <select
                    aria-label="记忆所属课题"
                    value={draft.topic}
                    disabled={!!draft.memory}
                    className="rounded-lg border bg-white px-3 py-2"
                    onChange={(e) => {
                      change({
                        topic: e.target.value as TopicId | "",
                        ids: [],
                        versions: {},
                        page: {},
                        excerpt: {},
                      })
                      setPreview(null)
                    }}
                  >
                    <option value="">请选择课题</option>
                    {visible.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="grid gap-2">
                  判断
                  <Textarea
                    aria-label="研究判断"
                    maxLength={4000}
                    value={draft.statement}
                    onChange={(e) => change({ statement: e.target.value })}
                  />
                </label>
                {draft.memory && (
                  <label className="grid gap-2">
                    本次复核
                    <select
                      aria-label="复核结果"
                      className="rounded-lg border bg-white px-3 py-2"
                      value={draft.impact}
                      onChange={(e) => change({ impact: e.target.value as Impact })}
                    >
                      {(["support", "limit", "refute", "insufficient"] as const).map((v) => (
                        <option key={v} value={v}>
                          {impacts[v]}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <label className="grid gap-2">
                  {draft.memory ? "修改理由" : "判断依据说明（可选）"}
                  <Textarea
                    aria-label="修改理由"
                    maxLength={2000}
                    value={draft.reason}
                    onChange={(e) => change({ reason: e.target.value })}
                  />
                </label>
                <fieldset>
                  <legend className="mb-2">选择证据（1–20 份）</legend>
                  {staleSelection && (
                    <div role="alert" className="mb-2 text-amber-800">
                      所选证据版本已变化或不可用，请清除失效选择后重新选择。{" "}
                      <button
                        type="button"
                        className="underline"
                        onClick={() => {
                          const valid = new Set(selected.map((i) => i.id))
                          change({
                            ids: selected.map((i) => i.id),
                            versions: Object.fromEntries(selected.map((i) => [i.id, i.revision])),
                            page: Object.fromEntries(
                              Object.entries(draft?.page || {}).filter(([id]) => valid.has(id)),
                            ),
                            excerpt: Object.fromEntries(
                              Object.entries(draft?.excerpt || {}).filter(([id]) => valid.has(id)),
                            ),
                          })
                        }}
                      >
                        清除失效选择
                      </button>
                    </div>
                  )}
                  {!current ? (
                    <p className="text-neutral-500">请先选择课题。</p>
                  ) : !current.items.length ? (
                    <p className="text-neutral-500">该课题暂无可用材料，请先收录。</p>
                  ) : (
                    <div className="max-h-64 divide-y overflow-y-auto rounded-xl border">
                      {current.items.map((i) => (
                        <div key={i.id} className="p-3">
                          <div className="flex items-start gap-3">
                            <Checkbox
                              checked={draft.ids.includes(i.id)}
                              disabled={!draft.ids.includes(i.id) && draft.ids.length >= 20}
                              aria-label={"选择证据 " + i.title}
                              onCheckedChange={() =>
                                change({
                                  ids: draft.ids.includes(i.id)
                                    ? draft.ids.filter((x) => x !== i.id)
                                    : [...draft.ids, i.id],
                                  versions: { ...draft.versions, [i.id]: i.revision },
                                  page: draft.ids.includes(i.id)
                                    ? Object.fromEntries(
                                        Object.entries(draft.page).filter(([id]) => id !== i.id),
                                      )
                                    : draft.page,
                                  excerpt: draft.ids.includes(i.id)
                                    ? Object.fromEntries(
                                        Object.entries(draft.excerpt).filter(([id]) => id !== i.id),
                                      )
                                    : draft.excerpt,
                                })
                              }
                            />
                            <div className="min-w-0 flex-1">
                              <p className="font-medium [overflow-wrap:anywhere]">{i.title}</p>
                              <p className="mt-1 text-xs text-neutral-500">
                                v{i.revision} · {i.published ? i.published.slice(0, 10) : "日期未知"}
                              </p>
                            </div>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={!!loading}
                              onClick={() => void showPreview(i)}
                            >
                              预览
                            </Button>
                          </div>
                          {draft.ids.includes(i.id) && (
                            <div className="mt-3 grid gap-2 pl-7">
                              <Input
                                aria-label={"证据页码 " + i.title}
                                type="number"
                                min="1"
                                placeholder="页码（可选）"
                                value={draft.page[i.id] || ""}
                                onChange={(e) => change({ page: { ...draft.page, [i.id]: e.target.value } })}
                              />
                              <Textarea
                                aria-label={"证据摘录 " + i.title}
                                maxLength={1000}
                                placeholder="粘贴所选版本中的原文摘录（可选，留空自动选取）"
                                value={draft.excerpt[i.id] || ""}
                                onChange={(e) =>
                                  change({ excerpt: { ...draft.excerpt, [i.id]: e.target.value } })
                                }
                              />
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </fieldset>
                {preview && (
                  <div className="max-h-48 overflow-auto rounded-xl bg-neutral-50 p-3">
                    <p className="font-medium">
                      {preview.title} · v{preview.revision}
                    </p>
                    {preview.pages.map((p) => (
                      <div key={p.page} className="mt-2">
                        <p className="text-xs text-neutral-500">第 {p.page} 页</p>
                        <p className="whitespace-pre-wrap leading-6 [overflow-wrap:anywhere]">{p.text}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-3 text-sm">
                <p>
                  课题：{current?.name} ·{" "}
                  {draft.memory ? `更新第 ${draft.memory.revision} 版，${impacts[draft.impact]}` : "新建判断"}
                </p>
                <p className="whitespace-pre-wrap font-medium [overflow-wrap:anywhere]">{draft.statement}</p>
                {draft.reason && <p className="whitespace-pre-wrap">原因：{draft.reason}</p>}
                <p>证据：{selected.map((i) => `${i.title} · v${i.revision}`).join("、")}</p>
                <p className="text-neutral-500">确认后保存证据快照。原材料不会被修改。</p>
              </div>
            ))}
          {error && (
            <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-red-700">
              {error}
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  setDraft(null)
                  void reload()
                }}
              >
                刷新专题
              </Button>
            </div>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => {
                if (confirm) setConfirm(false)
                else {
                  previewVersion.current++
                  setDraft(null)
                }
              }}
            >
              {confirm ? "返回编辑" : "取消"}
            </Button>
            {confirm ? (
              <Button disabled={busy || staleSelection} onClick={() => void save()}>
                确认保存
              </Button>
            ) : (
              <Button
                disabled={
                  !draft?.topic ||
                  !draft.statement.trim() ||
                  (!!draft.memory && !draft.reason.trim()) ||
                  !selected.length ||
                  staleSelection ||
                  selected.some((i) => {
                    const p = draft.page[i.id]
                    return !!p && (!/^\d+$/.test(p) || Number(p) < 1)
                  })
                }
                onClick={() => setConfirm(true)}
              >
                检查并确认
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
