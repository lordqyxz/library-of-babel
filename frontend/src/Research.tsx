import { useEffect, useRef, useState } from "react"
import {
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  ChevronDown,
  Download,
  FileText,
  LoaderCircle,
  Paperclip,
  Trash2,
} from "lucide-react"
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
import { Textarea } from "@/components/ui/textarea"
import { cloudName } from "./desk"

export type ResearchProps = {
  generator: string
  method: string
  limit: number
  notify: (text: string) => void
}
type AskProps = ResearchProps & {
  onOpenItem?: (id: string) => void
  knowledgeSources?: Record<string, string>
  body: Record<string, unknown>
  examples: string[]
  initialQuery?: string
  initialGenerate?: boolean
  title: string
}
type Doc = { id: string; name: string; sample: boolean; pages: number; count: number }
type Catalog = { documents: Doc[]; pdf: boolean }
type Source = { id: string; name: string; sample: boolean; page: number; number: number; text: string; url?: string; revision?: number; kind?: "news" | "note" | "file" }
type Hit = { index: number; score: number }
const methods: Record<string, string> = { bm25: "BM25 关键词", vector: "向量检索", hybrid: "混合检索" }
type Result = {
  query: string
  method: string
  total: number
  limit: number
  elapsed: number
  answer: string
  evidenceStatus?: "sufficient" | "insufficient"
  evidenceReason?: string
  mode: "extract" | "generated" | "insufficient"
  generator: string
  scores: Record<string, Hit[]>
  sources: Record<string, Source>
  warnings: string[]
}

async function api<T>(path: string, body?: File | object, signal?: AbortSignal): Promise<T> {
  const headers = new Headers({ "X-Lab": "1" })
  const file = body instanceof File
  if (body && !file) headers.set("Content-Type", "application/json")
  const response = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers,
    signal,
    body: file ? body : body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || "请求失败，请稍后重试。")
  return data
}

function message(error: unknown) {
  return error instanceof Error && !(error instanceof TypeError || error instanceof SyntaxError)
    ? error.message
    : "无法读取数据，请检查本机服务后重试。"
}

function linkOf(source: Source) {
  return /^https?:\/\/[^\s<>]+$/i.test(source.url ?? "") ? source.url : undefined
}

function location(source: Source, summary: boolean, knowledge = false) {
  if (summary) return source.name
  const name = source.name +
    (source.revision && !source.name.endsWith(" · v" + source.revision) ? " · v" + source.revision : "")
  if (knowledge && (source.kind === "news" || source.kind === "note"))
    return name + " · " + (source.kind === "news" ? "报道摘要" : "笔记") +
      (source.number > 1 ? " · 片段 " + source.number : "")
  return (
    name +
    " · 第 " +
    source.page +
    (source.sample ? " 张卡片" : " 页") +
    (source.number > 1 ? " · 片段 " + source.number : "")
  )
}

function score(hit: Hit, method: string) {
  return hit.score.toFixed(method === "hybrid" ? 5 : 3)
}

function isInsufficient(result: Result) {
  return result.evidenceStatus === "insufficient" || result.mode === "insufficient"
}
function insufficientReason(result: Result) {
  return result.evidenceReason?.trim() || (result.mode === "insufficient" ? result.answer?.trim() : "") || "暂无足够证据。"
}

