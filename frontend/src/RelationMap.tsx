import { useEffect, useId, useMemo, useRef, useState } from "react"
import {
  ArrowLeft, ArrowUpRight, ChevronLeft, ChevronRight, Crosshair, FileText, Hash,
  Link2, MessageCircle, Network, Newspaper, NotebookPen, Search,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { kinds, related, type Catalog, type KnowledgeItem } from "./knowledge"

type MapProps = {
  catalog: Catalog
  initialId?: string
  open: (id: string) => void
  ask: (ids: string[]) => void
}
type Neighbor = ReturnType<typeof related>[number]
const icons = { note: NotebookPen, file: FileText, news: Newspaper }
const PAGE_SIZE = 6

function explanation({ manual, common }: Neighbor) {
  const tags = common.length ? "共享标签 " + common.join("、") : ""
  return [manual && "手动关联", tags].filter(Boolean).join(" · ")
}

function TitleSearch({ items, choose }: { items: KnowledgeItem[]; choose: (id: string) => void }) {
  const id = useId()
  const [query, setQuery] = useState("")
  const [expanded, setExpanded] = useState(false)
  const [index, setIndex] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const term = query.trim().toLowerCase()
  const matches = items.filter((item) => item.title.toLowerCase().includes(term))
  const cursor = Math.max(0, Math.min(index, matches.length - 1))

  function pick(item: KnowledgeItem) {
    choose(item.id)
    setQuery("")
    input.current?.blur()
  }

  return (
    <div className="relative min-w-[min(185px,100%)] flex-1 sm:max-w-sm">
      <Search className="pointer-events-none absolute top-3 left-3.5 size-4 text-muted-foreground" />
      <Input
        ref={input}
        role="combobox"
        aria-label="按标题搜索中心材料"
        aria-expanded={expanded}
        aria-controls={id}
        aria-autocomplete="list"
        aria-activedescendant={expanded && matches.length ? id + cursor : undefined}
        autoComplete="off"
        placeholder="按标题查找材料"
        value={query}
        onFocus={() => { setExpanded(true); setIndex(0) }}
        onBlur={() => setExpanded(false)}
        onChange={(e) => { setQuery(e.target.value); setIndex(0); setExpanded(true) }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing || e.keyCode === 229) return
          if (e.key === "Escape") input.current?.blur()
          if (e.key === "Enter" && matches[cursor]) {
            e.preventDefault()
            pick(matches[cursor])
          }
          if (e.key === "ArrowUp" || e.key === "ArrowDown") {
            e.preventDefault()
            const next = Math.max(0, Math.min(matches.length - 1, cursor + (e.key === "ArrowDown" ? 1 : -1)))
            setIndex(next)
            document.getElementById(id + next)?.scrollIntoView({ block: "nearest" })
          }
        }}
        className="h-10 rounded-full bg-background pl-10 shadow-none"
      />
      {expanded && (
        <div id={id} role="listbox" aria-label="匹配的材料"
          className="absolute inset-x-0 top-12 z-20 max-h-[min(48dvh,320px)] overflow-y-auto rounded-2xl border bg-white p-1.5 shadow-[0_8px_30px_#2221]">
          {!matches.length && <p className="p-3 text-sm text-muted-foreground">没有匹配的标题。</p>}
          {matches.map((item, i) => (
            <div key={item.id} id={id + i} role="option" aria-selected={cursor === i}
              onMouseDown={(e) => e.preventDefault()} onClick={() => pick(item)}
              className="cursor-pointer rounded-xl px-3 py-2 text-sm hover:bg-muted aria-selected:bg-muted">
              <div className="line-clamp-2 [overflow-wrap:anywhere]">{item.title}</div>
              <div className="mt-1 truncate text-xs text-muted-foreground">{kinds[item.kind]} · {item.space}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// SVG 与按钮使用同一套坐标。窄屏把中心上移，连接线沿左右边缘绕开文字。
function layout(count: number, narrow: boolean) {
  const rows = Math.ceil(count / 2)
  const height = narrow ? 140 + rows * 108 : 82 + rows * 116
  const middle = {
    x: narrow ? 500 : count === 1 ? 280 : 500,
    y: narrow ? 62 : height / 2,
    width: narrow ? 790 : count === 1 ? 380 : 285,
  }
  const neighbors = Array.from({ length: count }, (_, index) => {
    const right = index % 2 === 1 || count === 1
    const row = Math.floor(index / 2)
    if (narrow) {
      const x = count === 1 ? 500 : right ? 735 : 265
      const y = 184 + row * 108
      const width = count === 1 ? 790 : 425
      const rail = right ? 973 + row * 7 : 27 - row * 7
      const path = count === 1 ? "M500 102 V145"
        : "M500 74 C500 144 " + rail + " 94 " + rail + " 148 V" + (y - 17)
          + " Q" + rail + " " + y + " " + x + " " + y
      return { x, y, width, path }
    }
    const columnSize = right ? Math.max(1, Math.floor(count / 2)) : rows
    const x = count === 1 ? 720 : right ? 830 : 170
    const width = count === 1 ? 380 : 265
    const y = height * (row + 1) / (columnSize + 1)
    const bend = count === 1 ? 500 : right ? 666 : 334
    const path = "M" + middle.x + " " + middle.y + " C" + bend + " " + middle.y
      + " " + bend + " " + y + " " + x + " " + y
    return { x, y, width, path }
  })
  return { height, middle, neighbors }
}

function Diagram({
  item, group, choose, open, highlight, setHighlight,
}: {
  item: KnowledgeItem
  group: Neighbor[]
  choose: (id: string) => void
  open: (id: string) => void
  highlight: string
  setHighlight: (id: string) => void
}) {
  const pattern = useId()
  const container = useRef<HTMLDivElement>(null)
  const [narrow, setNarrow] = useState(false)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setNarrow(entry.contentRect.width < 620))
    if (container.current) observer.observe(container.current)
    return () => observer.disconnect()
  }, [])
  const { middle, neighbors, height } = layout(group.length, narrow)
  const position = (point: typeof middle) => ({
    top: point.y, left: point.x / 10 + "%", width: point.width / 10 + "%",
  })
  const center = (
    <button type="button" onClick={() => open(item.id)} title={item.title}
      aria-label={"打开中心材料 " + item.title}
      className="flex h-[88px] w-full flex-col justify-center gap-1 rounded-2xl bg-[#2d352d] px-3.5 text-left text-white transition-colors hover:bg-[#414c40] sm:px-4">
      <span className="flex items-center gap-1.5 text-xs text-[#d9e4d2]">
        <Crosshair size={13} />中心 · {kinds[item.kind]}<ArrowUpRight className="ml-auto size-3.5" />
      </span>
      <span className="line-clamp-2 w-full text-sm leading-5 font-medium [overflow-wrap:anywhere]">{item.title}</span>
    </button>
  )
  return (
    <div ref={container} className="relative overflow-hidden rounded-2xl border border-[#e6e8e1] bg-[#f8f9f6]">
      <svg aria-hidden="true" className="pointer-events-none absolute inset-0 size-full">
        <defs>
          <pattern id={pattern} width="18" height="18" patternUnits="userSpaceOnUse">
            <circle cx="9" cy="9" r="0.85" fill="#daddd5" />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill={"url(#" + pattern + ")"} />
      </svg>
      {!group.length ? (
        <div className="relative flex flex-col items-center gap-5 px-6 py-12">
          <div className="w-full max-w-64">{center}</div>
          <p className="max-w-sm text-center text-sm leading-6 text-muted-foreground">
            这份材料还没有关联。打开材料后，可以手动添加关联，或为不同材料添加相同的标签。
          </p>
        </div>
      ) : (
        <div style={{ height }} className="relative">
          <svg aria-hidden="true" viewBox={"0 0 1000 " + height} preserveAspectRatio="none"
            className="pointer-events-none absolute inset-0 size-full">
            {neighbors.map(({ path }, i) => {
              const { item: neighbor, manual } = group[i]
              const focused = highlight === neighbor.id
              return (
                <path key={neighbor.id} fill="none" d={path} vectorEffect="non-scaling-stroke"
                  stroke={focused ? "#405d40" : manual ? "#71826b" : "#998974"}
                  strokeWidth={focused ? 2.5 : 1.5} strokeDasharray={manual ? undefined : "4 4"}
                  opacity={!highlight || focused ? 1 : 0.4} />
              )
            })}
          </svg>
          <div style={position(middle)} className="absolute -translate-1/2">{center}</div>
          {group.map((relation, i) => {
            const { item: neighbor, manual } = relation
            return (
              <button key={neighbor.id} type="button" onClick={() => choose(neighbor.id)}
                title={neighbor.title + " · " + explanation(relation)} aria-label={"设为中心 " + neighbor.title}
                onMouseEnter={() => setHighlight(neighbor.id)} onMouseLeave={() => setHighlight("")}
                onFocus={() => setHighlight(neighbor.id)} onBlur={() => setHighlight("")}
                style={position(neighbors[i])} data-active={highlight === neighbor.id}
                className="absolute flex h-20 -translate-1/2 flex-col justify-center gap-1 rounded-xl border border-[#dfe3db] bg-white px-2.5 text-left transition-colors data-[active=true]:border-[#778870] data-[active=true]:bg-[#f3f6ef] sm:px-3.5">
                <span className={manual ? "flex items-center gap-1 text-xs text-[#53674e]" : "flex items-center gap-1 text-xs text-[#7f6a50]"}>
                  {manual ? <><Link2 size={13} />手动关联</> : <><Hash size={13} />共享标签</>}
                </span>
                <span className="line-clamp-2 w-full text-[13px] leading-5 [overflow-wrap:anywhere]">{neighbor.title}</span>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

function firstConnected(catalog: Catalog) {
  const ids = new Set(catalog.items.map((item) => item.id))
  const pair = catalog.edges.find(([a, b]) => a !== b && ids.has(a) && ids.has(b))
  if (pair) return pair[0]
  const seen = new Map<string, string>()
  for (const item of catalog.items) {
    for (const name of item.tags) {
      const tag = name.toLowerCase()
      if (seen.has(tag) && seen.get(tag) !== item.id) return seen.get(tag)
      seen.set(tag, item.id)
    }
  }
  return catalog.items[0]?.id
}

export function RelationMap({ catalog, initialId, open, ask }: MapProps) {
  const top = useRef<HTMLDivElement>(null)
  const [focus, setFocus] = useState(initialId)
  const [previous, setPrevious] = useState<string[]>([])
  const [page, setPage] = useState(0)
  const [highlight, setHighlight] = useState("")
  const active = useMemo(() => ({
    ...catalog, items: catalog.items.filter((item) => !item.archived),
  }), [catalog])
  const byId = useMemo(() => new Map(active.items.map((item) => [item.id, item])), [active])
  const fallback = useMemo(() => firstConnected(active), [active])
  const item = byId.get(focus ?? "") ?? byId.get(fallback ?? "")
  const neighbors = useMemo(() => item ? related(item, active) : [], [item, active])
  const history = previous.filter((id) => id !== item?.id && byId.has(id))
  const lastPage = Math.max(0, Math.ceil(neighbors.length / PAGE_SIZE) - 1)
  const current = Math.min(page, lastPage)
  const group = neighbors.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)

  useEffect(() => {
    setFocus(initialId)
    setPrevious([])
    setPage(0)
    setHighlight("")
  }, [initialId])

  function showGroup(index: number) {
    setPage(index)
    setHighlight("")
    if (top.current && top.current.getBoundingClientRect().top < 0) {
      top.current.scrollIntoView({ block: "start" })
    }
  }

  function choose(id: string, back = false) {
    if (item && id !== item.id) {
      setPrevious(back ? history.slice(0, -1) : [...history.slice(-19), item.id])
      setFocus(id)
      showGroup(0)
    }
  }

  if (!item) return (
    <div className="flex flex-col items-center gap-3 py-24 text-center">
      <Network className="size-7 text-[#6d7b66]" />
      <h2 className="font-medium">还没有可以展示的材料</h2>
      <p className="max-w-sm text-sm leading-6 text-muted-foreground">
        先在知识库添加笔记、文件或新闻。手动关联或使用相同标签的材料会在这里相连。
      </p>
    </div>
  )

  return (
    <div ref={top} className="min-w-0 scroll-mt-20">
      <div className="flex flex-wrap items-center gap-2">
        {history.length > 0 && (
          <Button variant="outline" size="icon-lg" aria-label="返回上一份中心材料" title="返回上一份中心材料"
            className="rounded-full" onClick={() => choose(history[history.length - 1], true)}><ArrowLeft /></Button>
        )}
        <TitleSearch items={active.items} choose={choose} />
        <Button className="ml-auto h-10 rounded-full" onClick={() => ask([item.id, ...group.map((r) => r.item.id)])}>
          <MessageCircle />{group.length ? "基于本组提问" : "就此提问"}
        </Button>
      </div>
      <div className="mt-7 mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-xs text-muted-foreground">
        <div className="flex items-center gap-4">
          <span className="flex items-center gap-1.5"><span className="w-5 border-t-2 border-[#71826b]" />手动关联</span>
          <span className="flex items-center gap-1.5"><span className="w-5 border-t-2 border-dashed border-[#998974]" />仅共享标签</span>
        </div>
        <span aria-live="polite">本组 {group.length + 1} 份材料</span>
      </div>
      <Diagram item={item} group={group} choose={choose} open={open} highlight={highlight} setHighlight={setHighlight} />
      {!!group.length && <>
        <p className="mt-3 text-xs leading-5 text-muted-foreground">
          点击中心查看材料，点击相邻材料切换中心。提问范围为当前图中的材料。
        </p>
        <div className="mt-7 flex items-center justify-between gap-3">
          <h2 className="text-base font-semibold">相邻材料 <span className="ml-1 font-normal tabular-nums text-muted-foreground">{neighbors.length}</span></h2>
          {lastPage > 0 && (
            <div className="flex items-center gap-2 text-xs tabular-nums text-muted-foreground">
              <Button aria-label="上一组" variant="ghost" size="icon-sm" disabled={!current} onClick={() => showGroup(current - 1)}>
                <ChevronLeft />
              </Button>
              {current + 1} / {lastPage + 1}
              <Button aria-label="下一组" variant="ghost" size="icon-sm" disabled={current === lastPage} onClick={() => showGroup(current + 1)}>
                <ChevronRight />
              </Button>
            </div>
          )}
        </div>
        <ul className="mt-2 divide-y">
          {group.map((relation) => {
            const neighbor = relation.item
            const Icon = icons[neighbor.kind]
            return (
              <li key={neighbor.id} className="flex items-center gap-3 py-3"
                onMouseEnter={() => setHighlight(neighbor.id)} onMouseLeave={() => setHighlight("")}>
                <Icon className="size-4 shrink-0 text-muted-foreground" />
                <button onClick={() => open(neighbor.id)} className="min-w-0 flex-1 text-left [overflow-wrap:anywhere]">
                  <span className="line-clamp-2 text-sm font-medium hover:underline">{neighbor.title}</span>
                  <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                    {neighbor.space} · {explanation(relation)}
                  </span>
                </button>
                <Button variant="ghost" size="sm" className="rounded-full text-muted-foreground" onClick={() => choose(neighbor.id)}
                  aria-label={"切换中心到 " + neighbor.title}><Crosshair />设为中心</Button>
              </li>
            )
          })}
        </ul>
      </>}
    </div>
  )
}
