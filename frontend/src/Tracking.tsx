import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { cloudName, problem, request } from "./desk"

export type Evidence = {
  id: string
  revision: number
  title: string
  page: number | null
  excerpt: string
  published?: string | null
}
type Material = { id: string; title: string; revision: number; published: string }
export type Track = {
  threadId: string
  turnId: string
  question: string
  version: number
  active: boolean
  keys: string[]
  pending: Material[]
  stale: boolean
  changed: number
  created: string
}
type Belief = {
  id: string
  kind: "inference" | "hypothesis" | "conditional"
  text: string
  condition: string
  test: string
  status: "baseline" | "revised" | "qualified" | "uncertain" | "retained"
  reason: string
  evidence: Evidence[]
}
type Snapshot = {
  event: "start" | "review" | "pause" | "resume"
  threadId: string
  turnId: string
  question: string
  version: number
  created: string
  model: string
  kernel?: string
  beliefs: Belief[]
  reviewed: Material[]
  warnings: string[]
}
type Result = { history: Snapshot[]; track: Track | null }
type Props = {
  threadId: string
  turnId: string
  generator: string
  busy: boolean
  stale: boolean
  initial: Track | undefined
  onChange: (track: Track) => void
  showCitation: (e: Evidence) => Promise<void>
  autoOpen?: boolean
}

const kernelLabel: Record<string, string> = { native: "拾页", pi: "Pi", dsh: "DSH" }
const kindLabel = { inference: "推断", hypothesis: "假设", conditional: "条件判断" } as const
const statusLabel = {
  baseline: "原判断",
  revised: "建议调整",
  qualified: "补充检验条件",
  uncertain: "尚不确定",
  retained: "暂时维持",
} as const

