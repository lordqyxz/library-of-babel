import { lazy, Suspense, useEffect, useId, useRef, useState } from "react"
import {
  Archive, ArchiveRestore, ArrowUpRight, Check, FileText, History, Link2, LoaderCircle,
  MessageCircle, Newspaper, NotebookPen, Pencil, Plus, Search, Unlink, X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle,
} from "@/components/ui/sheet"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { problem, request } from "./desk"
import { draftFor, ItemEditor, tagsOf, validateDraft, type Draft } from "./ItemEditor"
import { kinds, sharedTags, type KnowledgeDetail, type KnowledgeItem } from "./knowledge"

const PaperCheck = lazy(() => import("./PaperCheck").then((m) => ({ default: m.PaperCheck })))

type ItemPanelProps = {
  itemId: string | null
  items: KnowledgeItem[]
  edges: [string, string][]
  spaces: string[]
  initialSpace: string
  onClose: () => void
  onChanged: (id?: string) => Promise<void>
  onAsk: (id: string) => void
  onCompare: (id: string) => void
  onTrace?: (id: string) => void
  onLinkTopic?: () => void
  onOpen: (id: string) => void
  notify: (text: string) => void
}

const icons = { note: NotebookPen, file: FileText, news: Newspaper }
const stamp = (date: string) => date.replace("T", " ").slice(0, 16)
type Popup = "archive" | "history" | "links" | "discard" | "close" | null

function Metadata({ item }: { item: KnowledgeDetail }) {
  const url = /^https?:\/\/[^\s<>]+$/i.test(item.url) ? item.url : ""
  return (
    <header>
      <h2 className="text-2xl leading-snug font-semibold tracking-tight sm:text-[28px]">{item.title}</h2>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs leading-5 text-muted-foreground">
        <span>{item.space}</span>
        <span>更新于 {stamp(item.updated)}</span>
        <span>第 {item.revision} 版</span>
        {item.archived && <span className="text-amber-800">已归档</span>}
      </div>
      {!!item.tags.length && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {item.tags.map((tag) => (
            <span key={tag} className="rounded-md bg-[#f0f2ed] px-2 py-1 text-xs text-[#536248]">{tag}</span>
          ))}
        </div>
      )}
      {(item.source || url || item.published) && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] leading-5 text-muted-foreground">
          {url ? (
            <a href={url} rel="noopener noreferrer" target="_blank"
              className="inline-flex min-w-0 items-center gap-1 text-foreground underline decoration-neutral-300 underline-offset-4">
              <span>{item.source || "查看原始来源"}</span><ArrowUpRight className="size-3.5 shrink-0" />
            </a>
          ) : item.source && <span>来源 · {item.source}</span>}
          {item.published && <span>发布于 {stamp(item.published)}</span>}
        </div>
      )}
    </header>
  )
}

function Pages({ item }: { item: KnowledgeDetail }) {
  const prefix = useId()
  const file = item.kind === "file"
  return (
    <div className="mt-6 border-t pt-5">
      {file && item.pages.length > 1 && (
        <label className="mb-5 flex items-center justify-between gap-3 text-xs text-muted-foreground">
          {item.pages.length} 页可读文本
          <select
            className="rounded-lg border bg-background px-2 py-1.5 text-foreground"
            aria-label="跳到原文页码"
            value=""
            onChange={(e) => document.getElementById(prefix + e.target.value)?.scrollIntoView({ block: "start" })}
          >
            <option value="" disabled>跳到页码</option>
            {item.pages.map(({ page }) => <option key={page} value={page}>第 {page} 页</option>)}
          </select>
        </label>
      )}
      {item.pages.map(({ page, text }) => (
        <section key={page} id={prefix + page} className="scroll-mt-5 not-first:mt-8 not-first:border-t not-first:pt-6">
          {file && <h3 className="mb-3 text-xs text-muted-foreground">第 {page} 页</h3>}
          <p className="whitespace-pre-wrap text-[15px] leading-8 text-neutral-800 sm:text-base">{text}</p>
        </section>
      ))}
    </div>
  )
}

