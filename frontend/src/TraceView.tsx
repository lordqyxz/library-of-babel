import { useEffect, useMemo, useRef, useState } from "react"
import { ArrowLeft, ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react"
import { Button } from "@/components/ui/button"
import { streamGroups, streamNodes, type TraceProps, type StreamNode } from "./stream"
import { TraceInference, type TraceAnalysis, type TraceEdge } from "./TraceInference"
import "./trace-view.css"

const PAGE_SIZE = 4
const safeUrl = (value: string) => {
  try {
    const url = new URL(value)
    return (url.protocol === "http:" || url.protocol === "https:") && !url.username && !url.password
      ? url.href
      : undefined
  } catch {
    return undefined
  }
}
const dateLabel = (date: string) => (date ? date.slice(0, 10) : "日期未知")
const kindLabel = (node: StreamNode) =>
  node.kind === "candidate"
    ? "未收录"
    : node.item?.kind === "file"
      ? "文件"
      : node.item?.kind === "note"
        ? "笔记"
        : "新闻"
const dateOrder = (date: string) => {
  const value = Date.parse(date)
  return Number.isFinite(value) ? value : Infinity
}
const edgeLabels: Record<string, string> = {
  reports: "报道",
  supports: "支持",
  limits: "限制",
  contradicts: "反驳",
  extends: "延伸",
  related: "关联",
}
const impacts: Record<string, string> = {
  initial: "初始判断",
  support: "支持",
  limit: "限制",
  refute: "推翻",
  insufficient: "依据不足",
}

type Link = { node: StreamNode; labels: string[]; priority: number }

export function TraceView({
  data,
  focus,
  center,
  open,
  research,
  back,
  ask,
  generators,
  generator,
  openModels,
}: TraceProps) {
  const [savedAnalysis, setSavedAnalysis] = useState<{ focus: string; value: TraceAnalysis } | null>(null)
  const analysis = savedAnalysis?.focus === focus ? savedAnalysis.value : null
  const setAnalysis = (value: TraceAnalysis | null) => setSavedAnalysis(value ? { focus, value } : null)
  const [modelDetail, setModelDetail] = useState<TraceEdge | null>(null)
  const nodes = useMemo(() => streamNodes(data, focus), [data, focus])
  const groups = useMemo(() => streamGroups(data, focus), [data, focus])
  const judgments = useMemo(
    () =>
      data.views
        .filter((v) => !focus || v.topic.id === focus)
        .flatMap((v) =>
          v.memories.flatMap((m) =>
            m.history.map((h, index) => ({
              historical: index > 0,
              topic: v.topic.name,
              memory: m.id,
              ...h,
              key: `${v.topic.id}:${m.id}:${h.revision}`,
            })),
          ),
        ),
    [data.views, focus],
  )
  const index = useMemo(() => {
    const groupsByKey = new Map<string, typeof groups>()
    const neighbors = new Map<string, Set<string>>()
    const tags = new Map<string, Set<string>>()
    const judgmentsByItem = new Map<string, typeof judgments>()
    for (const group of groups) {
      for (const member of group.members) {
        const list = groupsByKey.get(member.key) || []
        list.push(group)
        groupsByKey.set(member.key, list)
      }
    }
    for (const [a, b] of data.catalog.edges) {
      const left = "item:" + a,
        right = "item:" + b
      if (left === right || !nodes.has(left) || !nodes.has(right)) continue
      for (const [key, other] of [
        [left, right],
        [right, left],
      ]) {
        const set = neighbors.get(key) || new Set<string>()
        set.add(other)
        neighbors.set(key, set)
      }
    }
    for (const node of nodes.values()) {
      for (const tag of new Set(node.item?.tags.map((t) => t.toLowerCase()) || [])) {
        const set = tags.get(tag) || new Set<string>()
        set.add(node.key)
        tags.set(tag, set)
      }
    }
    for (const judgment of judgments) {
      for (const id of new Set(judgment.evidence.map((e) => e.id))) {
        const list = judgmentsByItem.get(id) || []
        list.push(judgment)
        judgmentsByItem.set(id, list)
      }
    }
    return { groupsByKey, neighbors, tags, judgmentsByItem }
  }, [groups, nodes, data.catalog.edges, judgments])
  const validAnalysis =
    analysis && analysis.items.every((item) => nodes.get("item:" + item.id)?.item?.revision === item.revision)
      ? analysis
      : null
  const modelEdges = useMemo(
    () => (validAnalysis ? [...validAnalysis.baseline.edges, ...(validAnalysis.later?.edges || [])] : []),
    [validAnalysis],
  )
  // Choose by evidence first. Group sizes and tag frequencies avoid expanding all pairs.
  const defaultKey = useMemo(() => {
    let best: StreamNode | undefined
    let bestRank: number[] = []
    for (const node of nodes.values()) {
      const rank = [
        node.item ? index.judgmentsByItem.get(node.id)?.length || 0 : 0,
        index.judgmentsByItem.size
          ? 0
          : modelEdges.filter((edge) => edge.from === node.id || edge.to === node.id).length,
        index.neighbors.get(node.key)?.size || 0,
        (index.groupsByKey.get(node.key) || []).reduce((n, g) => n + Math.max(0, g.members.length - 1), 0),
        [...new Set(node.item?.tags.map((t) => t.toLowerCase()) || [])].reduce(
          (n, tag) => n + Math.max(0, (index.tags.get(tag)?.size || 0) - 1),
          0,
        ),
      ]
      const difference = rank.findIndex((value, i) => value !== bestRank[i])
      const nodeDate = dateOrder(node.published)
      const bestDate = best ? dateOrder(best.published) : Infinity
      const newer = nodeDate !== Infinity && (bestDate === Infinity || nodeDate > bestDate)
      if (
        !best ||
        (difference >= 0 && rank[difference] > bestRank[difference]) ||
        (difference < 0 &&
          (newer || (nodeDate === bestDate && node.title.localeCompare(best.title, "zh-CN") < 0)))
      ) {
        best = node
        bestRank = rank
      }
    }
    return best?.key || ""
  }, [nodes, index, modelEdges])
  const [current, setCurrent] = useState(() => window.history.state?.traceSelection || center)
  const [history, setHistory] = useState<string[]>([])
  const [page, setPage] = useState(0)
  const [expanded, setExpanded] = useState<string | null>(null)
  const modelRef = useRef<HTMLElement>(null)
  useEffect(() => {
    if (modelDetail) modelRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" })
  }, [modelDetail])
  const detailRef = useRef<HTMLElement>(null)
  useEffect(() => {
    if (expanded) detailRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" })
  }, [expanded])
  useEffect(() => {
    setCurrent(window.history.state?.traceSelection || center)
    setHistory([])
    setPage(0)
    setExpanded(null)
    setModelDetail(null)
  }, [center, focus])
  // An explicitly supplied but invalid center remains visible as an error.
  const selected = nodes.get(current || defaultKey)
  const selectedKey = selected?.key || ""
  const researchId = focus || (selected?.follows.length === 1 ? selected.follows[0].id : "")
  const links = useMemo(() => {
    if (!selected) return []
    const linked = new Map<string, Link>()
    const add = (node: StreamNode, label: string, priority: number) => {
      if (node.key === selected.key) return
      const old = linked.get(node.key)
      if (old) {
        if (!old.labels.includes(label)) old.labels.push(label)
        old.priority = Math.max(old.priority, priority)
      } else linked.set(node.key, { node, labels: [label], priority })
    }
    for (const group of index.groupsByKey.get(selected.key) || []) {
      for (const node of group.members) {
        add(node, "同源线索" + (group.reasons.length ? "：" + group.reasons.join("、") : ""), 2)
      }
    }
    for (const key of index.neighbors.get(selected.key) || []) {
      const node = nodes.get(key)
      if (node) add(node, "手动关联", 3)
    }
    for (const edge of modelEdges) {
      const other = edge.from === selected.id ? edge.to : edge.to === selected.id ? edge.from : ""
      const node = nodes.get("item:" + other)
      if (other && node)
        add(
          node,
          edge.from === selected.id
            ? `模型：${edgeLabels[edge.kind] || edge.kind} →`
            : `模型：← ${edgeLabels[edge.kind] || edge.kind}`,
          2,
        )
    }
    const tagMatches = new Set<string>()
    const selectedTags = new Set(selected.item?.tags.map((tag) => tag.toLowerCase()) || [])
    for (const tag of selectedTags) {
      for (const key of index.tags.get(tag) || []) tagMatches.add(key)
    }
    for (const key of tagMatches) {
      const node = nodes.get(key)
      if (!node?.item || key === selected.key) continue
      const common = node.item.tags.filter((tag) => selectedTags.has(tag.toLowerCase()))
      if (common.length) add(node, "共同标签：" + common.join("、"), 1)
    }
    return [...linked.values()].sort(
      (a, b) =>
        b.priority - a.priority ||
        dateOrder(a.node.published) - dateOrder(b.node.published) ||
        a.node.title.localeCompare(b.node.title, "zh-CN"),
    )
  }, [selected, index, nodes, modelEdges])
  const directJudgments = selected?.item ? index.judgmentsByItem.get(selected.id) || [] : []
  const rows = [
    ...directJudgments.map((judgment) => ({ judgment, link: undefined as Link | undefined, direct: true })),
    ...links.map((link) => ({
      link,
      judgment: link.node.item ? index.judgmentsByItem.get(link.node.id)?.[0] : undefined,
      direct: false,
    })),
  ]
  const maxPage = Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1)
  const activePage = Math.min(page, maxPage)
  const visible = rows.slice(activePage * PAGE_SIZE, (activePage + 1) * PAGE_SIZE)
  const height = Math.max(180, visible.length * 132 + 24)
  const twoColumns = !visible.some((row) => row.link && row.judgment)
  function choose(key: string) {
    if (key === selectedKey || !nodes.has(key)) return
    setHistory((h) => [...h.slice(-19), selectedKey].filter(Boolean))
    window.history.replaceState({ ...window.history.state, traceSelection: key }, "")
    setCurrent(key)
    setModelDetail(null)
    setPage(0)
    setExpanded(null)
  }
  function previous() {
    const valid = history.filter((key) => nodes.has(key))
    if (!valid.length) return
    window.history.replaceState({ ...window.history.state, traceSelection: valid.at(-1) }, "")
    setModelDetail(null)
    setCurrent(valid[valid.length - 1])
    setHistory(valid.slice(0, -1))
    setPage(0)
    setExpanded(null)
  }
  function showJudgment(key: string) {
    if (expanded === key) detailRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" })
    else setExpanded(key)
  }
  function openNode(node: StreamNode) {
    if (node.kind === "item") open(node.id)
    else {
      const url = safeUrl(node.url)
      if (url) window.open(url, "_blank", "noopener,noreferrer")
    }
  }
  const displayedJudgment = judgments.find((j) => j.key === expanded)
  return (
    <div className="trace-view">
      <button className="trace-back" onClick={back}>
        <ArrowLeft size={16} /> 返回
      </button>
      <div className="trace-heading">
        <div>
          <h1>研究脉络</h1>
        </div>
        <span className="trace-scope" aria-label="关注范围">
          {focus
            ? `当前关注：${data.views.find((v) => v.topic.id === focus)?.topic.name || "未加载"}`
            : "全部关注"}
        </span>
      </div>
      <TraceInference
        focus={focus}
        scope={focus ? data.views.find((v) => v.topic.id === focus)?.topic.name || "未加载" : "全库"}
        nodes={nodes}
        generators={generators}
        generator={generator}
        openModels={openModels}
        analysis={validAnalysis}
        onAnalysis={setAnalysis}
        open={open}
        selectNode={(id) => choose("item:" + id)}
      />
      {analysis && !validAnalysis && (
        <p className="trace-notice">上次模型梳理所用资料的版本或范围已变化，请重新梳理。</p>
      )}
      {!!data.failed.length && (
        <p className="trace-notice">
          部分关注加载失败：{data.failed.map((f) => f.name).join("、")}。图中仅包含已加载的资料。
        </p>
      )}
      {!selected ? (
        <div className="trace-empty">
          <h2>{current ? "中心材料不在当前范围内" : "还没有可展示的材料"}</h2>
          <p>
            {current
              ? "它可能已失效、归档或不属于所选关注。请选择其他材料。"
              : "添加材料后，可以从这里查看它的联系。"}
          </p>
          {nodes.size > 0 && (
            <label>
              选择中心{" "}
              <select value="" onChange={(e) => choose(e.target.value)}>
                <option value="" disabled>
                  选择材料
                </option>
                {[...nodes.values()].map((n) => (
                  <option key={n.key} value={n.key}>
                    {kindLabel(n)} · {n.title}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      ) : (
        <>
          <div className="trace-toolbar">
            <div className="trace-select">
              <Button
                variant="outline"
                size="sm"
                disabled={!history.some((k) => nodes.has(k))}
                onClick={previous}
              >
                <ArrowLeft /> 上一个中心
              </Button>
              <label>
                中心材料{" "}
                <select value={selected.key} onChange={(e) => choose(e.target.value)}>
                  {[...nodes.values()].map((n) => (
                    <option key={n.key} value={n.key}>
                      {kindLabel(n)} · {n.title}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <span>
              {links.length} 项相关材料 · {directJudgments.length} 条直接引用的判断
            </span>
          </div>
          <div className="trace-map">
            <div className="trace-legend">
              <span>
                <i />
                手动关联 / 判断引用
              </span>
              <span>
                <i className="clue" />
                同源 / 共同标签 / 模型线索
              </span>
              <span>虚线只提示联系，点选节点查看依据</span>
            </div>
            <div
              className={"trace-network" + (!visible.length ? " single" : twoColumns ? " two-columns" : "")}
              style={{ height }}
            >
              <svg aria-hidden="true" viewBox={`0 0 1000 ${height}`} preserveAspectRatio="none">
                {visible.map((row, i) => {
                  const y = 78 + i * 132
                  const start = twoColumns ? 400 : 280,
                    end = twoColumns ? 570 : 365
                  const path = `M ${start} ${height / 2} C ${start + 45} ${height / 2}, ${end - 45} ${y}, ${end} ${y}`
                  return (
                    <g key={i}>
                      <path d={path} className={row.link && row.link.priority < 3 ? "clue" : ""} />
                      {row.link && row.judgment && <path d={`M 635 ${y} L 715 ${y}`} />}
                    </g>
                  )
                })}
              </svg>
              <div className="trace-center" style={{ top: height / 2 }}>
                <span>当前中心 · {kindLabel(selected)}</span>
                <strong title={selected.title}>{selected.title}</strong>
                <small>
                  {dateLabel(selected.published)} · {selected.source || "来源未填写"}
                </small>
                {(selected.kind === "item" || safeUrl(selected.url)) && (
                  <button onClick={() => openNode(selected)}>
                    查看原材料 <ArrowUpRight size={13} />
                  </button>
                )}
              </div>
              {visible.map((row, i) => {
                const top = 78 + i * 132
                return (
                  <div key={(row.link?.node.key || row.judgment?.key) + ":" + i}>
                    {row.link && (
                      <button
                        className="trace-node trace-related"
                        style={{ top }}
                        onClick={() => choose(row.link!.node.key)}
                        title={row.link.node.title}
                      >
                        <span>{row.link.labels.join(" · ")}</span>
                        <strong>{row.link.node.title}</strong>
                        <small>
                          {kindLabel(row.link.node)} · {dateLabel(row.link.node.published)} ·{" "}
                          {row.link.node.source || "来源未填写"}
                        </small>
                      </button>
                    )}
                    {row.judgment && (
                      <button
                        className={"trace-node trace-judgment" + (row.direct ? " trace-direct" : "")}
                        style={{ top }}
                        title={row.judgment.statement}
                        onClick={() => showJudgment(row.judgment!.key)}
                      >
                        <span>
                          {row.judgment.historical ? "历史判断" : row.direct ? "引用中心材料" : "引用左侧材料"}{" "}
                          · {impacts[row.judgment.impact] || row.judgment.impact}
                        </span>
                        <strong>{row.judgment.statement}</strong>
                        <small>
                          {row.judgment.topic} · {dateLabel(row.judgment.created)}
                        </small>
                      </button>
                    )}
                  </div>
                )
              })}
            </div>
            {!visible.length && <p className="trace-no-links">当前范围内尚无关联或引用该材料的判断。</p>}
            <div className="trace-pagination">
              <span>同类材料按时间先后排列。</span>
              {maxPage > 0 && (
                <div>
                  <button disabled={!activePage} onClick={() => setPage(activePage - 1)} aria-label="上一组">
                    <ChevronLeft size={16} />
                  </button>
                  {activePage + 1} / {maxPage + 1}
                  <button
                    disabled={activePage === maxPage}
                    onClick={() => setPage(activePage + 1)}
                    aria-label="下一组"
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              )}
            </div>
          </div>
          {modelEdges.filter((e) => e.from === selected.id || e.to === selected.id).length > 0 && (
            <div className="trace-model-links">
              {modelEdges
                .filter((e) => e.from === selected.id || e.to === selected.id)
                .map((edge, i) => (
                  <button
                    key={i}
                    title={edge.reason}
                    aria-pressed={modelDetail === edge}
                    onClick={() => setModelDetail(edge === modelDetail ? null : edge)}
                  >
                    {edgeLabels[edge.kind] || edge.kind} · {edge.from === selected.id ? "→ " : "← "}
                    {nodes.get("item:" + (edge.from === selected.id ? edge.to : edge.from))?.title}
                  </button>
                ))}
            </div>
          )}
          {modelDetail && modelEdges.includes(modelDetail) && (
            <section className="trace-model-detail" ref={modelRef} aria-live="polite">
              <button className="float-right ml-4" onClick={() => setModelDetail(null)}>
                收起
              </button>
              <h2>
                模型线索：{nodes.get("item:" + modelDetail.from)?.title}{" "}
                {edgeLabels[modelDetail.kind] || modelDetail.kind} →{" "}
                {nodes.get("item:" + modelDetail.to)?.title}
              </h2>
              <p>{modelDetail.reason}</p>
              <div className="trace-pair">
                {[modelDetail.from, modelDetail.to].map((id) => (
                  <div key={id}>
                    <button onClick={() => open(id)}>{nodes.get("item:" + id)?.title} ↗</button>
                    {modelDetail.evidence
                      .filter((e) => e.id === id)
                      .map((e, i) => (
                        <blockquote key={i}>
                          <small>
                            版本 {e.revision} · 第 {e.page} 页
                          </small>
                          {e.excerpt}
                        </blockquote>
                      ))}
                  </div>
                ))}
              </div>
            </section>
          )}
          {displayedJudgment && (
            <section ref={detailRef} className="trace-detail" aria-live="polite">
              <div className="trace-detail-head">
                <h2>判断与引用</h2>
                <button onClick={() => setExpanded(null)}>收起</button>
              </div>
              <div className="trace-memory-meta">
                {displayedJudgment.topic} · {impacts[displayedJudgment.impact] || displayedJudgment.impact} ·{" "}
                {displayedJudgment.historical ? "历史版本" : "判断版本"} {displayedJudgment.revision} ·{" "}
                {dateLabel(displayedJudgment.created)}
              </div>
              <h3>{displayedJudgment.statement}</h3>
              {displayedJudgment.reason && <p>{displayedJudgment.reason}</p>}
              {displayedJudgment.evidence.map((e, i) => (
                <div className="trace-evidence" key={e.id + ":" + i}>
                  <span>
                    引用：{e.title} · 版本 {e.revision}
                    {e.page ? ` · 第 ${e.page} 页` : ""}
                    {e.stale ? " · 版本已变化" : ""}
                    {e.archived ? " · 已归档" : ""}
                  </span>
                  {e.excerpt && <blockquote>“{e.excerpt}”</blockquote>}
                  {nodes.has("item:" + e.id) && (
                    <button onClick={() => open(e.id)}>
                      查看材料 <ArrowUpRight size={13} />
                    </button>
                  )}
                </div>
              ))}
            </section>
          )}
          <details className="trace-more">
            <summary>展开当前范围内的联系与判断</summary>
            {links.map((link) => (
              <div className="trace-more-row" key={link.node.key}>
                <button onClick={() => choose(link.node.key)} title={link.node.title}>
                  {link.node.title}
                </button>
                <span>
                  {link.labels.join(" · ")} · {dateLabel(link.node.published)}
                </span>
                {(link.node.kind === "item" || safeUrl(link.node.url)) && (
                  <button onClick={() => openNode(link.node)}>
                    查看原材料 <ArrowUpRight size={13} />
                  </button>
                )}
                {link.node.item &&
                  (index.judgmentsByItem.get(link.node.id) || []).map((j) => (
                    <button key={j.key} onClick={() => showJudgment(j.key)}>
                      查看引用此材料的判断：{j.statement}
                    </button>
                  ))}
              </div>
            ))}
            {!links.length && !directJudgments.length && <p>暂无联系。</p>}
            {directJudgments.map((j) => (
              <div className="trace-more-row" key={j.key}>
                <button onClick={() => showJudgment(j.key)}>引用中心材料的判断：{j.statement}</button>
              </div>
            ))}
          </details>
          {selected.kind === "item" && (
            <div className="trace-footer">
              <Button
                variant="outline"
                onClick={() =>
                  ask([
                    selected.id,
                    ...visible.flatMap((row) => (row.link?.node.kind === "item" ? [row.link.node.id] : [])),
                  ])
                }
              >
                基于当前材料提问
              </Button>
              {researchId && (
                <button onClick={() => research(researchId)}>
                  进入研究 <ArrowUpRight size={13} />
                </button>
              )}
              <span>提问范围包含中心与本组已入库材料。</span>
            </div>
          )}
        </>
      )}
    </div>
  )
}
