import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { problem, request } from "./desk"
import { SpaceField } from "./Vault"
import { kinds, type Catalog, type KnowledgeItem } from "./knowledge"

type Evidence = { id: string; revision: number; page: number; number: number; text: string }
type Pair = {
  baseline: string
  status: "same" | "different" | "incomparable" | "insufficient"
  delta: string
  conditions: string
  impact: string
  check: string
  evidence: Evidence[]
}
type Result = {
  mode: "local" | "generated"
  generator: string
  method: string
  warnings: string[]
  pairs: Pair[]
}
type Snapshot = { result: Result; items: KnowledgeItem[]; focus: string; question: string }
type Props = {
  catalog: Catalog
  initialIds: string[]
  initialFocus: string
  initialQuestion: string
  minimal?: boolean
  method: string
  generator: string
  refresh: () => Promise<void>
  openVault: () => void
  notify: (s: string) => void
}
const labels = {
  same: "证据相同",
  different: "材料有变化",
  incomparable: "条件不宜直接比较",
  insufficient: "依据不足",
}
const methodName = (method: string) =>
  ({ bm25: "关键词检索", vector: "向量检索", hybrid: "混合检索" })[method] || method
const date = (item: KnowledgeItem) => (item.published ? item.published.slice(0, 10) : "日期未知")
const safeUrl = (value: string) => {
  try {
    const url = new URL(value)
    return (url.protocol === "http:" || url.protocol === "https:") && !url.username && !url.password
      ? url.href.replace(/[<>\s]/g, (c) => encodeURIComponent(c))
      : undefined
  } catch {
    return undefined
  }
}
const escapeMarkdown = (value: string) =>
  value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/[\\`*_{}\[\]()#!|~+\-.]/g, "\\$&")
function citation(e: Evidence, item: KnowledgeItem) {
  return `${item.title} · v${e.revision}${item.kind === "file" ? ` · 第 ${e.page} 页` : ""}${e.number > 1 ? ` · 片段 ${e.number}` : ""}`
}
function markdown(snapshot: Snapshot, demo = false) {
  const { result, items, focus, question } = snapshot
  const byId = new Map(items.map((i) => [i.id, i]))
  const newest = byId.get(focus)!
  const lines = [
    `# ${demo ? "教学模拟 · " : ""}研究对照：${escapeMarkdown(newest.title)}`,
    `新材料：${escapeMarkdown(newest.title)} · v${newest.revision} · ${escapeMarkdown(date(newest))}`,
    question ? `关注的问题：${escapeMarkdown(question)}` : "",
    `方式：${result.mode === "local" ? "本机对照" : `模型解读 · ${escapeMarkdown(result.generator)}`} · ${escapeMarkdown(methodName(result.method))}`,
    ...result.warnings.map((w) => `提示：${escapeMarkdown(w)}`),
  ]
  for (const pair of result.pairs) {
    const base = byId.get(pair.baseline)
    if (!base) continue
    lines.push(
      `\n## 对照：${escapeMarkdown(base.title)} · v${base.revision} · ${escapeMarkdown(date(base))}`,
      `判断：${labels[pair.status]}`,
      `新增或变化：${escapeMarkdown(pair.delta)}`,
      `条件：${escapeMarkdown(pair.conditions)}`,
      `对原判断的影响：${escapeMarkdown(pair.impact)}`,
      `待核实：${escapeMarkdown(pair.check)}`,
    )
    for (const e of pair.evidence) {
      const item = byId.get(e.id)
      if (item)
        lines.push(
          `\n### ${escapeMarkdown(citation(e, item))}`,
          item.source ? `来源：${escapeMarkdown(item.source)}` : "",
          safeUrl(item.url) ? `来源链接：<${safeUrl(item.url)}>` : "",
          escapeMarkdown(e.text),
        )
    }
  }
  return lines.filter(Boolean).join("\n\n") + "\n"
}
export function Compare({
  catalog,
  initialIds,
  initialFocus,
  initialQuestion,
  minimal,
  method,
  generator,
  refresh,
  openVault,
  notify,
}: Props) {
  const [ids, setIds] = useState(initialIds),
    [focus, setFocus] = useState(initialFocus),
    [search, setSearch] = useState(""),
    [question, setQuestion] = useState(initialQuestion)
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("")
  const [demoSnapshot, setDemoSnapshot] = useState<Snapshot | null>(null)
  const [demoError, setDemoError] = useState("")
  const resultRef = useRef<HTMLElement>(null)
  const [draft, setDraft] = useState(false),
    [title, setTitle] = useState(""),
    [text, setText] = useState(""),
    [space, setSpace] = useState("默认空间"),
    [saving, setSaving] = useState(false),
    [sampleBusy, setSampleBusy] = useState(false)
  const seq = useRef(0)
  const selected = ids
    .map((id) => catalog.items.find((i) => i.id === id))
    .filter((i): i is KnowledgeItem => !!i)
  const signature = ids
    .map((id) => {
      const i = catalog.items.find((row) => row.id === id)
      return id + ":" + (i?.revision ?? "missing")
    })
    .join("|")
  const lastSignature = useRef(signature)
  function invalidate() {
    seq.current++
    setDemoSnapshot(null)
    setDemoError("")
    setSnapshot(null)
    setBusy(false)
    setError("")
    setDraft(false)
  }
  useEffect(
    () => () => {
      seq.current++
    },
    [],
  )
  useEffect(() => {
    if (lastSignature.current !== signature) {
      lastSignature.current = signature
      invalidate()
    }
  }, [signature])
  function select(id: string) {
    invalidate()
    setIds((old) => (old.includes(id) ? old.filter((x) => x !== id) : old.length < 4 ? [...old, id] : old))
    if (focus === id) setFocus("")
  }
  function chooseFocus(id: string) {
    invalidate()
    setFocus(id)
  }
  async function run(useModel: boolean) {
    if (!focus || selected.length < 2 || selected.length > 4 || busy) return
    const marker = ++seq.current
    setError("")
    setDemoError("")
    setDemoSnapshot(null)
    setSnapshot(null)
    setBusy(true)
    const items = selected.map((i) => ({ ...i })),
      versions = Object.fromEntries(items.map((i) => [i.id, i.revision]))
    try {
      const result = await request<Result>("knowledge/compare", {
        focus,
        baselines: ids.filter((id) => id !== focus),
        versions,
        question: question.trim(),
        method,
        generator: useModel ? generator : "",
      })
      if (seq.current === marker) setSnapshot({ result, items, focus, question: question.trim() })
    } catch (e) {
      if (seq.current === marker) setError(problem(e))
    } finally {
      if (seq.current === marker) setBusy(false)
    }
  }
  async function demo() {
    if (busy) return
    const marker = ++seq.current
    setDemoError("")
    setDemoSnapshot(null)
    setBusy(true)
    try {
      const data = await request<Snapshot>("knowledge/compare-demo", { method })
      if (seq.current === marker) setDemoSnapshot(data)
    } catch (e) {
      if (seq.current === marker) setDemoError(problem(e))
    } finally {
      if (seq.current === marker) setBusy(false)
    }
  }
  const current = demoSnapshot || snapshot
  useEffect(() => {
    if (current) resultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
  }, [current])
  async function samples() {
    setSampleBusy(true)
    setError("")
    try {
      const r = await request<{ added: number }>("knowledge/samples", {})
      await refresh()
      notify(`已加入 ${r.added} 条示例，请选择对照材料。`)
    } catch (e) {
      setError(problem(e))
    } finally {
      setSampleBusy(false)
    }
  }
  function download() {
    if (!current) return
    const url = URL.createObjectURL(
      new Blob([markdown(current, !!demoSnapshot)], { type: "text/markdown;charset=utf-8" }),
    )
    const a = document.createElement("a")
    a.href = url
    a.download = demoSnapshot ? "拾页-教学模拟对照.md" : "拾页-研究对照.md"
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1500)
  }
  function draftNote() {
    if (!snapshot) return
    setTitle(
      `研究对照：${snapshot.items.find((i) => i.id === snapshot.focus)?.title || "新材料"}`.slice(0, 400),
    )
    setText(markdown(snapshot))
    setSpace("默认空间")
    setError("")
    setDraft(true)
  }
  async function save() {
    if (saving || !title.trim() || !text.trim() || !space.trim()) return
    setSaving(true)
    setError("")
    try {
      await request("knowledge/note", { title: title.trim(), text, space: space.trim(), tags: [] })
      await refresh()
      setDraft(false)
      notify("研究笔记已保存到知识库")
    } catch (e) {
      setError(problem(e))
    } finally {
      setSaving(false)
    }
  }
  const shown = catalog.items.filter((i) =>
    [i.title, i.source, i.space, ...i.tags].join(" ").toLowerCase().includes(search.trim().toLowerCase()),
  )
  const byId = new Map(current?.items.map((i) => [i.id, i]) || [])
  return (
    <div className="min-w-0 space-y-7 text-sm">
      {!demoSnapshot && (
        <>
          <p className="max-w-3xl leading-6 text-neutral-600">
            选择一份新材料和 1–3 份基线，对照其中的证据、条件和待核实的问题。请检查原始来源。
          </p>
          {(!minimal || !catalog.items.length) && (
            <section className="rounded-2xl bg-neutral-50 p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="max-w-2xl">
                  <p className="text-xs font-medium tracking-wide text-neutral-600">教学模拟 · 本机运行</p>
                  <h2 className="mt-2 text-base font-semibold">先试一次研究对照</h2>
                  <p className="mt-2 leading-6 text-neutral-600">
                    同一场抓取任务，真机成功率从 76% 变为 84%，能和仿真里的 96% 直接比吗？
                  </p>
                  <p className="mt-1 text-xs leading-5 text-neutral-500">
                    仅在内存中运行，不调用云端，也不写入知识库。
                  </p>
                </div>
                <Button className="rounded-full" disabled={busy} onClick={() => void demo()}>
                  试用教学示例
                </Button>
              </div>
              {demoError && (
                <p role="alert" className="mt-3 text-red-700">
                  教学示例未能运行：{demoError}
                </p>
              )}
            </section>
          )}
          {!catalog.items.length ? (
            <div className="border-t border-neutral-100 pt-5">
              <p className="leading-6 text-neutral-500">也可以添加自己的材料，再进行研究对照。</p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button
                  variant="outline"
                  className="rounded-full"
                  disabled={sampleBusy}
                  onClick={() => void samples()}
                >
                  导入示例资料
                </Button>
                <Button variant="outline" className="rounded-full" onClick={openVault}>
                  前往知识库
                </Button>
              </div>
            </div>
          ) : (
            <>
              <section
                className={
                  minimal && initialIds.length ? "rounded-2xl border p-4" : "rounded-2xl border p-4 sm:p-6"
                }
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="text-base font-semibold">选择对照范围</h2>
                  <span className="text-xs text-neutral-500">
                    已选 {selected.length} / 4 · 选择一份新材料
                  </span>
                </div>
                <Input
                  className="mt-4"
                  aria-label="搜索对照材料"
                  placeholder="搜索标题、来源、空间或标签"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <div
                  className={
                    "mt-3 divide-y overflow-y-auto rounded-xl border " +
                    (minimal && initialIds.length ? "max-h-48" : "max-h-72")
                  }
                >
                  {shown.map((i) => (
                    <div key={i.id} className="flex min-w-0 items-start gap-3 px-3 py-3">
                      <Checkbox
                        aria-label={"选择对照材料 " + i.title}
                        checked={ids.includes(i.id)}
                        disabled={!ids.includes(i.id) && ids.length >= 4}
                        onCheckedChange={() => select(i.id)}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="font-medium [overflow-wrap:anywhere]">{i.title}</div>
                        <div className="mt-1 text-xs text-neutral-500 [overflow-wrap:anywhere]">
                          {kinds[i.kind]} · {i.space} · v{i.revision} · {i.source || "来源未知"} · {date(i)}
                        </div>
                      </div>
                      {ids.includes(i.id) && (
                        <label className="flex shrink-0 items-center gap-1 text-xs">
                          <input
                            type="radio"
                            name="compare-focus"
                            aria-label={"设为新材料 " + i.title}
                            checked={focus === i.id}
                            onChange={() => chooseFocus(i.id)}
                          />
                          新材料
                        </label>
                      )}
                    </div>
                  ))}
                  {!shown.length && <p className="p-4 text-neutral-500">没有匹配的材料。</p>}
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  {selected.map((i) => (
                    <span
                      key={i.id}
                      className="max-w-full rounded-lg bg-neutral-100 px-3 py-2 text-xs [overflow-wrap:anywhere]"
                    >
                      {focus === i.id ? "新材料" : focus ? "基线" : "待指定"} · {i.title} · v{i.revision} ·{" "}
                      {date(i)}
                    </span>
                  ))}
                </div>
                {!focus && selected.length > 0 && (
                  <p className="mt-3 text-xs text-amber-800">
                    请选择哪一份是新材料，其他已选材料将作为基线。
                  </p>
                )}
                {selected.length !== ids.length && (
                  <p className="mt-3 text-xs text-red-700">部分材料已不可用，请刷新并重新选择。</p>
                )}
              </section>
              <section className="space-y-3">
                <label className="block font-medium" htmlFor="compare-question">
                  关注的问题 <span className="font-normal text-neutral-500">（可选）</span>
                </label>
                <Textarea
                  id="compare-question"
                  aria-label="关注的问题"
                  maxLength={400}
                  placeholder="例如：新研究在哪些实验条件下改变了原有结论？"
                  value={question}
                  onChange={(e) => {
                    invalidate()
                    setQuestion(e.target.value)
                  }}
                />
                <p className="text-xs leading-5 text-neutral-500">
                  本机对照不会调用生成模型。
                  {generator
                    ? `本次使用模型解读会将所选材料的相关片段和问题发送至 ${generator}。`
                    : "如需模型解读，请先在模型与检索中选择生成模型。"}
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    className="rounded-full"
                    disabled={busy || !focus || selected.length < 2 || selected.length !== ids.length}
                    onClick={() => void run(false)}
                  >
                    {busy ? "正在对照…" : "开始本机对照"}
                  </Button>
                  <Button
                    variant="outline"
                    className="rounded-full"
                    disabled={
                      busy || !generator || !focus || selected.length < 2 || selected.length !== ids.length
                    }
                    onClick={() => void run(true)}
                  >
                    本次使用模型解读
                  </Button>
                </div>
              </section>
            </>
          )}
        </>
      )}
      {error && !draft && !demoSnapshot && (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-2 rounded-xl bg-amber-50 p-4 text-amber-900"
        >
          <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{error}</span>
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              invalidate()
              setIds([])
              setFocus("")
              void refresh()
            }}
          >
            刷新资料并重选
          </Button>
        </div>
      )}
      {current && (
        <section ref={resultRef} className="scroll-mt-6 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="mr-auto text-lg font-semibold" role="status">
              {demoSnapshot ? "教学模拟 · 对照结果" : "对照结果"}
            </h2>
            <Button variant="outline" className="rounded-full" onClick={download}>
              导出 Markdown
            </Button>
            {demoSnapshot ? (
              <Button variant="ghost" className="rounded-full" onClick={() => setDemoSnapshot(null)}>
                退出教学示例
              </Button>
            ) : (
              <Button className="rounded-full" onClick={draftNote}>
                保存为研究笔记
              </Button>
            )}
          </div>
          {demoSnapshot && (
            <p className="rounded-xl bg-[#f6f2e9] p-3 leading-6 text-[#72583c]">
              教学模拟 · {current.question} 这些数据仅用于演示，不代表真实研究结果。
            </p>
          )}
          <p className="text-xs text-neutral-500">
            {current.result.mode === "local" ? "本机对照" : `模型解读 · ${current.result.generator}`} ·{" "}
            {methodName(current.result.method)} · 按提交时版本
          </p>
          {current.result.warnings.map((w, i) => (
            <p key={i} className="text-xs text-amber-800">
              {w}
            </p>
          ))}
          {current.result.pairs.map((pair) => {
            const base = byId.get(pair.baseline),
              newest = byId.get(current.focus)
            if (!base || !newest) return null
            return (
              <article
                key={pair.baseline}
                className="min-w-0 rounded-2xl border p-4 sm:p-6 [overflow-wrap:anywhere]"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <h3 className="min-w-0 flex-1 font-semibold">
                    {newest.title} <span className="font-normal text-neutral-400">对照</span> {base.title}
                  </h3>
                  <span
                    className={
                      "rounded-full px-3 py-1 text-xs " +
                      (pair.status === "incomparable"
                        ? "bg-[#f8ecdc] text-[#805322]"
                        : pair.status === "different"
                          ? "bg-[#e7f0e9] text-[#285a3f]"
                          : "bg-[#eff3ed] text-[#405e49]")
                    }
                  >
                    {labels[pair.status]}
                  </span>
                </div>
                <dl className="mt-4 leading-6">
                  <div className="grid gap-1 rounded-xl bg-neutral-50 px-4 py-3 sm:grid-cols-[104px_minmax(0,1fr)] sm:gap-4">
                    <dt className="text-xs font-medium text-neutral-600">新增或变化</dt>
                    <dd className="font-medium text-neutral-900 [white-space:pre-wrap]">{pair.delta}</dd>
                  </div>
                  <div className="grid gap-1 border-b border-neutral-100 px-4 py-2.5 sm:grid-cols-[104px_minmax(0,1fr)] sm:gap-4">
                    <dt className="text-xs text-neutral-500">条件</dt>
                    <dd className="text-neutral-700 [white-space:pre-wrap]">{pair.conditions}</dd>
                  </div>
                  <div className="grid gap-1 border-b border-neutral-100 px-4 py-2.5 sm:grid-cols-[104px_minmax(0,1fr)] sm:gap-4">
                    <dt className="text-xs text-neutral-500">对原判断的影响</dt>
                    <dd className="text-neutral-700 [white-space:pre-wrap]">{pair.impact}</dd>
                  </div>
                  <div className="grid gap-1 px-4 py-2.5 sm:grid-cols-[104px_minmax(0,1fr)] sm:gap-4">
                    <dt className="text-xs text-neutral-500">待核实</dt>
                    <dd className="text-neutral-700 [white-space:pre-wrap]">{pair.check}</dd>
                  </div>
                </dl>
                <div className="mt-5 grid gap-3 sm:grid-cols-2">
                  {[newest, base].map((item, index) => {
                    const evidence = pair.evidence.filter((e) => e.id === item.id)
                    return (
                      <details key={item.id} className="min-w-0 rounded-xl bg-neutral-50 p-4">
                        <summary className="cursor-pointer font-medium">
                          {index === 0 ? "新材料" : "基线"} · 查看片段
                        </summary>
                        <p className="mt-2 text-xs text-neutral-500">
                          {item.title} · v{item.revision} · {item.source || "来源未知"} · {date(item)}
                        </p>
                        {safeUrl(item.url) && (
                          <a
                            className="mt-2 inline-block text-xs underline"
                            href={safeUrl(item.url)}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            打开来源
                          </a>
                        )}
                        {evidence.length ? (
                          evidence.map((e, j) => (
                            <div key={j} className="mt-3">
                              <p className="text-xs text-neutral-500">
                                {item.kind === "file"
                                  ? `第 ${e.page} 页`
                                  : demoSnapshot
                                    ? "教学材料片段"
                                    : "知识库片段"}
                                {e.number > 1 ? ` · 片段 ${e.number}` : ""}
                              </p>
                              <p className="mt-2 whitespace-pre-wrap leading-6">{e.text}</p>
                            </div>
                          ))
                        ) : (
                          <p className="mt-3 text-neutral-500">暂无可引用片段。</p>
                        )}
                      </details>
                    )
                  })}
                </div>
              </article>
            )
          })}
        </section>
      )}
      <Dialog
        open={draft}
        onOpenChange={(v) => {
          if (!saving) setDraft(v)
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>保存为研究笔记</DialogTitle>
            <DialogDescription>编辑草稿并确认后创建独立笔记，不会修改原材料。</DialogDescription>
          </DialogHeader>
          <label className="grid gap-2">
            笔记标题
            <Input
              aria-label="笔记标题"
              maxLength={400}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <SpaceField space={space} setSpace={setSpace} catalog={catalog} />
          <label className="grid gap-2">
            笔记内容
            <Textarea
              aria-label="笔记内容"
              className="min-h-64"
              maxLength={50000}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          {error && (
            <p role="alert" className="text-red-700">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" disabled={saving} onClick={() => setDraft(false)}>
              取消
            </Button>
            <Button
              disabled={saving || !title.trim() || !text.trim() || !space.trim() || text.length > 50000}
              onClick={() => void save()}
            >
              确认保存笔记
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