function Connections({
  item, active, linked, onOpen, onLink, busy,
}: {
  item: KnowledgeItem
  active: KnowledgeItem[]
  linked: Set<string>
  onOpen: (id: string) => void
  onLink: (id: string, remove: boolean) => void
  busy: boolean
}) {
  const [query, setQuery] = useState("")
  const term = query.trim().toLowerCase()
  const visible = active
    .filter((row) =>
      !term || [row.title, row.space, row.source, ...row.tags].some((value) => value.toLowerCase().includes(term))
    )
    .map((row) => ({ row, joined: linked.has(row.id), common: sharedTags(item, row) }))
    .sort((a, b) => Number(b.joined) - Number(a.joined) || b.common.length - a.common.length)
  return (
    <>
      <DialogHeader>
        <DialogTitle>关联材料</DialogTitle>
        <DialogDescription>点击标题阅读材料。解除关联会保留两份材料。</DialogDescription>
      </DialogHeader>
      <div className="relative">
        <Search className="absolute top-2.5 left-3 size-4 text-muted-foreground" />
        <Input aria-label="搜索关联材料" value={query} onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索标题、空间、来源或标签" className="pl-9" />
      </div>
      <ul className="max-h-[49dvh] min-w-0 divide-y overflow-y-auto">
        {visible.map(({ row: item, joined, common }) => {
          const Icon = icons[item.kind]
          return (
            <li className="flex min-w-0 items-center gap-3 py-2" key={item.id}>
              <Icon className="size-4 shrink-0 text-muted-foreground" />
              <button type="button" className="min-w-0 flex-1 text-left text-sm" disabled={busy} onClick={() => onOpen(item.id)}>
                <span className="line-clamp-2 [overflow-wrap:anywhere] hover:underline">{item.title}</span>
                <span className="mt-1 block truncate text-xs text-muted-foreground">
                  {item.space}{joined && " · 已关联"}{common.length > 0 && " · 同标签 " + common.join("、")}
                </span>
              </button>
              <Button disabled={busy} size="sm" variant={joined ? "ghost" : "outline"}
                className="rounded-full" onClick={() => onLink(item.id, joined)}
                aria-label={(joined ? "解除关联 " : "关联 ") + item.title}>
                {joined ? <><Unlink />解除</> : <><Plus />关联</>}
              </Button>
            </li>
          )
        })}
        {!visible.length && (
          <li className="py-8 text-center text-sm text-muted-foreground">
            {term ? "没有匹配的材料。" : "暂无其他可关联的材料。"}
          </li>
        )}
      </ul>
    </>
  )
}