function download(result: Result, label: string, scope: string, summary: boolean, knowledge: boolean, knowledgeSources?: Record<string, string>) {
  const escape = (value: string) =>
    value.replace(/[\\\x60*_{}[\]()#!|~<>]/g, "\\$&").replace(/\r?\n/g, "\n\n")
  const lines = [
    "# " + escape(result.query),
    scope,
    "## " + escape(label),
    ...(isInsufficient(result) ? [escape(insufficientReason(result))] : result.mode === "generated" ? [escape(result.answer)] : []),
    ...result.warnings.map(escape),
    ...(knowledge ? ["摘自知识库材料，摘要与笔记请回到原始来源核实。"] : []),
    isInsufficient(result) ? "## 检索候选（证据不足）" : "## 检索片段",
    methods[result.method] + " · 检索 " + result.total + " 个片段 · 用时 " + result.elapsed + " ms",
  ]
  ;(result.scores[result.method] ?? []).forEach((hit, index) => {
    const source = result.sources[hit.index]
    if (!source) return
    lines.push(
      "### [" + (index + 1) + "] " + escape(location(source, summary, knowledge)) + " · " + score(hit, result.method),
      ...(knowledge && knowledgeSources?.[source.id] ? ["来源：" + escape(knowledgeSources[source.id])] : []),
      escape(source.text),
    )
    if (linkOf(source)) lines.push("<" + linkOf(source) + ">")
  })
  const url = URL.createObjectURL(
    new Blob([lines.join("\n\n") + "\n"], { type: "text/markdown;charset=utf-8" }),
  )
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = "拾页-问答记录.md"
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1500)
}

function Answer({ result, body, onOpenItem, knowledgeSources }: { result: Result; body: AskProps["body"]; onOpenItem?: AskProps["onOpenItem"]; knowledgeSources?: AskProps["knowledgeSources"] }) {
  const [preview, setPreview] = useState<Source | null>(null)
  const [currentRevision, setCurrentRevision] = useState<number | null>(null)
  const [versionError, setVersionError] = useState("")
  const [checkingVersion, setCheckingVersion] = useState(false)
  useEffect(() => {
    if (!preview || !onOpenItem) return
    const controller = new AbortController()
    setCurrentRevision(null)
    setVersionError("")
    setCheckingVersion(true)
    api<{item:{revision:number}}>("knowledge/item?id=" + encodeURIComponent(preview.id), undefined, controller.signal)
      .then(({item}) => setCurrentRevision(item.revision))
      .catch(err => { if (!controller.signal.aborted) setVersionError(message(err)) })
      .finally(() => { if (!controller.signal.aborted) setCheckingVersion(false) })
    return () => controller.abort()
  }, [preview, onOpenItem])
  async function openCurrent() {
    if (!preview || !onOpenItem || checkingVersion || currentRevision === null) return
    setCheckingVersion(true)
    setVersionError("")
    try {
      const {item} = await api<{item:{revision:number}}>("knowledge/item?id=" + encodeURIComponent(preview.id))
      if (item.revision !== currentRevision) {
        setCurrentRevision(item.revision)
        setVersionError("当前版本刚刚发生变化，请确认后再打开。")
      } else {
        setPreview(null)
        onOpenItem(preview.id)
      }
    } catch (err) { setVersionError(message(err)) }
    finally { setCheckingVersion(false) }
  }
  const news = "newsDay" in body
  const summary = news || "cutoff" in body
  const knowledge = body.knowledge === true
  const kind = news ? "新闻摘要" : summary ? "公告摘要" : knowledge ? "知识库" : "原文"
  const scope = news
    ? (body.week
        ? "截至 " + body.newsDay + " 的近 7 天"
        : body.eventId
          ? body.newsDay + " 的报道及已关联的历史对照"
          : "新闻日期 " + body.newsDay) + " · 依据收录的新闻摘要"
    : summary
      ? "截至 " + body.cutoff + " · 依据整理的公告摘要"
      : body.knowledge ? "依据所选知识的本次版本 · 点击引用查看片段" : "依据所选资料"
  const insufficient = isInsufficient(result)
  const label =
    insufficient ? "证据不足" : result.mode === "generated"
      ? "生成回答 · " + result.generator
      : kind + "摘录"
  const hits = result.scores[result.method] ?? []
  const vectorTop = result.scores.vector?.[0]
  const hybridTop = result.scores.hybrid?.[0]
  const validSource = (hit: Hit | undefined): Source | undefined => {
    if (!hit || !Number.isInteger(hit.index) || hit.index < 0) return undefined
    const source = result.sources[hit.index]
    return source && typeof source.id === "string" && source.id.trim() &&
      typeof source.name === "string" && source.name.trim() &&
      typeof source.text === "string" && source.text.trim() ? source : undefined
  }
  const vectorAlternative = knowledge && result.method === "hybrid" && !insufficient &&
    vectorTop && hybridTop && vectorTop.index !== hybridTop.index && validSource(hybridTop)
      ? validSource(vectorTop) : undefined
  const primary = !insufficient && result.mode === "extract" ? validSource(hits[0]) : undefined
  const primaryText = (() => {
    if (!primary || !knowledge || !primary.revision) return primary?.text || ""
    const suffix = " · v" + primary.revision
    if (!primary.name.endsWith(suffix)) return primary.text
    const prefix = primary.name.slice(0, -suffix.length) + "\n"
    return primary.text.startsWith(prefix) ? primary.text.slice(prefix.length) : primary.text
  })()
  const parts = insufficient ? [insufficientReason(result)] : result.mode === "generated" ? result.answer.split(/(\[\d+\])/g) : !primary && result.answer ? [result.answer] : []
  const candidates = hits.map((hit,index)=>({hit,index,source:validSource(hit)}))
    .filter(row=>!!row.source && !(primary && row.index === 0))
  return (
    <section aria-label="问答结果" className="mt-7 min-w-0 text-sm [overflow-wrap:anywhere]">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-semibold">{label}</h3>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => download(result, label, scope, summary, knowledge, knowledgeSources)}
          className="text-neutral-600"
        >
          <Download />
          导出 Markdown
        </Button>
      </div>
      {summary && <p className="mt-1 text-xs text-neutral-500">{scope}</p>}
      <div className="mt-3 whitespace-pre-wrap text-[15px] leading-7 text-neutral-800">
        {primary && <><span>{primaryText}</span><div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <button type="button" aria-label="查看出处 [1]" onClick={()=>setPreview(primary)} className="min-w-0 text-left leading-5 text-neutral-600 hover:underline [overflow-wrap:anywhere]">[1] {location(primary, summary, knowledge)}</button>
          {linkOf(primary) && <a href={linkOf(primary)} target="_blank" rel="noopener noreferrer" aria-label={"打开来源 " + primary.name} className="shrink-0 text-neutral-500 hover:text-neutral-900"><ArrowUpRight size={15}/></a>}
        </div></>}
        {parts.map((part, index) => {
          const citation = (result.mode === "generated" || index > 0) && /^\[(\d+)\]$/.exec(part)
          const hit = citation && hits[Number(citation[1]) - 1]
          if (!hit || !validSource(hit)) return part
          return (
            <button
              key={index}
              type="button"
              onClick={() => setPreview(result.sources[hit.index])}
              aria-label={"查看出处 " + part}
              className="mx-0.5 inline-flex cursor-pointer rounded-md bg-neutral-100 px-1.5 align-middle text-xs leading-5 text-neutral-700 hover:bg-neutral-200"
            >
              {part}
            </button>
          )
        })}
      </div>
      {vectorAlternative && (
        <button type="button" onClick={() => setPreview(vectorAlternative)}
          className="mt-3 flex max-w-full items-baseline gap-1 text-left text-xs leading-5 text-neutral-500 hover:text-neutral-900 hover:underline">
          <span className="shrink-0">向量检索的首位片段不同 ·</span>
          <span className="min-w-0 truncate">{vectorAlternative.name}</span>
        </button>
      )}
      {result.warnings.map((warning, i) => (
        <p key={i} className="mt-2 text-xs leading-5 text-amber-800">
          {warning}
        </p>
      ))}
      <p className="mt-4 text-xs text-neutral-500">{methods[result.method]}</p>
      {candidates.length > 0 && <>
        <h4 className="mt-5 mb-2 font-medium">{insufficient ? "检索候选" : primary ? "其他候选" : "参考片段"}</h4>
        <ol className="divide-y divide-neutral-100">
          {candidates.map(({hit,index,source}) => source && <li key={hit.index} className="flex items-start gap-2 py-2.5">
            <button type="button" onClick={()=>setPreview(source)} className="flex min-w-0 flex-1 cursor-pointer gap-3 text-left hover:underline hover:underline-offset-4">
              <span className="mt-0.5 shrink-0 whitespace-nowrap text-xs tabular-nums text-neutral-500">[{index+1}]</span>
              <span className="min-w-0 line-clamp-2 font-medium">{location(source, summary, knowledge)}</span>
            </button>
            {linkOf(source) && <Button asChild variant="ghost" size="icon-sm"><a href={linkOf(source)} target="_blank" rel="noopener noreferrer" aria-label={"打开来源 " + source.name} title="打开来源"><ArrowUpRight/></a></Button>}
          </li>)}
        </ol>
      </>}
      <details className="group mt-2 border-y border-neutral-200">
        <summary className="flex cursor-pointer list-none items-center justify-between py-3 font-medium">
          对照检索排名
          <ChevronDown className="size-4 transition-transform group-open:rotate-180" />
        </summary>
        <p className="mb-4 text-xs leading-5 text-neutral-500">
          混合检索在向量相似度上为匹配具体词项的片段加分。各列分数不能直接比较。本次显示 {hits.length} 条，共 {result.total} 个片段，检索用时 {result.elapsed} ms。
        </p>
        <div className="grid gap-4 pb-4 sm:grid-cols-3">
          {Object.entries(methods).map(([method, name]) => (
            <div key={method} className="min-w-0">
              <h5 className="mb-1 text-xs font-medium text-neutral-600">
                {name}
                {method === result.method && " · 本次采用"}
              </h5>
              {(result.scores[method] ?? []).map((hit, i) => {
                const source = validSource(hit)
                if (!source) return null
                return (
                  <button
                    key={hit.index}
                    type="button"
                    onClick={() => setPreview(source)}
                    className="flex w-full cursor-pointer items-baseline gap-2 rounded-md py-2 text-left text-xs hover:bg-neutral-50"
                  >
                    <span className="text-neutral-500">{i + 1}</span>
                    <span className="line-clamp-2 flex-1 leading-5">{location(source, summary, knowledge)}</span>
                    <span className="tabular-nums text-neutral-500">{score(hit, method)}</span>
                  </button>
                )
              })}
              {!result.scores[method]?.length && (
                <p className="py-2 text-xs text-neutral-500">
                  {method === "bm25" ? "没有匹配词" : "向量不可用"}
                </p>
              )}
            </div>
          ))}
        </div>
      </details>
      <Dialog
        open={!!preview}
        onOpenChange={(open) => {
          if (!open) setPreview(null)
        }}
      >
        <DialogContent className="max-h-[85dvh] overflow-y-auto rounded-2xl sm:max-w-xl">
          {preview && (
            <>
              <DialogHeader>
                <DialogTitle>{knowledge ? preview.kind === "news" ? "报道摘要" : preview.kind === "note" ? "笔记" : "知识库摘录" : kind}</DialogTitle>
                <DialogDescription className="[overflow-wrap:anywhere]">
                  {location(preview, summary, knowledge)}
                </DialogDescription>
              </DialogHeader>
              {knowledge && <p className="text-xs leading-5 text-neutral-600">
                {knowledgeSources?.[preview.id] && <>来源：{knowledgeSources[preview.id]}。 </>}
                摘自知识库材料，摘要与笔记请回到原始来源核实。
              </p>}
              {onOpenItem && <div className="text-xs leading-5 text-neutral-600" role="status">
                {checkingVersion ? "正在核对当前版本…" : currentRevision !== null && preview.revision !== undefined
                  ? currentRevision !== preview.revision
                    ? `此片段来自提问时的第 ${preview.revision} 版；当前为第 ${currentRevision} 版。打开当前版本后可在历史版本中回看第 ${preview.revision} 版。`
                    : `此片段来自提问时的第 ${preview.revision} 版，与当前版本一致。`
                  : currentRevision !== null ? "无法确认引用版本，请通过历史版本核对。" : null}
                {versionError && <span className="block text-red-700">{versionError}</span>}
              </div>}
              <p className="whitespace-pre-wrap text-sm leading-7 [overflow-wrap:anywhere]">{preview.text}</p>
              <DialogFooter>
                {onOpenItem && <Button className="rounded-full" disabled={checkingVersion || currentRevision === null} onClick={() => void openCurrent()}>打开当前版本</Button>}
                {linkOf(preview) && (
                  <Button asChild variant="outline">
                    <a target="_blank" rel="noopener noreferrer" href={linkOf(preview)}>
                      打开来源
                      <ArrowUpRight />
                    </a>
                  </Button>
                )}
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </section>
  )
}

export function Ask(props: AskProps) {
  // 切换资料或回放日期时销毁旧请求和结果，不自动发送问题。
  return <Question key={JSON.stringify(props.body)} {...props} />
}

function Question({ generator, method, limit, body, examples, title, onOpenItem, knowledgeSources, initialQuery, initialGenerate }: AskProps) {
  const [query, setQuery] = useState(initialQuery || "")
  const [result, setResult] = useState<Result | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const input = useRef<HTMLTextAreaElement>(null)
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])
  const noDocs = Array.isArray(body.keys) && !body.keys.length
  const cloud = cloudName(generator)
  function edit(value: string) {
    setQuery(value)
    setResult(null)
    setError("")
  }
  async function submit(value = query, automatic = false) {
    if (!value.trim() || noDocs || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setResult(null)
    setError("")
    try {
      const response = await api<Result>(
        "query",
        {
          ...body,
          query: value.trim(),
          method,
          limit,
          generator: automatic ? "" : generator,
        },
        controller.signal,
      )
      setResult(response)
    } catch (err) {
      if (!controller.signal.aborted) setError(message(err))
    } finally {
      pending.current = null
      setBusy(false)
    }
  }
  useEffect(() => { if (initialQuery?.trim()) void submit(initialQuery, !initialGenerate) }, [])
  return (
    <section className="min-w-0">
      {title && <h2 className="mb-3 text-base font-semibold">{title}</h2>}
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
        className="rounded-[24px] border border-neutral-200 bg-white p-3 shadow-[0_2px_9px_rgba(0,0,0,.035)] transition-colors focus-within:border-neutral-400"
      >
        <Textarea
          ref={input}
          value={query}
          maxLength={400}
          disabled={busy || noDocs}
          aria-label={title || "输入问题"}
          placeholder={noDocs ? "请先选择资料" : "输入你的问题…"}
          onChange={(event) => edit(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing &&
              event.keyCode !== 229
            ) {
              event.preventDefault()
              void submit()
            }
          }}
          className="max-h-48 min-h-16 resize-none rounded-none border-none px-2 py-1.5 leading-6 shadow-none focus-visible:ring-0 md:text-[15px]"
        />
        <div className="flex items-center gap-2 pl-2">
          <span className="min-w-0 flex-1 text-xs leading-5 text-neutral-500 [overflow-wrap:anywhere]">
            {busy ? (
              "正在检索资料并核对来源…"
            ) : (
              <>
                {methods[method]} · 前 {limit} 条 · {generator || "仅摘录"}
                {cloud && (
                  <span className="block text-amber-800">提交后，问题和命中片段将发送至 {cloud}。</span>
                )}
              </>
            )}
          </span>
          <Button
            type="submit"
            size="icon"
            className="size-9 rounded-full bg-neutral-900 text-white hover:bg-neutral-700 disabled:opacity-35"
            disabled={busy || noDocs || !query.trim()}
            aria-label="提交问题"
          >
            {busy ? (
              <LoaderCircle className="size-4 animate-spin" />
            ) : (
              <ArrowUp className="size-5" strokeWidth={2.4} />
            )}
          </Button>
        </div>
      </form>
      {!busy && !result && !noDocs && (
        <div className="mt-3 flex flex-wrap gap-2">
          {examples.map((example) => (
            <button
              type="button"
              key={example}
              className="cursor-pointer rounded-2xl border border-neutral-200 px-3 py-1.5 text-left text-[13px] text-neutral-600 hover:bg-neutral-50"
              onClick={() => {
                edit(example)
                input.current?.focus()
              }}
            >
              {example}
            </button>
          ))}
        </div>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          {error}
        </p>
      )}
      <div aria-live="polite">{result && <Answer body={body} result={result} onOpenItem={onOpenItem} knowledgeSources={knowledgeSources} />}</div>
    </section>
  )
}

const prompts: Record<string, string> = {
  "demo-0": "文档分块时为什么要保留重叠？",
  "demo-1": "BM25 如何给文档打分？",
  "demo-2": "怎么判断模型是否过拟合？",
}

export function Research(props: ResearchProps) {
  const [docs, setDocs] = useState<Doc[]>([])
  const [keys, setKeys] = useState<string[]>([])
  const [pdf, setPdf] = useState(false)
  const [progress, setProgress] = useState("正在读取资料…")
  const [errors, setErrors] = useState<string[]>([])
  const [removing, setRemoving] = useState<Doc | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const chosen = docs.filter((doc) => keys.includes(doc.id))
  const examples = chosen
    .filter((doc) => doc.sample)
    .map((doc) => prompts[doc.id])
    .filter(Boolean)

  useEffect(() => {
    const controller = new AbortController()
    api<Catalog>("library", undefined, controller.signal)
      .then((data) => {
        setDocs(data.documents)
        setKeys(data.documents.map((doc) => doc.id))
        setPdf(data.pdf)
      })
      .catch((err) => {
        if (!controller.signal.aborted) setErrors([message(err)])
      })
      .finally(() => {
        if (!controller.signal.aborted) setProgress("")
      })
    return () => controller.abort()
  }, [])

  async function upload(files: File[]) {
    const imported: string[] = []
    const failed: string[] = []
    setErrors([])
    for (const [i, file] of files.entries()) {
      setProgress("正在导入 " + (i + 1) + " / " + files.length)
      try {
        if (!file.size || file.size > 10 * 1024 * 1024) throw new Error("请选择非空且不超过 10 MiB 的文件。")
        const response = await api<{ id: string; documents: Doc[] }>(
          "import?name=" + encodeURIComponent(file.name),
          file,
        )
        imported.push(response.id)
        setDocs(response.documents)
      } catch (err) {
        failed.push(file.name + " · " + message(err))
      }
    }
    if (imported.length) {
      setKeys(imported)
      props.notify("已导入并选中 " + imported.length + " 份资料")
    }
    setProgress("")
    setErrors(failed)
  }

  async function remove(doc: Doc) {
    setProgress("正在移除…")
    setErrors([])
    try {
      const response = await api<{ documents: Doc[] }>("remove", { id: doc.id })
      setDocs(response.documents)
      setKeys((previous) => previous.filter((id) => id !== doc.id))
      props.notify("已移除资料")
    } catch (err) {
      setErrors([message(err)])
    } finally {
      setRemoving(null)
      setProgress("")
    }
  }

  return (
    <div className="min-w-0 space-y-8">
      <section>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold">资料库</h2>
          <div className="flex items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              className="text-neutral-600"
              disabled={!docs.length || !!progress}
              onClick={() => setKeys(keys.length === docs.length ? [] : docs.map((doc) => doc.id))}
            >
              {keys.length && keys.length === docs.length ? "取消全选" : "全选"}
            </Button>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              accept={pdf ? ".pdf,.txt,.md" : ".txt,.md"}
              onChange={(event) => {
                const files = Array.from(event.currentTarget.files ?? [])
                event.currentTarget.value = ""
                if (files.length) void upload(files)
              }}
            />
            <Button
              size="sm"
              variant="outline"
              className="rounded-xl shadow-none"
              disabled={!!progress}
              onClick={() => picker.current?.click()}
            >
              <Paperclip />
              导入资料
            </Button>
          </div>
        </div>
        <p className="mb-3 text-xs leading-5 text-neutral-500">
          {pdf ? "PDF、TXT、Markdown" : "TXT、Markdown"} · 单份不超过 10 MiB ·
          导入的资料仅在本次服务运行期间保留，不会自动存入知识库；需要长期保存时请在知识库导入。
        </p>
        <ul className="max-h-72 divide-y divide-neutral-100 overflow-y-auto border-y border-neutral-200">
          {[...docs]
            .sort((a, b) => Number(a.sample) - Number(b.sample))
            .map((doc) => (
              <li key={doc.id} className="flex min-w-0 items-center gap-1">
                <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 py-3 pl-1 text-sm">
                  <Checkbox
                    checked={keys.includes(doc.id)}
                    disabled={!!progress}
                    aria-label={doc.name}
                    onCheckedChange={(checked) =>
                      setKeys((old) => (checked ? [...old, doc.id] : old.filter((id) => id !== doc.id)))
                    }
                  />
                  {doc.sample ? (
                    <BookOpen className="size-4 shrink-0 text-neutral-500" />
                  ) : (
                    <FileText className="size-4 shrink-0 text-neutral-500" />
                  )}
                  <span className="min-w-0 flex-1 truncate" title={doc.name}>
                    {doc.name}
                  </span>
                  <span className="text-xs text-neutral-500">
                    {doc.sample ? "示例" : doc.pages + " 页"} · {doc.count} 片段
                  </span>
                </label>
                {!doc.sample && (
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={"移除 " + doc.name}
                    disabled={!!progress}
                    onClick={() => setRemoving(doc)}
                  >
                    <Trash2 className="size-3.5 text-neutral-500" />
                  </Button>
                )}
              </li>
            ))}
        </ul>
        <p role="status" className="mt-3 text-xs text-neutral-500">
          {progress ||
            "已选 " + chosen.length + " 份资料 · " + chosen.reduce((n, doc) => n + doc.count, 0) + " 个片段"}
        </p>
        {!!errors.length && (
          <p role="alert" className="mt-2 whitespace-pre-wrap text-sm text-red-700 [overflow-wrap:anywhere]">
            {errors.join("\n")}
          </p>
        )}
      </section>
      <Ask {...props} body={{ keys }} examples={examples} title="向所选资料提问" />
      <Dialog
        open={!!removing}
        onOpenChange={(open) => {
          if (!open && !progress) setRemoving(null)
        }}
      >
        <DialogContent className="rounded-2xl">
          <DialogHeader>
            <DialogTitle>移除这份资料？</DialogTitle>
            <DialogDescription className="[overflow-wrap:anywhere]">
              将从资料库移除「{removing?.name}」和缓存的向量。电脑上的原文件会保留。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button disabled={!!progress} variant="outline" onClick={() => setRemoving(null)}>
              取消
            </Button>
            <Button
              disabled={!!progress}
              variant="destructive"
              onClick={() => {
                if (removing) void remove(removing)
              }}
            >
              确认移除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
