import { useEffect, useRef, useState } from "react"
import { ArrowRight, BookOpen, Check, LoaderCircle, Plus } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"
import { bjDay, problem, request } from "./desk"

type Note = { id: string; revision: number; date: string; text: string }
type Node = {
  id: string
  revision: number
  title: string
  url: string
  source: string
  date: string
  time?: string
  dateBasis: "published" | "manual" | "unknown"
  excerpt: string
  page: number
  matched: string[]
  added: string[]
  removed: string[]
  kind: string
}
type Trace = {
  id?: string
  name: string
  aliases: string[]
  revision: number
  nodes: Node[]
  undated: Node[]
  notes: Note[]
  warnings: string[]
}
type Saved = { id: string; name: string; aliases: string[]; revision: number }
type Props = {
  open: (id: string) => void
  compare: (ids: string[], focus: string, question: string, conceptName?: string) => void
  notify: (text: string) => void
  refreshToken: number
  initialName?: string
  back?: () => void
  backLabel?: string
}
const splitAliases = (text: string) =>
  text
    .split(/[,，;；\n]/)
    .map((x) => x.trim())
    .filter(Boolean)
const normalizedName = (value: string) =>
  value
    .toLocaleLowerCase()
    .replace(/[-‐‑‒–—_/\s]+/g, " ")
    .trim()
    .replace(/([\u3400-\u9fff])\s+([a-z])|([a-z])\s+([\u3400-\u9fff])/g, "$1$2$3$4")
