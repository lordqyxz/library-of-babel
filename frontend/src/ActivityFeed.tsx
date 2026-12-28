import { useMemo, useState, useLayoutEffect } from "react"
import { Button } from "@/components/ui/button"
import { streamGroups, type ActivityProps, type StreamNode, type Follow } from "./stream"
import "./activity-feed.css"

type Filter = "all" | "unsaved" | "saved" | "dismissed"
const filters: [Filter, string][] = [
  ["all", "全部"],
  ["unsaved", "未收录"],
  ["saved", "已入库"],
  ["dismissed", "已跳过"],
]
const safeUrl = (value: string) => {
  try {
    const url = new URL(value)
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : ""
  } catch {
    return ""
  }
}
const date = (value: string) => (value ? value.slice(0, 10) : "日期待补充")

export function ActivityFeed({
  data,
  focus,
  open,
  research,
  selectFocus,
  trace,
  action,
  pending,
  update,
  updateAll,
  manage,
  startStudy,
}: ActivityProps) {
  const [filter, setFilter] = useState<Filter>(() => history.state?.feed?.filter ?? "all")
  const [limit, setLimit] = useState(() => Number(history.state?.feed?.limit) || 30)
  const [expanded, setExpanded] = useState<string[]>(() => history.state?.feed?.expanded ?? [])
  useLayoutEffect(() => {
    history.replaceState({ ...history.state, feed: { filter, limit, expanded } }, "")
  }, [filter, limit, expanded])
  const [message, setMessage] = useState("")
  const [choosing, setChoosing] = useState<{ key: string; op: "save" | "dismiss" | "restore" } | null>(null)
  const selected = data.views.find((v) => v.topic.id === focus)
  const groups = useMemo(() => streamGroups(data, focus), [data, focus])
  const dismissed = useMemo(() => {
    const rows = new Map<string, StreamNode>()
    for (const view of data.views) {
      if (focus && focus !== view.topic.id) continue
      for (const candidate of view.dismissed) {
        const key = "candidate:" + candidate.id
        const existing = rows.get(key)
        if (existing) existing.follows.push(view.topic)
        else rows.set(key, { ...candidate, candidate, key, kind: "candidate", follows: [view.topic] })
      }
    }
    return [...rows.values()]
      .sort((a, b) => b.published.localeCompare(a.published))
      .map((node) => ({ id: "dismissed:" + node.id, members: [node], reasons: [] as string[] }))
  }, [data, focus])
  const shown =
    filter === "dismissed"
      ? dismissed
      : groups.flatMap((group) => {
          if (filter === "all") return [group]
          const target = filter === "saved" ? "item" : "candidate"
          const matching = group.members.filter((node) => node.kind === target)
          if (!matching.length) return []
          return [{ ...group, members: [...matching, ...group.members.filter((node) => node.kind !== target)] }]
        })
  const merged = shown.reduce((count, group) => count + Math.max(0, group.members.length - 1), 0)
  const run = async (task: () => Promise<void>) => {
    setMessage("")
    try {
      await task()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "操作失败，请重试。")
    }
  }
  const doAction = (node: StreamNode, op: "save" | "dismiss" | "restore", scope?: Follow) => {
    const topic = scope ?? (node.follows.length === 1 ? node.follows[0] : undefined)
    if (!topic) {
      setChoosing({ key: node.key, op })
      return
    }
    setChoosing(null)
    void run(() => action(topic, node.id, op))
  }
  const actions = (node: StreamNode, isDismissed = false, relatedFile = false, showOriginal = true) => (
    <div className="feed-actions">
      {node.kind === "item" ? (
        <Button variant="ghost" size="sm" onClick={() => open(node.id)}>
          查看资料
        </Button>
      ) : (
        <>
          {!isDismissed && (
            <Button variant="ghost" size="sm" disabled={!!pending} onClick={() => doAction(node, "save")}>
              {relatedFile ? "收录此来源" : "收录"}
            </Button>
          )}
          <Button
            variant="ghost"
            size="sm"
            disabled={!!pending}
            onClick={() => doAction(node, isDismissed ? "restore" : "dismiss")}
          >
            {isDismissed ? "恢复" : "跳过"}
          </Button>
          {choosing?.key === node.key && (
            <div className="feed-scope" role="group" aria-label="选择关注">
              {choosing.op === "save" ? "收录并关联" : choosing.op === "dismiss" ? "仅在此关注跳过" : "恢复到"}
              {node.follows.map((topic) => (
                <Button
                  key={topic.id}
                  title={topic.name}
                  variant="outline"
                  size="xs"
                  disabled={!!pending}
                  onClick={() => doAction(node, choosing.op, topic)}
                >
                  <span className="max-w-48 truncate">{topic.name}</span>
                </Button>
              ))}
              <Button variant="ghost" size="xs" onClick={() => setChoosing(null)}>
                取消
              </Button>
            </div>
          )}
        </>
      )}
      {!isDismissed && (
        <Button variant="ghost" size="sm" onClick={() => trace(node.key)}>
          查看脉络
        </Button>
      )}
      {showOriginal && safeUrl(node.url) && (
        <a href={safeUrl(node.url)} target="_blank" rel="noreferrer">
          原文 ↗
        </a>
      )}
    </div>
  )
  return (
    <section className="activity-feed">
      <header className="feed-header">
        <h1>动态</h1>
        <div className="feed-header-actions">
          {selected && (
            <span className="feed-current">
              {selected.topic.name} <button onClick={() => selectFocus("")}>清除 ×</button>
            </span>
          )}
          <Button
            variant="outline"
            size="sm"
            disabled={!!pending}
            onClick={() => void run(() => (selected ? update(selected.topic) : updateAll()))}
          >
            {pending ? "更新中…" : "更新"}
          </Button>
          <Button variant="outline" size="sm" onClick={() => trace("")}>
            研究脉络
          </Button>
          {selected && (
            <>
              <Button variant="ghost" size="sm" onClick={() => research(selected.topic.id)}>
                研究判断
              </Button>
              <Button variant="ghost" size="sm" onClick={() => manage(selected.topic.id)}>
                关注设置
              </Button>
            </>
          )}
        </div>
      </header>
      {data.failed.length > 0 && (
        <div className="feed-notice" role="status">
          部分关注未能加载：{data.failed.map((t) => t.name).join("、")}。请刷新页面重试。
        </div>
      )}
      {message && (
        <div className="feed-notice" role="alert">
          {message}
        </div>
      )}
      <div className="feed-toolbar">
        <div className="feed-filters" role="group" aria-label="筛选动态">
          {filters.map(([key, label]) => (
            <button
              type="button"
              key={key}
              className={filter === key ? "active" : ""}
              aria-pressed={filter === key}
              onClick={() => {
                setFilter(key)
                setLimit(30)
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <span>
          {shown.length} 条{merged > 0 && ` · 另有 ${merged} 份相关来源`}
        </span>
      </div>
      {shown.length === 0 ? (
        <div className="feed-empty">
          {filter === "dismissed"
            ? "当前关注范围没有跳过的报道。"
            : filter === "saved"
              ? "当前关注范围还没有入库资料。"
              : filter === "unsaved"
                ? "当前关注范围没有待收录的报道。"
                : (
                  <>
                    <p>这里还没有动态。可以更新关注，也可以先问一个你关心的问题。</p>
                    <Button className="mt-4" onClick={startStudy}>从问题开始</Button>
                  </>
                )}
        </div>
      ) : (
        <div className="feed-list">
          {shown.slice(0, limit).map((group) => {
            const primary = group.members[0]
            const isOpen = expanded.includes(group.id)
            const relatedFile =
              primary.kind === "candidate"
                ? group.members.find((node) => node.item?.kind === "file")
                : undefined
            const itemIds = new Set(group.members.filter((n) => n.kind === "item").map((n) => n.id))
            const memories = data.views.filter((v) => !focus || v.topic.id === focus).flatMap((v) => v.memories)
            const judgment = memories.find((m) => m.history[0]?.evidence.some((e) => itemIds.has(e.id)))
            const evidence = judgment?.history[0]?.evidence.find((e) => itemIds.has(e.id))
            const previous =
              !judgment &&
              memories.some((m) => m.history.slice(1).some((h) => h.evidence.some((e) => itemIds.has(e.id))))
            return (
              <article className="feed-row" key={group.id}>
                <div className="feed-row-main">
                  <div className="feed-meta">
                    {primary.source || (primary.item?.kind === "file" ? "本地文件" : "来源待补充")}{" "}
                    <span>·</span>{" "}
                    {primary.published
                      ? date(primary.published)
                      : primary.item?.updated
                        ? `入库更新 ${date(primary.item.updated)}`
                        : "日期待补充"}{" "}
                    <span>·</span>{" "}
                    {primary.kind === "candidate"
                      ? "此来源待收录"
                      : primary.item?.kind === "file"
                        ? `文件 v${primary.item.revision} · ${primary.item.pageCount} 页`
                        : "已入库"}
                    {relatedFile?.item && (
                      <>
                        <span>·</span>
                        <span className="feed-file-status">
                          相关文件已入库 · {relatedFile.item.pageCount} 页
                        </span>
                      </>
                    )}
                  </div>
                  <h2>
                    {primary.kind === "item" ? (
                      <button onClick={() => open(primary.id)}>{primary.title}</button>
                    ) : (
                      primary.title
                    )}
                  </h2>
                  {primary.summary && primary.item?.kind !== "file" && (
                    <p className="feed-summary">{primary.summary}</p>
                  )}
                  {primary.follows.length > 0 && (
                    <div className="feed-follow-names">{primary.follows.map((f) => f.name).join(" · ")}</div>
                  )}
                  {judgment?.history[0] && (
                    <p className="feed-judgment">
                      {evidence?.stale || evidence?.archived ? "判断依据已过期" : "已有判断"}：
                      {judgment.history[0].statement}
                    </p>
                  )}
                  {previous && <p className="feed-judgment">历史判断曾引用此资料</p>}
                  <div className="feed-row-bottom">
                    {actions(primary, filter === "dismissed", !!relatedFile, group.members.length === 1)}
                    {relatedFile && (
                      <Button variant="ghost" size="sm" onClick={() => open(relatedFile.id)}>
                        查看相关文件
                      </Button>
                    )}
                    {group.members.length > 1 && (
                      <button
                        className="feed-expand"
                        aria-expanded={isOpen}
                        onClick={() =>
                          setExpanded(
                            isOpen ? expanded.filter((id) => id !== group.id) : [...expanded, group.id],
                          )
                        }
                      >
                        {isOpen ? "收起来源" : `查看 ${group.members.length} 份相关来源`}
                      </button>
                    )}
                  </div>
                  {isOpen && (
                    <div className="feed-related">
                      <p>{group.reasons.join("；")}。相关来源可能引用同一成果，请核对原文。</p>
                      {group.members.map((node) => (
                        <div className="feed-related-row" key={node.key}>
                          <div>
                            <strong>{node.title}</strong>
                            <small>
                              {node.source || "本地文件"} · {date(node.published)}
                            </small>
                          </div>
                          {actions(node)}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </article>
            )
          })}
        </div>
      )}
      {shown.length > limit && (
        <div className="feed-more">
          <Button variant="outline" size="sm" onClick={() => setLimit(limit + 30)}>
            加载更多
          </Button>
        </div>
      )}
    </section>
  )
}
