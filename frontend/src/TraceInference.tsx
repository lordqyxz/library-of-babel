import { useEffect, useMemo, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { cloudName, problem, request } from "./desk"
import type { StreamNode } from "./stream"
import "./trace-inference.css"

export type TraceEvidence = { id: string; revision: number; page: number; excerpt: string }
export type TraceEdge = { from: string; to: string; kind: string; reason: string; evidence: TraceEvidence[] }
type Claim = { id: string; statement: string; test: string; evidence: TraceEvidence[] }
type Update = { claimId: string; impact: string; statement: string; reason: string; evidence: TraceEvidence[] }
type Result = {
  edges: TraceEdge[]
  claims: Claim[]
  updates: Update[]
  stats?: { discarded?: Record<string, number> }
}
export type TraceAnalysis = {
  generator: string
  cutoff: string
  items: { id: string; revision: number }[]
  baseline: Result
  later: Result | null
}

type Props = {
  focus: string
  scope: string
  nodes: Map<string, StreamNode>
  generators: string[]
  generator: string
  openModels: () => void
  analysis: TraceAnalysis | null
  onAnalysis: (result: TraceAnalysis | null) => void
  open: (id: string) => void
  selectNode: (id: string) => void
}
export function TraceInference({
  focus,
  scope,
  nodes,
  generators,
  generator,
  openModels,
  analysis,
  onAnalysis,
  open,
  selectNode,
}: Props) {
  const items = useMemo(
    () => [...nodes.values()].filter((n) => n.item).sort((a, b) => a.published.localeCompare(b.published)),
    [nodes],
  )
  const dated = items.filter(
    (n) => /^\d{4}-\d{2}-\d{2}/.test(n.published) && Number.isFinite(Date.parse(n.published)),
  )
  const [dialog, setDialog] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const [cutoff, setCutoff] = useState("")
  const [model, setModel] = useState("")
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const serial = useRef(0)
  const signature = JSON.stringify([focus, items.map((n) => [n.id, n.item?.revision, n.published])])
  const signatureRef = useRefValue(signature)
  const chosen = dated.filter((n) => selected.includes(n.id))
  const laterCount = chosen.filter((n) => n.published.slice(0, 10) > cutoff).length
  const cloud = cloudName(model)
  function prepare() {
    const baseline = analysis
      ? dated.filter(
          (n) =>
            n.published.slice(0, 10) <= analysis.cutoff &&
            analysis.items.some((item) => item.id === n.id && item.revision === n.item?.revision),
        )
      : []
    const initial = baseline.length
      ? [
          ...baseline,
          ...(baseline.length < 12
            ? dated.filter((n) => n.published.slice(0, 10) > analysis!.cutoff).slice(-(12 - baseline.length))
            : []),
        ]
      : dated.slice(-12)
    setSelected(initial.map((n) => n.id))
    setCutoff(
      baseline.length
        ? analysis!.cutoff
        : initial[Math.floor((initial.length - 1) / 2)]?.published.slice(0, 10) || "",
    )
    setModel(generators.includes(generator) ? generator : generators[0] || "")
    setConfirmed(false)
    setError("")
    setDialog(true)
  }
  useEffect(() => {
    const token = ++serial.current
    setDialog(false)
    setBusy(false)
    setConfirmed(false)
    setError("")
    onAnalysis(null)
    request<{ trace: TraceAnalysis | null }>("knowledge/trace?focus=" + encodeURIComponent(focus))
      .then((r) => {
        if (token === serial.current && signature === signatureRef.current) onAnalysis(r.trace)
      })
      .catch((e) => {
        if (token === serial.current && signature === signatureRef.current) setError(problem(e))
      })
    return () => {
      serial.current++
    }
  }, [signature])
  useEffect(() => {
    setConfirmed(false)
  }, [generators.join("\u0000")])
  async function run() {
    const token = ++serial.current
    const requestedSignature = signature
    setBusy(true)
    setError("")
    try {
      const result = await request<TraceAnalysis>("knowledge/trace", {
        focus,
        items: chosen.map((n) => ({ id: n.id, revision: n.item!.revision })),
        cutoff,
        generator: model,
        cloudConfirmed: confirmed,
      })
      if (token === serial.current && requestedSignature === signatureRef.current) {
        onAnalysis(result)
        setDialog(false)
      }
    } catch (e) {
      if (token === serial.current && requestedSignature === signatureRef.current) setError(problem(e))
    } finally {
      if (token === serial.current) setBusy(false)
    }
  }
  const evidence = (list: TraceEvidence[]) =>
    list.map((e, i) => (
      <div className="trace-inference-evidence" key={e.id + i}>
        <span>
          {nodes.get("item:" + e.id)?.title || e.id} · 版本 {e.revision}
          {e.page ? ` · 第 ${e.page} 页` : ""}
        </span>
        <blockquote>“{e.excerpt}”</blockquote>
        <button onClick={() => open(e.id)}>查看材料 ↗</button>
      </div>
    ))
  const updates = analysis?.later?.updates || []
  const changes = updates
    .filter((u) => u.impact !== "insufficient")
    .sort(
      (a, b) =>
        (a.impact === "limit" || a.impact === "refute" ? 0 : 1) -
        (b.impact === "limit" || b.impact === "refute" ? 0 : 1),
    )
  const insufficient = updates.filter((u) => u.impact === "insufficient")
  const claims = analysis?.baseline.claims || []
  const discarded = [analysis?.baseline, analysis?.later].reduce(
    (sum, result) => sum + Object.values(result?.stats?.discarded || {}).reduce((a, b) => a + b, 0),
    0,
  )
  const sources = (list: TraceEvidence[]) => {
    const ids = [...new Set(list.map((e) => e.id))]
    return (
      ids.length > 0 && (
        <div className="trace-inference-sources">
          依据材料：
          {ids.map((id) => (
            <button key={id} onClick={() => selectNode(id)}>
              {nodes.get("item:" + id)?.title || id}
            </button>
          ))}
        </div>
      )
    )
  }
  const change = (u: Update, i: number) => (
    <article className="trace-inference-change" key={u.claimId + i}>
      <small>
        {(
          {
            support: "模型认为支持",
            limit: "模型提出收窄",
            refute: "模型提出反驳",
            insufficient: "模型认为证据不足",
          } as Record<string, string>
        )[u.impact] || u.impact}
      </small>
      <p>旧判断：{claims.find((c) => c.id === u.claimId)?.statement || u.claimId}</p>
      {sources(claims.find((c) => c.id === u.claimId)?.evidence || [])}
      <strong>{u.impact === "insufficient" ? "尚不足以更新" : "建议复核：" + u.statement}</strong>
      <p>{u.reason}</p>
      {sources(u.evidence)}
      {u.evidence.length > 0 && (
        <details>
          <summary>查看引用原文（{u.evidence.length}）</summary>
          {evidence(u.evidence)}
        </details>
      )}
    </article>
  )
  return (
    <>
      <Button className="trace-inference-trigger" variant="outline" size="sm" onClick={prepare}>
        自动梳理
      </Button>
      <Dialog open={dialog} onOpenChange={setDialog}>
        <DialogContent className="trace-inference-dialog">
          <DialogHeader>
            <DialogTitle>自动梳理研究脉络</DialogTitle>
            <DialogDescription>范围：{scope}。选择已入库且有日期的资料，最多 12 篇。</DialogDescription>
          </DialogHeader>
          <div className="trace-inference-form">
            <div className="trace-inference-list">
              {items.map((n) => {
                const valid = dated.includes(n)
                return (
                  <label key={n.id}>
                    <input
                      type="checkbox"
                      checked={selected.includes(n.id)}
                      disabled={!valid || (!selected.includes(n.id) && selected.length >= 12)}
                      onChange={(e) => {
                        setConfirmed(false)
                        setSelected((s) => (e.target.checked ? [...s, n.id] : s.filter((id) => id !== n.id)))
                      }}
                    />
                    <span>
                      {n.title}
                      <small>
                        {valid ? n.published.slice(0, 10) : "日期缺失，请先补齐"} · 版本 {n.item!.revision}
                      </small>
                    </span>
                  </label>
                )
              })}
              {!items.length && <p>当前范围没有已入库资料。</p>}
            </div>
            <label>
              基线截止日{" "}
              <input
                type="date"
                value={cutoff}
                onChange={(e) => {
                  setConfirmed(false)
                  setCutoff(e.target.value)
                }}
              />
            </label>
            <p>
              已选 {chosen.length} 篇 · 截止日之后 {laterCount} 篇{laterCount === 0 ? "，将只梳理一期" : ""}
            </p>
            <label>
              模型{" "}
              <select
                disabled={!generators.length}
                value={model}
                onChange={(e) => {
                  setModel(e.target.value)
                  setConfirmed(false)
                }}
              >
                {generators.map((g) => (
                  <option key={g}>{g}</option>
                ))}
              </select>{" "}
              <button
                type="button"
                onClick={() => {
                  setDialog(false)
                  openModels()
                }}
              >
                模型设置 ↗
              </button>
            </label>
            <p>
              {!generators.length
                ? "尚无可用模型，请先前往模型设置。"
                : `${cloud ? `将发送至 ${cloud}` : "将发送至所选本机模型"}：所选资料的标题、日期、原文选段，以及冻结的模型判断和对应引文；单次最多两次模型请求，不发送手动判断。`}
              分析结果自动保存在本机，不会改动人工关联或个人判断。
            </p>
            {!!cloud && (
              <label>
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />{" "}
                我确认发送所选资料至 {cloud}
              </label>
            )}
            {error && <p role="alert">{error}</p>}
            <Button
              disabled={
                busy ||
                !chosen.length ||
                !cutoff ||
                !model ||
                !generators.includes(model) ||
                (!!cloud && !confirmed) ||
                !chosen.some((n) => n.published.slice(0, 10) <= cutoff)
              }
              onClick={run}
            >
              {busy ? "正在梳理…" : "开始梳理"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
      {!dialog && error && (
        <p className="trace-notice" role="alert">
          自动梳理：{error}
        </p>
      )}
      {analysis && (
        <section className="trace-inference-results">
          <details className="trace-inference-overview">
            <summary>
              模型梳理 · {analysis.baseline.edges.length + (analysis.later?.edges.length || 0)} 条模型关系 ·{" "}
              {claims.length} 条基线判断 ·{" "}
              {changes.filter((u) => u.impact === "limit" || u.impact === "refute").length} 条建议修订
              {discarded > 0 ? ` · ${discarded} 条已丢弃` : ""}
            </summary>
            <div>
              <h2>模型梳理</h2>
              <p>
                机器分析 · {analysis.generator} · 基线截止 {analysis.cutoff} ·
                自动保存在本机，未改动人工关联或个人判断
              </p>
            </div>
            {discarded > 0 && <p>有 {discarded} 条模型结果未通过校验，已丢弃。</p>}
            {changes.length > 0 ? (
              <>
                {change(changes[0], 0)}
                {changes.length > 1 && (
                  <details>
                    <summary>展开其余 {changes.length - 1} 条复核结果</summary>
                    {changes.slice(1).map((u, i) => change(u, i + 1))}
                  </details>
                )}
              </>
            ) : (
              <p>{analysis.later ? "暂无建议更新。" : "仅有基线期，尚无后期对照。"}</p>
            )}
            {insufficient.length > 0 && (
              <details>
                <summary>证据不足（{insufficient.length}，不计为变化）</summary>
                {insufficient.map(change)}
              </details>
            )}
            <details>
              <summary>基线判断（{claims.length}）</summary>
              {!claims.length && <p>未形成可用的基线判断。</p>}
              {claims.map((c) => (
                <article className="trace-inference-change" key={c.id}>
                  <strong>{c.statement}</strong>
                  {sources(c.evidence)}
                  {c.test && <p>待验证：{c.test}</p>}
                  {c.evidence.length > 0 && (
                    <details>
                      <summary>查看引用原文（{c.evidence.length}）</summary>
                      {evidence(c.evidence)}
                    </details>
                  )}
                </article>
              ))}
            </details>
          </details>
        </section>
      )}
    </>
  )
}
function useRefValue<T>(value: T) {
  const ref = useRef(value)
  ref.current = value
  return ref
}