const key = (item: { id: string; revision: number }) => `${item.id}\0${item.revision}`
function link(value: string) {
  try {
    const u = new URL(value)
    return (u.protocol === "http:" || u.protocol === "https:") && !u.username && !u.password
      ? u.href
      : undefined
  } catch {
    return undefined
  }
}
function validNotes(value: Trace) {
  const active = new Set([...value.nodes, ...value.undated].map(key))
  return (value.notes || []).filter((n) => active.has(key(n)))
}
function validDate(value: string) {
  if (!value) return true
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value > bjDay()) return false
  const date = new Date(value + "T00:00:00Z")
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export function Concepts({ open, compare, notify, refreshToken, initialName, back, backLabel }: Props) {
  const [name, setName] = useState(initialName || "")
  const [aliases, setAliases] = useState("")
  const [saved, setSaved] = useState<Saved[]>([])
  const [trace, setTrace] = useState<Trace | null>(null)
  const [notes, setNotes] = useState<Note[]>([])
  const [demo, setDemo] = useState(false)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const [dirty, setDirty] = useState(false)
  const [formDirty, setFormDirty] = useState(false)
  const [pending, setPending] = useState<(() => void) | null>(null)
  const [showAll, setShowAll] = useState(false)
  const nodeRefs = useRef(new Map<string, HTMLElement>())
  const [selected, setSelected] = useState<string[]>([])
  const [focus, setFocus] = useState("")
  const seq = useRef(0)
  const current = useRef<{ trace: Trace | null; notes: Note[]; demo: boolean }>({
    trace: null,
    notes: [],
    demo: false,
  })
  useEffect(() => {
    current.current = { trace, notes, demo }
  }, [trace, notes, demo])
  async function loadSaved() {
    try {
      setSaved((await request<{ concepts: Saved[] }>("knowledge/concepts")).concepts)
    } catch (e) {
      setError(problem(e))
    }
  }
  useEffect(() => {
    let active = true
    void request<{ concepts: Saved[] }>("knowledge/concepts")
      .then(({ concepts }) => {
        if (!active) return
        setSaved(concepts)
        if (initialName?.trim()) {
          const found = concepts.find((c) => c.name === initialName.trim())
          return execute("knowledge/concept/trace", found ? { id: found.id } : { name: initialName.trim(), aliases: [], notes: [] })
        }
      })
      .catch((e) => { if (active) setError(problem(e)) })
    return () => {
      active = false
      seq.current++
    }
  }, [])
  useEffect(() => {
    const state = current.current
    if (!refreshToken || !state.trace || state.demo) return
    const old = state.trace
    void execute("knowledge/concept/trace", {
      name: old.name,
      aliases: old.aliases,
      ...(old.id ? { id: old.id, revision: old.revision } : {}),
      notes: state.notes,
    })
  }, [refreshToken])
  function clear() {
    seq.current++
    setTrace(null)
    setNotes([])
    setDemo(false)
    setDirty(false)
    setSelected([])
    setFocus("")
    setError("")
    setBusy("")
    setFormDirty(false)
    setShowAll(false)
  }
  function navigate(action: () => void) {
    if (dirty || formDirty || (trace && !trace.id && !demo)) setPending(() => action)
    else action()
  }
  async function execute(path: string, body: object, example = false) {
    const marker = ++seq.current
    setBusy(example ? "正在读取示例…" : path.endsWith("save") ? "正在保存…" : "正在梳理…")
    setError("")
    try {
      const value = await request<Trace>(path, body)
      if (seq.current !== marker) return
      setTrace(value)
      setName(value.name)
      setAliases(value.aliases.join("，"))
      setNotes(validNotes(value))
      setDemo(example)
      setDirty((old) => (path.endsWith("save") || example ? false : old))
      setFormDirty(false)
      setShowAll(false)
      setSelected([])
      setFocus("")
      if (path.endsWith("save")) {
        await loadSaved()
        notify("概念沿革已保存")
      }
    } catch (e) {
      if (seq.current === marker) setError(problem(e))
    } finally {
      if (seq.current === marker) setBusy("")
    }
  }
  function submit(path: "trace" | "save") {
    const terms = splitAliases(aliases)
    const normalized = [name.trim(), ...terms].map(normalizedName)
    if (!name.trim() || Array.from(name.trim()).length > 120) return setError("概念名称应为 1 至 120 字。")
    if (
      terms.length > 20 ||
      terms.some((s) => Array.from(s).length > 120) ||
      new Set(normalized).size !== normalized.length
    )
      return setError("别名最多 20 项，每项不超过 120 字，且不能与概念名称或其他别名重复。")
    if (notes.some((n) => !validDate(n.date) || Array.from(n.text).length > 2000))
      return setError("日期须有效且不晚于今天；每条解读不超过 2000 字。")
    void execute("knowledge/concept/" + path, {
      name: name.trim(),
      aliases: terms,
      ...(trace?.id ? { id: trace.id, revision: trace.revision } : {}),
      notes,
    })
  }
  function editNote(node: Node, field: "date" | "text", value: string) {
    setNotes((old) => {
      const existing = old.find((n) => key(n) === key(node)) || {
        id: node.id,
        revision: node.revision,
        date: "",
        text: "",
      }
      return [...old.filter((n) => key(n) !== key(node)), { ...existing, [field]: value }]
    })
    setDirty(true)
  }
  function toggle(node: Node) {
    if (selected.includes(node.id)) {
      setSelected(selected.filter((id) => id !== node.id))
      if (focus === node.id) setFocus("")
    } else if (selected.length < 2) setSelected([...selected, node.id])
  }
  const all = trace ? [...trace.nodes, ...trace.undated] : []
  const chosen = all.filter((n) => selected.includes(n.id))
  const liveKeys = new Set(all.map(key))
  const staleNotes = trace?.notes.filter((n) => !liveKeys.has(key(n))) || []
  function summary(node: Node) {
    const note = notes.find((n) => key(n) === key(node))
    let value = (note?.text || "").trim()
    let basis = demo ? "编辑解读" : "我的解读"
    if (!value) {
      const found = node.excerpt
        .split(/(?<=[。！？!?])|\n/)
        .map((s) => s.trim())
        .find((s) => s && node.matched.some((term) => normalizedName(s).includes(normalizedName(term))))
      value = found || node.title
      basis = found ? (demo ? "选编摘要" : "材料句子") : "材料标题"
    }
    const chars = Array.from(value)
    return { text: chars.length > 80 ? chars.slice(0, 80).join("") + "…（已截断）" : value, basis }
  }
  function entry(node: Node, index: number, unknown: boolean) {
    const note = notes.find((n) => key(n) === key(node)),
      url = link(node.url)
    return (
      <article
        key={key(node)}
        tabIndex={-1}
        ref={(el) => {
          if (el) nodeRefs.current.set(key(node), el)
          else nodeRefs.current.delete(key(node))
        }}
        className="relative min-w-0 border-l border-neutral-200 pb-9 pl-7 last:pb-0"
      >
        <span
          aria-hidden="true"
          className="absolute -left-[5px] top-1.5 size-[9px] rounded-full bg-[#71816d] ring-4 ring-white"
        />
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-500">
          <span className="font-medium text-[#52684f]">
            {unknown ? "日期待确认" : node.date.slice(0, 10)}
            {!unknown && node.time && <> · {node.time}（北京时间）</>}
          </span>
          <span>
            {node.dateBasis === "manual"
              ? "手动补充"
              : node.dateBasis === "published"
                ? "发布日期"
                : "时间未知"}
          </span>
          <span>
            第 {index + 1} 条 · v{node.revision}
          </span>
        </div>
        <div className="mt-2 flex items-start gap-3">
          {!demo && (
            <Checkbox
              aria-label={"选择对照材料 " + node.title}
              checked={selected.includes(node.id)}
              disabled={!selected.includes(node.id) && selected.length >= 2}
              onCheckedChange={() => toggle(node)}
              className="mt-1"
            />
          )}
          <div className="min-w-0 flex-1">
            <h3 className="text-base leading-7 font-semibold [overflow-wrap:anywhere]">{node.title}</h3>
            <p className="mt-1 text-xs text-neutral-500 [overflow-wrap:anywhere]">
              {node.source || "来源未知"} · 第 {node.page} 页
            </p>
          </div>
        </div>
        <div className="mt-4 grid gap-3 text-sm leading-6 text-neutral-700">
          <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{node.excerpt}</p>
          {(node.added.length > 0 || node.removed.length > 0) && (
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs leading-5">
              {node.added.length > 0 && (
                <span>
                  <span className="text-neutral-500">值得核对的新术语：</span>
                  {node.added.join("、")}
                </span>
              )}
              {node.removed.length > 0 && (
                <span>
                  <span className="text-neutral-500">未在此片段出现：</span>
                  {node.removed.join("、")}
                </span>
              )}
            </div>
          )}
          {note?.text && (
            <p className="whitespace-pre-wrap border-l-2 border-[#c9d3c5] pl-3 text-[#435344] [overflow-wrap:anywhere]">
              <span className="text-xs text-neutral-500">{demo ? "编辑解读　" : "我的解读　"}</span>
              {note.text}
            </p>
          )}
        </div>
        <details className="mt-4 text-sm text-neutral-600">
          <summary className="cursor-pointer hover:text-black">
            {demo ? "查看选编摘要与来源" : "查看摘录与来源"}
          </summary>
          <div className="mt-3 rounded-xl bg-neutral-50 p-4 leading-7 [overflow-wrap:anywhere]">
            <p className="whitespace-pre-wrap">{node.excerpt}</p>
            <p className="mt-2 text-xs text-neutral-500">
              {node.source || "来源未知"} · 第 {node.page} 页 · v{node.revision}
            </p>
            {url && (
              <a
                href={url}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-2 inline-block text-xs underline underline-offset-4"
              >
                打开来源 ↗
              </a>
            )}
            {!demo && (
              <div>
                <Button
                  variant="ghost"
                  size="sm"
                  className="mt-2 -ml-2 rounded-full"
                  onClick={() => open(node.id)}
                >
                  打开知识条目
                  <ArrowRight />
                </Button>
              </div>
            )}
          </div>
        </details>
        {!demo && (
          <details className="mt-3 text-sm text-neutral-600">
            <summary className="cursor-pointer hover:text-black">补充日期与阶段解读</summary>
            <div className="mt-3 grid max-w-2xl gap-3 rounded-xl border p-4">
              {node.dateBasis !== "published" ? (
                <label className="grid max-w-56 gap-1.5 text-xs text-neutral-600">
                  可靠日期
                  <Input
                    type="date"
                    max={bjDay()}
                    aria-label={"材料日期 " + node.title}
                    value={note?.date || ""}
                    onChange={(e) => editNote(node, "date", e.target.value)}
                  />
                </label>
              ) : (
                <p className="text-xs text-neutral-500">使用材料的发布日期；可补充自己的阶段解读。</p>
              )}
              <label className="grid gap-1.5 text-xs text-neutral-600">
                阶段解读
                <Textarea
                  aria-label={"阶段解读 " + node.title}
                  value={note?.text || ""}
                  maxLength={2000}
                  onChange={(e) => editNote(node, "text", e.target.value)}
                  placeholder="记下你的判断或待核对的问题…"
                />
              </label>
              <p className="text-xs leading-5 text-neutral-500">
                日期与解读绑定此材料的当前版本，保存整条沿革后保留。
              </p>
            </div>
          </details>
        )}
      </article>
    )
  }
  return (
    <div className="min-w-0 max-w-[960px]">
      {back && (
        <Button variant="ghost" className="mb-4" onClick={() => navigate(back)}>
          {backLabel || "返回知识库"}
        </Button>
      )}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[30px] leading-[1.2] font-medium tracking-[-0.025em] sm:text-[32px]">
            概念沿革
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-neutral-500">
            从知识库里的材料出发，沿时间查看概念的描述与关注点，逐条核对来源。
          </p>
        </div>
        {trace && !demo && (
          <Button
            variant="outline"
            className="rounded-full"
            onClick={() =>
              navigate(() => {
                clear()
                setName("")
                setAliases("")
              })
            }
          >
            <Plus />
            新建沿革
          </Button>
        )}
      </div>
      {!trace && (
        <>
          <section className="mt-7 flex flex-wrap items-center justify-between gap-3 border-y border-neutral-200 py-4">
            <p className="text-sm leading-6 text-neutral-600">选编示例 · 只读，不导入资料或写入知识库。</p>
            <Button
              variant="outline"
              className="rounded-full"
              disabled={!!busy}
              onClick={() => navigate(() => void execute("knowledge/concept/demo", {}, true))}
            >
              <BookOpen />
              查看仿真到现实迁移示例
              <ArrowRight />
            </Button>
          </section>
          <section className="mt-8 max-w-[760px]">
            <h2 className="font-semibold">梳理自己的概念</h2>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <label className="flex flex-col gap-2 text-sm">
                概念名称
                <Input
                  aria-label="概念名称"
                  value={name}
                  maxLength={120}
                  onChange={(e) => {
                    setName(e.target.value)
                    setFormDirty(true)
                    setError("")
                  }}
                  placeholder="例如：仿真到现实迁移"
                />
              </label>
              <label className="flex flex-col gap-2 text-sm">
                中英文别名
                <Input
                  aria-label="概念别名"
                  value={aliases}
                  onChange={(e) => {
                    setAliases(e.target.value)
                    setFormDirty(true)
                    setError("")
                  }}
                  placeholder="例如：sim-to-real"
                />
                <span className="text-xs text-neutral-500">用逗号分隔</span>
              </label>
            </div>
            <Button
              className="mt-4 rounded-full"
              disabled={!!busy || !name.trim()}
              onClick={() => submit("trace")}
            >
              梳理概念
              <ArrowRight />
            </Button>
          </section>
          {saved.length > 0 && (
            <section className="mt-10 max-w-[760px]">
              <h2 className="border-b pb-3 font-semibold">已保存的沿革</h2>
              {saved.map((item) => (
                <button
                  key={item.id}
                  disabled={!!busy}
                  onClick={() => navigate(() => void execute("knowledge/concept/trace", { id: item.id }))}
                  className="flex w-full items-center gap-3 border-b py-4 text-left hover:bg-neutral-50"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium [overflow-wrap:anywhere]">{item.name}</span>
                    <span className="mt-1 block text-xs text-neutral-500">
                      {item.aliases.join("、") || "无别名"} · v{item.revision}
                    </span>
                  </span>
                  <ArrowRight size={16} />
                </button>
              ))}
            </section>
          )}
        </>
      )}
      {busy && (
        <p role="status" className="mt-5 flex items-center gap-2 text-sm text-neutral-500">
          <LoaderCircle size={15} className="animate-spin" />
          {busy}
        </p>
      )}
      {error && (
        <p
          role="alert"
          className="mt-5 rounded-xl bg-amber-50 p-4 text-sm text-amber-900 [overflow-wrap:anywhere]"
        >
          {error}
        </p>
      )}
      {trace && (
        <section className="mt-8">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b pb-5">
            <div className="min-w-0">
              <div className="text-xs text-neutral-500">
                {demo
                  ? "选编示例 · 只读 · 不写入知识库"
                  : trace.id
                    ? `已保存 · v${trace.revision}`
                    : "尚未保存"}
              </div>
              <h2 className="mt-2 text-2xl font-semibold [overflow-wrap:anywhere]">{trace.name}</h2>
              <p className="mt-1 text-sm text-neutral-500">
                {trace.aliases.length ? trace.aliases.join(" · ") : "无别名"} · {all.length} 条材料
              </p>
            </div>
            {demo ? (
              <Button
                variant="outline"
                className="rounded-full"
                onClick={() => {
                  clear()
                  setName("")
                  setAliases("")
                }}
              >
                退出示例
              </Button>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="outline"
                  className="rounded-full"
                  disabled={!!busy}
                  onClick={() => submit("trace")}
                >
                  更新梳理
                </Button>
                <Button className="rounded-full" disabled={!!busy} onClick={() => submit("save")}>
                  <Check />
                  保存沿革
                </Button>
              </div>
            )}
          </div>
          {trace.warnings.map((warning, index) => (
            <p
              key={index}
              className={
                "mt-3 text-xs leading-5 [overflow-wrap:anywhere] " +
                (warning.startsWith("相邻节点的增减词") ? "text-neutral-500" : "text-amber-800")
              }
            >
              {warning}
            </p>
          ))}
          {dirty && !demo && (
            <p className="mt-3 text-xs text-amber-800">
              有未保存的补充；更新梳理可按新日期重新排列，保存沿革后保留。
            </p>
          )}
          {!demo && staleNotes.length > 0 && (
            <details className="mt-4 rounded-xl border p-4 text-sm">
              <summary className="cursor-pointer font-medium">回看过期版本解读 · {staleNotes.length}</summary>
              <p className="mt-2 text-xs leading-5 text-neutral-500">
                以下内容只对应旧版本，不应用于当前材料；归档材料也可能在此列出。
              </p>
              <ul className="mt-3 divide-y">
                {staleNotes.map((note) => (
                  <li key={key(note)} className="py-3 [overflow-wrap:anywhere]">
                    <p className="text-xs text-neutral-500">
                      {all.find((n) => n.id === note.id)?.title || "已不可用材料 " + note.id} · v
                      {note.revision}
                      {note.date ? " · " + note.date : ""}
                    </p>
                    <p className="mt-1 whitespace-pre-wrap leading-6">{note.text || "未填写阶段解读"}</p>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {trace.nodes.length >= 3 && (
            <details className="mt-5 rounded-xl border bg-[#f8f9f7] p-4 text-sm">
              <summary className="cursor-pointer font-medium">
                沿革概览 · {trace.nodes.length} 条有日期材料
              </summary>
              <p className="mt-2 text-xs leading-5 text-neutral-500">
                {!trace.warnings.some((warning) => warning.includes("同日")) &&
                  "同日无确切时间时不推断先后；"}
                日期待确认的材料不纳入概览。点击一条可定位到对应材料。
              </p>
              <ol className="mt-3 divide-y">
                {trace.nodes.slice(0, showAll ? undefined : 8).map((node) => {
                  const item = summary(node)
                  return (
                    <li key={key(node)}>
                      <button
                        type="button"
                        className="flex w-full gap-3 py-2.5 text-left hover:underline"
                        onClick={() => {
                          const target = nodeRefs.current.get(key(node))
                          target?.scrollIntoView({ behavior: "smooth", block: "start" })
                          target?.focus({ preventScroll: true })
                        }}
                      >
                        <span className="w-28 shrink-0 text-xs text-neutral-500">
                          <span className="block">{node.date.slice(0, 10)}</span>
                          {node.time && <span className="mt-0.5 block">{node.time} 北京时间</span>}
                        </span>
                        <span className="min-w-0 leading-5 [overflow-wrap:anywhere]">
                          {item.text} <span className="text-xs text-neutral-500">· {item.basis}</span>
                        </span>
                      </button>
                    </li>
                  )
                })}
              </ol>
              {trace.nodes.length > 8 && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="mt-2 rounded-full"
                  onClick={() => setShowAll(!showAll)}
                >
                  {showAll ? "收起" : `显示全部 ${trace.nodes.length} 条`}
                </Button>
              )}
            </details>
          )}
          {!demo && selected.length > 0 && (
            <div className="mt-5 flex flex-wrap items-center gap-3 rounded-xl bg-neutral-50 p-4 text-sm">
              <span className="mr-auto">已选择 {selected.length} / 2 条材料</span>
              {chosen.length === 2 && (
                <label className="flex flex-wrap items-center gap-2 text-xs">
                  新材料
                  <select
                    aria-label="选择新材料"
                    value={focus}
                    onChange={(e) => setFocus(e.target.value)}
                    className="max-w-72 rounded-lg border bg-white px-2 py-1.5"
                  >
                    <option value="">请选择新材料</option>
                    {chosen.map((node) => (
                      <option key={node.id} value={node.id}>
                        {node.title}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <Button
                size="sm"
                className="rounded-full"
                disabled={chosen.length !== 2 || !focus}
                onClick={() =>
                  navigate(() =>
                    compare(
                      [focus, ...selected.filter((id) => id !== focus)],
                      focus,
                      `${trace.name}如何变化？`,
                      trace.name,
                    ),
                  )
                }
              >
                研究对照
                <ArrowRight />
              </Button>
            </div>
          )}
          {!all.length ? (
            <div className="border-b py-14 text-center text-sm text-neutral-500">
              没有找到匹配材料。可以换个概念或别名，再次梳理。
            </div>
          ) : (
            <div className="mt-8 max-w-[800px]">
              {trace.nodes.length > 0 && (
                <section>
                  <h3 className="mb-5 text-sm font-semibold">按时间查看</h3>
                  {trace.nodes.map((node, index) => entry(node, index, false))}
                </section>
              )}
              {trace.undated.length > 0 && (
                <section className="mt-10">
                  <h3 className="mb-2 text-sm font-semibold">
                    日期待确认 <span className="font-normal text-neutral-500">{trace.undated.length}</span>
                  </h3>
                  <p className="mb-5 text-xs leading-5 text-neutral-500">
                    这些材料暂不参与时间先后判断，可核对来源后补充日期。
                  </p>
                  {trace.undated.map((node, index) => entry(node, index, true))}
                </section>
              )}
            </div>
          )}
        </section>
      )}
      <Dialog
        open={!!pending}
        onOpenChange={(open) => {
          if (!open) setPending(null)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>放弃未保存的内容？</DialogTitle>
            <DialogDescription>切换后，尚未保存的概念名称、别名或材料补充将丢失。</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setPending(null)}>
              继续编辑
            </Button>
            <Button
              onClick={() => {
                const action = pending
                setPending(null)
                action?.()
              }}
            >
              放弃并继续
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