export function ItemPanel({
  itemId, items, edges, spaces, initialSpace, onClose, onChanged, onAsk, onCompare, onTrace, onLinkTopic, onOpen, notify,
}: ItemPanelProps) {
  const [item, setItem] = useState<KnowledgeDetail | null>(null)
  const [draft, setDraft] = useState<Draft | null>(() => itemId ? null : draftFor(null, initialSpace))
  const [popup, setPopup] = useState<Popup>(null)
  const [versions, setVersions] = useState<KnowledgeDetail[]>([])
  const [version, setVersion] = useState(0)
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const scroll = useRef<HTMLDivElement>(null)
  const active = items.filter((row) => !row.archived && row.id !== itemId)
  const linked = new Set(edges.flatMap(([a, b]) => a === itemId ? [b] : b === itemId ? [a] : []))
  const related = active.filter((row) => linked.has(row.id))
  const kind = item?.kind ?? "note"
  const Icon = icons[kind]

  useEffect(() => {
    if (!itemId) return
    let stopped = false
    setError("")
    request<{ item: KnowledgeDetail }>("knowledge/item?id=" + encodeURIComponent(itemId))
      .then(({ item }) => { if (!stopped) setItem(item) })
      .catch((cause) => { if (!stopped) setError(problem(cause)) })
    return () => { stopped = true }
  }, [itemId, retry])

  function dismiss(close: boolean) {
    if (busy) return
    if (draft) {
      const original = draftFor(item, initialSpace)
      if (draft.title !== original.title || draft.text !== original.text ||
          draft.space !== original.space || draft.tags !== original.tags ||
          draft.published !== original.published) {
        setPopup(close || !item ? "close" : "discard")
        return
      }
    }
    if (close || !item) onClose()
    else {
      setError("")
      setDraft(null)
    }
  }

  async function run(status: string, action: () => Promise<void>) {
    if (busy) return
    setBusy(status)
    setError("")
    try {
      await action()
    } catch (cause) {
      setError(problem(cause))
    } finally {
      setBusy("")
    }
  }

  function save() {
    if (!draft) return
    const note = !item || item.kind === "note"
    const issue = validateDraft(draft, note)
    if (issue) {
      setError(issue)
      return
    }
    const data = {
      title: draft.title.trim(), space: draft.space.trim() || "默认空间",
      tags: tagsOf(draft.tags), ...(note ? { text: draft.text } : {}),
      ...(item?.kind === "file" && draft.published !== (item.published || "").slice(0, 10)
        ? { published: draft.published } : {}),
    }
    void run("正在保存…", async () => {
      const { item: updated } = await request<{ item: KnowledgeDetail }>(
        item ? "knowledge/update" : "knowledge/note",
        item ? { ...data, id: item.id, revision: item.revision } : data,
      )
      setItem(updated)
      setDraft(null)
      scroll.current?.scrollTo(0, 0)
      await onChanged(updated.id)
      notify(item ? "修改已保存" : "笔记已保存")
      if (!item) onOpen(updated.id)
    })
  }

  function openHistory(id: string) {
    setPopup("history")
    setVersions([])
    setVersion(0)
    void run("正在加载版本…", async () => {
      const result = await request<{ versions: KnowledgeDetail[] }>("knowledge/history?id=" + encodeURIComponent(id))
      setVersions(result.versions.sort((a, b) => b.revision - a.revision))
    })
  }

  function archive(entry: KnowledgeDetail) {
    void run(entry.archived ? "正在恢复…" : "正在归档…", async () => {
      const { item: updated } = await request<{ item: KnowledgeDetail }>("knowledge/archive", {
        id: entry.id, archived: !entry.archived,
      })
      setItem(updated)
      setPopup(null)
      await onChanged()
      notify(updated.archived ? "材料已归档" : "材料已恢复")
      onClose()
    })
  }

  function connect(right: string, remove: boolean) {
    void run(remove ? "正在解除关联…" : "正在关联…", async () => {
      await request("knowledge/link", { left: itemId, right, remove })
      await onChanged()
      notify(remove ? "已解除关联" : "已关联材料")
    })
  }

  const status = error ? <p role="alert" className="text-sm text-red-700 [overflow-wrap:anywhere]">{error}</p>
    : busy ? <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
      <LoaderCircle className="size-4 animate-spin" />{busy}</p> : null

  return (
    <Sheet open onOpenChange={(open) => { if (!open) dismiss(true) }}>
      <SheetContent side="right" showCloseButton={false} className="w-full gap-0 sm:max-w-[720px]">
        <SheetHeader className="flex-row items-center gap-1.5 border-b px-4 py-3 sm:px-6">
          <SheetTitle className="mr-auto flex min-w-0 items-center gap-2 text-sm font-medium">
            <Icon className="size-4 shrink-0 text-[#69715f]" />
            {!itemId ? "新建笔记" : !item ? "材料详情" : draft ? "编辑" + kinds[kind] : kinds[kind]}
          </SheetTitle>
          <SheetDescription className="sr-only">阅读内容、编辑资料和管理材料关联</SheetDescription>
          {item && !draft && <>
            <Button disabled={!!busy} variant="ghost" size="sm" className="rounded-full"
              onClick={() => openHistory(item.id)}><History />历史版本</Button>
            {!item.archived && <Button disabled={!!busy} variant="ghost" size="sm" className="rounded-full"
              onClick={() => { setError(""); setDraft(draftFor(item, initialSpace)); scroll.current?.scrollTo(0, 0) }}>
              <Pencil />编辑
            </Button>}
          </>}
          <Button disabled={!!busy} onClick={() => dismiss(true)} aria-label="关闭面板"
            variant="ghost" size="icon-sm" className="rounded-full"><X /></Button>
        </SheetHeader>
        <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-7 [overflow-wrap:anywhere] sm:px-10 sm:py-9">
          {draft ? (
            <ItemEditor draft={draft} note={!item || item.kind === "note"} file={item?.kind === "file"} spaces={spaces}
              busy={!!busy} update={setDraft} save={save} />
          ) : item ? (
            <>
              <Metadata item={item} />
              {item.id === itemId && (
                <Suspense fallback={null}>
                  <PaperCheck key={item.id + ":" + item.revision} item={item} />
                </Suspense>
              )}
              {(!item.archived || !!related.length) && (
                <div className="mt-5 flex flex-wrap items-center gap-2">
                  {item.archived ? <span className="text-xs text-muted-foreground">关联材料</span> :
                    <Button size="sm" disabled={!!busy} className="rounded-full" variant="outline"
                      onClick={() => { setError(""); setPopup("links") }}>
                      <Link2 />关联材料{related.length > 0 && " · " + related.length}
                    </Button>}
                  {related.slice(0, item.archived ? related.length : 3).map((row) => (
                    <button key={row.id} className="max-w-full truncate rounded-lg bg-muted px-2.5 py-1.5 text-xs hover:bg-accent sm:max-w-52"
                      disabled={!!busy} onClick={() => onOpen(row.id)} title={row.title}>{row.title}</button>
                  ))}
                </div>
              )}
              <Pages item={item} />
            </>
          ) : error ? (
            <Button variant="outline" onClick={() => setRetry(retry + 1)}>重新加载</Button>
          ) : <p className="py-6 text-sm text-muted-foreground" role="status">正在读取材料…</p>}
        </div>
        {!popup && status && <div className="px-5 pb-3 sm:px-8">{status}</div>}
        {(item || draft) && (
          <footer className="flex flex-wrap items-center justify-end gap-2 border-t px-4 py-4 sm:px-7">
            {draft ? <>
              <Button disabled={!!busy} variant="ghost" className="rounded-full" onClick={() => dismiss(false)}>取消</Button>
              <Button disabled={!!busy} className="rounded-full" type="submit" form="knowledge-edit">
                <Check />{item ? "保存修改" : "保存笔记"}
              </Button>
            </> : item && <>
              <Button disabled={!!busy} className="mr-auto rounded-full text-muted-foreground"
                variant="ghost" onClick={() => { setError(""); if (item.archived) archive(item); else setPopup("archive") }}>
                {item.archived ? <><ArchiveRestore />恢复材料</> : <><Archive />归档</>}
              </Button>
              {!item.archived && onLinkTopic && <Button disabled={!!busy} variant="outline" className="rounded-full" onClick={onLinkTopic}>{onTrace ? "关联关注" : "关联专题"}</Button>}
              {onTrace && <Button disabled={!!busy} variant="outline" className="rounded-full" onClick={() => onTrace(item.id)}>研究脉络</Button>}
              {!item.archived && <Button disabled={!!busy} variant="outline" className="rounded-full" onClick={() => onCompare(item.id)}>以此作为新材料</Button>}
              {!item.archived && <Button disabled={!!busy} className="rounded-full" onClick={() => onAsk(item.id)}>
                <MessageCircle />就此提问
              </Button>}
            </>}
          </footer>
        )}
        <Dialog open={!!popup} onOpenChange={(open) => { if (!open && !busy) { setPopup(null); setError("") } }}>
          <DialogContent className={popup === "history" ? "min-w-0 sm:max-w-[640px]" : "min-w-0"}>
            {popup === "links" && item ? (
              <Connections item={item} active={active} linked={linked} busy={!!busy} onOpen={onOpen} onLink={connect} />
            ) : popup === "history" ? (
              <>
                <DialogHeader>
                  <DialogTitle>历史版本</DialogTitle>
                  <DialogDescription>按保存时间倒序排列，查看版本不会改变当前材料。</DialogDescription>
                </DialogHeader>
                {versions.length ? <>
                  <select className="w-full min-w-0 rounded-xl border bg-background px-3 py-2 text-sm"
                    aria-label="选择版本" value={version} onChange={(e) => setVersion(Number(e.target.value))}>
                    {versions.map((row, i) => <option key={row.revision} value={i}>
                      第 {row.revision} 版 · {stamp(row.updated)}{row.revision === item?.revision && " · 当前"}
                    </option>)}
                  </select>
                  <div key={version} className="max-h-[55dvh] overflow-y-auto pr-2 [overflow-wrap:anywhere]">
                    <Metadata item={versions[version]} />
                    <Pages item={versions[version]} />
                  </div>
                </> : !status && <p className="text-sm text-muted-foreground">暂无历史版本。</p>}
              </>
            ) : <>
              <DialogHeader>
                <DialogTitle>{popup === "archive" ? "归档这份材料？" : "放弃未保存的修改？"}</DialogTitle>
                <DialogDescription className="[overflow-wrap:anywhere]">
                  {popup === "archive" ? "「" + item?.title + "」将移出当前资料，可从归档中恢复。" : "离开后将丢失本次编辑的内容。"}
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button disabled={!!busy} variant="outline" className="rounded-full"
                  onClick={() => { setPopup(null); setError("") }}>{popup === "archive" ? "取消" : "继续编辑"}</Button>
                <Button disabled={!!busy} className="rounded-full" onClick={() => {
                  if (popup === "archive" && item) archive(item)
                  else if (popup === "close") onClose()
                  else { setPopup(null); setError(""); setDraft(null) }
                }}>{popup === "archive" ? "确认归档" : "放弃修改"}</Button>
              </DialogFooter>
            </>}
            {status}
          </DialogContent>
        </Dialog>
      </SheetContent>
    </Sheet>
  )
}