const localTime = (value: string) => {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("zh-CN", {
        year: "numeric",
        month: "numeric",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
}

function Beliefs({
  snapshot,
  previous,
  showCitation,
}: {
  snapshot: Snapshot
  previous?: Snapshot
  showCitation: Props["showCitation"]
}) {
  const counts = (status: Belief["status"]) => snapshot.beliefs.filter((item) => item.status === status).length
  const priority = { revised: 0, qualified: 1, uncertain: 2, retained: 3, baseline: 3 }
  const ordered = [...snapshot.beliefs].sort((a, b) => priority[a.status] - priority[b.status])
  const renderBelief = (belief: Belief, index: number) => {
    const old = previous?.beliefs.find((item) => item.id === belief.id)
    const refs = [...(old?.evidence ?? []), ...belief.evidence].filter(
      (item, i, all) =>
        all.findIndex(
          (e) =>
            e.id === item.id && e.revision === item.revision && e.page === item.page && e.excerpt === item.excerpt,
        ) === i,
    )
    const label = (e: Evidence) =>
      snapshot.event === "start"
        ? "引文"
        : snapshot.reviewed.some((item) => item.id === e.id && item.revision === e.revision)
          ? "新引文"
          : "旧引文"
    return (
      <div key={`${belief.id}-${index}`} className="mt-4 leading-6">
        <p className="text-xs text-neutral-500">
          {kindLabel[belief.kind] || belief.kind} · {statusLabel[belief.status] || belief.status}
        </p>
        {belief.status === "revised" && old && (
          <p className="mt-1 whitespace-pre-wrap text-neutral-600">调整前：{old.text}</p>
        )}
        <p className="mt-1 whitespace-pre-wrap">
          {belief.status === "revised" ? "现在建议：" : ""}
          {belief.text}
        </p>
        {belief.status === "qualified" && (
          <p className="mt-1 whitespace-pre-wrap text-neutral-700">下次如何检验 · {belief.test}</p>
        )}
        {belief.status === "uncertain" && <p className="text-neutral-500">现有证据不足以确定，仍需核实。</p>}
        {belief.reason && <p className="mt-1 whitespace-pre-wrap text-neutral-600">为什么：{belief.reason}</p>}
        {(belief.condition || belief.test || belief.evidence.length > 0 || (old && old.evidence.length > 0)) && (
          <details className="mt-2 text-xs text-neutral-600">
            <summary className="cursor-pointer">条件与引用</summary>
            {belief.condition && <p className="mt-2 whitespace-pre-wrap">适用条件：{belief.condition}</p>}
            {belief.status === "qualified" && old && (
              <p className="mt-2 whitespace-pre-wrap">原检验条件 · {old.test}</p>
            )}
            {belief.status !== "qualified" && belief.test && (
              <p className="mt-2 whitespace-pre-wrap">反证条件：{belief.test}</p>
            )}
            {refs.map((e, i) => (
              <div key={`${e.id}-${i}`} className="mt-2">
                <span>{label(e)} · </span>
                <button
                  type="button"
                  className="text-left underline underline-offset-4"
                  onClick={() => void showCitation(e)}
                >
                  {e.title} · v{e.revision}
                  {e.page ? ` · 第 ${e.page} 页` : ""}
                  {e.published ? ` · ${e.published.slice(0, 10)}` : ""}
                </button>
                <p className="mt-1 whitespace-pre-wrap">“{e.excerpt}”</p>
              </div>
            ))}
          </details>
        )}
      </div>
    )
  }
  const prominent = ordered.filter((item) => priority[item.status] < 3)
  const remaining = ordered.filter((item) => priority[item.status] >= 3)
  return (
    <>
      <p className="mt-3 text-xs text-neutral-500">
        {snapshot.event === "start"
          ? `提取了 ${snapshot.beliefs.length} 条待检验的判断`
          : [
              `已对照 ${snapshot.reviewed.length} 份资料`,
              counts("revised") && `建议调整 ${counts("revised")} 条`,
              counts("qualified") && `补充检验条件 ${counts("qualified")} 条`,
              counts("retained") && `暂时维持 ${counts("retained")} 条`,
              counts("uncertain") && `证据不足 ${counts("uncertain")} 条`,
            ]
              .filter(Boolean)
              .join(" · ")}
      </p>
      {snapshot.beliefs.length === 0 && <p className="mt-2 text-neutral-500">这次没有生成可展示的判断。</p>}
      {prominent.map(renderBelief)}
      {snapshot.event === "start" && remaining.map(renderBelief)}
      {snapshot.event !== "start" && !prominent.length && remaining.length === 1 && remaining.map(renderBelief)}
      {snapshot.event !== "start" && (prominent.length > 0 || remaining.length > 1) && remaining.length > 0 && (
        <details className="mt-3 text-neutral-600">
          <summary className="cursor-pointer text-xs">查看原判断与暂时维持的判断（{remaining.length}）</summary>
          {remaining.map(renderBelief)}
        </details>
      )}
      {snapshot.warnings.map((warning, i) => (
        <p key={i} className="mt-2 text-xs text-neutral-500">
          {warning}
        </p>
      ))}
    </>
  )
}

export function Tracking({
  threadId,
  turnId,
  generator,
  busy,
  stale,
  initial,
  onChange,
  showCitation,
  autoOpen = false,
}: Props) {
  const [open, setOpen] = useState(false)
  const [track, setTrack] = useState<Track | undefined>(initial)
  const [history, setHistory] = useState<Snapshot[]>([])
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const [selected, setSelected] = useState<string[]>([])
  const lock = useRef(false)
  const sectionRef = useRef<HTMLElement>(null)
  useEffect(() => {
    if (initial) setTrack(initial)
  }, [initial])
  const disabled = busy || loading
  const apply = (result: Result) => {
    setHistory(result.history)
    setTrack(result.track || undefined)
    if (result.track) onChange(result.track)
    setSelected([])
    setLoaded(true)
  }
  const load = async () => {
    if (lock.current) return
    lock.current = true
    setLoading(true)
    setError("")
    try {
      apply(
        await request<Result>(
          `knowledge/tracking?threadId=${encodeURIComponent(threadId)}&turnId=${encodeURIComponent(turnId)}`,
        ),
      )
    } catch (e) {
      setError(`读取追踪失败：${problem(e)}`)
    } finally {
      lock.current = false
      setLoading(false)
    }
  }
  useEffect(() => {
    if (!autoOpen) return
    setOpen(true)
    void load()
    requestAnimationFrame(() => sectionRef.current?.scrollIntoView({ block: "center" }))
  }, [autoOpen, threadId, turnId])
  const submit = async (action: "start" | "review" | "pause", active?: boolean) => {
    if (lock.current || busy || !loaded) return
    if (action !== "pause") {
      if (!generator) {
        setError("请先在设置中选择生成模型。历史记录仍可查看。 ")
        return
      }
      if (track ? track.stale : stale) {
        setError("旧依据的版本已变化，请使用现行资料重新开始对话和追踪。")
        return
      }
      if (action === "review" && !selected.length) {
        setError("请先选择本批要复核的资料。")
        return
      }
      const destination = cloudName(generator) || generator
      if (
        !window.confirm(
          `将问题、必要的旧回答、必要的旧依据和${action === "review" ? `所选 ${selected.length} 份新资料` : "所选资料"}发送给 ${destination}，可能包含正文；不会发送其他库资料。最多进行两次模型推理。结果自动保存为研究记录，不改写原文或个人判断。继续吗？`,
        )
      )
        return
    }
    lock.current = true
    setLoading(true)
    setError("")
    try {
      const base = { threadId, turnId, expectedVersion: track?.version ?? 0 }
      const data =
        action === "pause"
          ? { ...base, active }
          : {
              ...base,
              generator,
              cloudConfirmed: !!cloudName(generator),
              ...(action === "review"
                ? {
                    versions: Object.fromEntries(
                      (track?.pending || [])
                        .filter((item) => selected.includes(item.id))
                        .map((item) => [item.id, item.revision]),
                    ),
                  }
                : {}),
            }
      apply(await request<Result>(`knowledge/tracking/${action}`, data))
    } catch (e) {
      setError(`操作未完成：${problem(e)}。请刷新追踪状态后重试。`)
    } finally {
      lock.current = false
      setLoading(false)
    }
  }
  const records = history.filter((snapshot) => snapshot.event !== "pause" && snapshot.event !== "resume")
  const latest = records.at(-1)
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="ml-4 mt-3 px-0 text-xs text-neutral-500"
        disabled={busy}
        onClick={() => {
          const next = !open
          setOpen(next)
          if (next) void load()
        }}
      >
        {track
          ? open
            ? "收起持续追踪"
            : `持续追踪${track.active ? "" : " · 已暂停"}${track.changed ? ` · ${track.changed} 份新资料` : ""}`
          : "持续追踪"}
      </Button>
      {open && (
        <section
          ref={sectionRef}
          className="mt-2 min-w-0 basis-full border-t border-neutral-200 pt-3 text-sm"
          aria-label="持续追踪"
        >
          {loading && (
            <p role="status" className="text-xs text-neutral-500">
              正在处理…
            </p>
          )}
          {error && (
            <p role="alert" className="mt-2 text-red-700">
              {error}{" "}
              <Button variant="ghost" size="sm" disabled={disabled} onClick={() => void load()}>
                刷新后重试
              </Button>
            </p>
          )}
          {loaded && !track && (
            <>
              <p className="leading-6 text-neutral-600">
                持续追踪会保留这次回答中的判断，之后可选择新资料检查认识是否变化。
              </p>
              <Button size="sm" className="mt-2" disabled={disabled || stale} onClick={() => void submit("start")}>
                开始追踪
              </Button>
              {stale && (
                <p className="mt-2 text-xs text-neutral-500">旧依据的版本已变化，请使用现行资料重新开始对话。</p>
              )}
            </>
          )}
          {loaded && track && (
            <>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-500">
                <span>
                  {track.active ? "追踪中" : "已暂停"} · 第 {track.version} 版
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-auto p-0 text-xs"
                  disabled={disabled}
                  onClick={() => void submit("pause", !track.active)}
                >
                  {track.active ? "暂停" : "恢复"}
                </Button>
              </div>
              <p className="mt-2 text-xs text-neutral-500">以下判断由模型提出，仍需验证。</p>
              {latest ? (
                <>
                  <Beliefs snapshot={latest} previous={records.at(-2)} showCitation={showCitation} />
                  <p className="mt-3 text-xs text-neutral-500">
                    第 {latest.version} 版 · {localTime(latest.created)} · {latest.model}
                    {latest.kernel ? ` · ${kernelLabel[latest.kernel]} 内核` : ""}
                  </p>
                </>
              ) : (
                <p className="mt-2 text-neutral-500">暂无追踪记录。</p>
              )}
              {records.length > 1 && (
                <details className="mt-3 text-xs text-neutral-600">
                  <summary className="cursor-pointer">查看旧版（{records.length - 1}）</summary>
                  {records.slice(0, -1).map((snapshot, index) => (
                    <div key={snapshot.version} className="mt-3 border-l border-neutral-200 pl-3">
                      <p>
                        第 {snapshot.version} 版 · {localTime(snapshot.created)} · {snapshot.model}
                        {snapshot.kernel ? ` · ${kernelLabel[snapshot.kernel]} 内核` : ""}
                      </p>
                      <Beliefs snapshot={snapshot} previous={records[index - 1]} showCitation={showCitation} />
                    </div>
                  ))}
                </details>
              )}
              {track.active && (
                <div className="mt-4 border-t border-neutral-100 pt-3">
                  <p className="text-xs text-neutral-500">新增或修订的资料 · 每次最多 8 份</p>
                  {track.pending.length ? (
                    <>
                      <div className="mt-2 flex gap-3 text-xs">
                        <button
                          type="button"
                          className="underline underline-offset-4"
                          disabled={disabled}
                          onClick={() => setSelected(track.pending.slice(0, 8).map((item) => item.id))}
                        >
                          {track.pending.length > 8 ? "选择前 8 份" : "全选"}
                        </button>
                        <button
                          type="button"
                          className="underline underline-offset-4"
                          disabled={disabled}
                          onClick={() => setSelected([])}
                        >
                          清空
                        </button>
                      </div>
                      <div className="mt-2 max-h-48 overflow-auto">
                        {track.pending.map((item) => (
                          <label key={item.id} className="flex cursor-pointer items-start gap-2 py-1.5">
                            <Checkbox
                              checked={selected.includes(item.id)}
                              disabled={disabled || (!selected.includes(item.id) && selected.length >= 8)}
                              onCheckedChange={(checked) =>
                                setSelected((current) =>
                                  checked === true ? [...current, item.id] : current.filter((id) => id !== item.id),
                                )
                              }
                            />
                            <span>{item.title}</span>
                          </label>
                        ))}
                      </div>
                      <p className="mt-2 text-xs text-neutral-500">
                        仅发送必要的旧依据和勾选的资料，需确认后才能复核。
                      </p>
                      <Button
                        size="sm"
                        variant="outline"
                        className="mt-2"
                        disabled={disabled || !selected.length || track.stale}
                        onClick={() => void submit("review")}
                      >
                        复核所选 {selected.length} 份
                      </Button>
                      {track.stale && (
                        <p className="mt-2 text-xs text-neutral-500">
                          旧依据的版本已变化，请使用现行资料重新开始对话和追踪。
                        </p>
                      )}
                    </>
                  ) : (
                    <p className="mt-2 text-neutral-500">暂时没有待复核的新资料。</p>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      )}
    </>
  )
}
