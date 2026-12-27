import { useId, useRef, useState, type ReactNode } from "react"
import { LoaderCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { problem, request } from "./desk"

const model = "OpenAI · gpt-6.1-terra"
const headings = [
  ["timeline", "历史脉络"],
  ["concepts", "概念差异"],
  ["frontier", "前沿与适用边界"],
  ["gaps", "证据缺口"],
] as const

type Quote = { page: number | null; excerpt: string; level?: string }
type Source = {
  id: string
  title: string
  url: string
  published: string
  provider: string
  level: string
  sameWork?: string[]
  integrity: {
    status: "retracted" | "mismatch" | "notice" | "matched" | "unknown"
    label: string
    reason: string
    links: string[]
    registeredTitle: string
  }
  quotes: Quote[]
}
type Row = { text: string; refs: string[]; citations?: (Quote & { id: string })[] }
type Study = {
  version: number
  created: string
  model: string
  kernel: string
  sections: Record<(typeof headings)[number][0], Row[]>
  sources: Source[]
  warnings: string[]
  metrics: { calls: number; tools: number; checked?: number; kept?: number; proposed?: number }
}
type Result = { history: Study[] }
type Props = { threadId: string; turnId: string; generator: string; busy: boolean }

const needsReview = (source: Source) => ["retracted", "mismatch", "notice"].includes(source.integrity.status)
const quoteLevel = (source: Source, quote: Quote) =>
  quote.level || (source.level === "全文片段" && !quote.page ? "摘录" : source.level)
const metadata = (source: Source, quotes = source.quotes) => {
  const levels = [...new Set(quotes.map((quote) => quoteLevel(source, quote)))].join("、")
  return [levels || source.level, source.provider, source.published?.slice(0, 10)].filter(Boolean).join(" · ")
}
const webLink = (url: string) => /^https?:\/\//i.test(url)
const localTime = (value: string) => {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" })
}

function Citation({ source, citations, children }: { source: Source; citations?: Row["citations"]; children: ReactNode }) {
  const { integrity } = source
  const matches = citations?.filter((item) => item.id === source.id && item.excerpt.trim())
  const quotes = matches?.length ? matches : source.quotes
  return (
    <Dialog>
      <DialogTrigger asChild>
        <button
          type="button"
          title={source.title}
          className="max-w-full rounded-sm text-left text-xs underline-offset-4 hover:underline"
        >
          {children}
        </button>
      </DialogTrigger>
      <DialogContent className="min-w-0 text-sm leading-6 [overflow-wrap:anywhere] sm:max-w-[680px]">
        <DialogHeader className="pr-5">
          <DialogTitle className="text-base leading-6">{source.id} · {source.title}</DialogTitle>
          <DialogDescription>{metadata(source, quotes)}</DialogDescription>
        </DialogHeader>
        <div className="space-y-1">
          {!!source.sameWork?.length && (
            <p className="text-neutral-600">与 {source.sameWork.join("、")} 来自同一研究，不重复计为独立证据。</p>
          )}
          <p className={needsReview(source) ? "font-medium text-amber-800" : "font-medium"}>{integrity.label}</p>
          {integrity.reason && <p className="text-neutral-600">{integrity.reason}</p>}
          {integrity.registeredTitle && integrity.registeredTitle !== source.title && (
            <p className="text-neutral-600">登记标题 · {integrity.registeredTitle}</p>
          )}
          {integrity.status === "unknown" && !source.level.startsWith("新闻") && <p>缺少可核实的登记信息，不能据此认定论文造假。</p>}
          {integrity.status === "matched" && <p>登记信息相符，论文结论仍需核实。</p>}
          <div className="flex flex-wrap gap-x-4 text-xs underline underline-offset-4">
            {webLink(source.url) && <a href={source.url} target="_blank" rel="noopener noreferrer">打开原始来源</a>}
            {integrity.links.filter(webLink).map((url, i) => (
              <a key={i} href={url} target="_blank" rel="noopener noreferrer">核查依据 {i + 1}</a>
            ))}
          </div>
        </div>
        <div className="max-h-[44dvh] space-y-3 overflow-auto border-t pt-3">
          {quotes.length === 0 && <p className="text-neutral-500">此来源没有保留引文。</p>}
          {quotes.map((quote, i) => (
            <blockquote key={i}>
              <p className="mb-1 text-xs text-neutral-500">
                引文 {i + 1} · {quoteLevel(source, quote)}
                {quote.page != null && quote.page > 0 && " · 第 " + quote.page + " 页"}
              </p>
              <mark className="whitespace-pre-wrap bg-amber-50 text-inherit">{quote.excerpt}</mark>
            </blockquote>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function StudyResult({ study }: { study: Study }) {
  const sources = new Map(study.sources.map((source) => [source.id, source]))
  const risk = study.sources.filter(needsReview)
  const kernel = ({ native: "拾页", pi: "Pi", dsh: "DSH", deep: "Deep Agents" } as Record<string, string>)[study.kernel] || study.kernel
  return (
    <>
      <p className="mt-2 text-xs leading-5 text-neutral-500">
        模型解读 · {study.model} · {kernel}
        {study.metrics.checked != null && <> · 核查 {study.metrics.checked} 份资料</>}
        {study.metrics.kept != null && <> · 保留 {study.metrics.kept} 条判断</>}
      </p>
      {risk.length > 0 && (
        <section className="mt-4 space-y-2 border-l-2 border-amber-300 pl-3 text-amber-900">
          <h4 className="font-medium">优先核查的论文</h4>
          <p className="text-xs leading-5">下列来源未用作判断依据。更正可能只涉及局部内容，请按通知核对。</p>
          {risk.map((source) => (
            <div key={source.id}>
              <Citation source={source}>
                <strong>{source.id} · {source.integrity.label}</strong> · {source.title}
              </Citation>
              {source.integrity.reason && <p className="text-xs leading-5">{source.integrity.reason}</p>}
            </div>
          ))}
        </section>
      )}
      {study.warnings.filter((w) => /未获取可引用|未形成通过|中断|检索上限/.test(w)).map((warning) => (
        <p key={warning} className="mt-2 text-xs leading-5 text-amber-800">{warning}</p>
      ))}
      <details className="mt-3 text-xs leading-5 text-neutral-600">
        <summary className="cursor-pointer">研究范围与限制{study.warnings.length > 0 && `（${study.warnings.length}）`}</summary>
        <p className="mt-2">模型调用 {study.metrics.calls} 次 · 工具调用 {study.metrics.tools} 次</p>
        {study.warnings.map((warning, i) => <p key={i} className="mt-1">{warning}</p>)}
      </details>
      {headings.map(([key, heading]) => (
        <section key={key} className="mt-5">
          <h4 className="font-medium">{heading}</h4>
          {!study.sections[key].length && <p className="mt-1 text-neutral-500">当前资料不足以说明这一点。</p>}
          {study.sections[key].map((row, i) => (
            <p key={i} className="mt-2 leading-7">
              <span className="whitespace-pre-wrap">{row.text}</span>
              {row.refs.map((id) => {
                const source = sources.get(id)
                if (!source) return <span key={id} className="ml-1 text-xs text-neutral-500">{id} 引文不可用</span>
                return (
                  <Citation key={id} source={source} citations={row.citations}>
                    <span className={needsReview(source) ? "mx-1 text-amber-800" : "mx-1 text-neutral-600"}>
                      [{id}{needsReview(source) && " · " + source.integrity.label}]
                    </span>
                  </Citation>
                )
              })}
            </p>
          ))}
        </section>
      ))}
      <details className="mt-5 border-t border-neutral-100 pt-3 text-xs text-neutral-600">
        <summary>来源与核查依据（{study.sources.length}）</summary>
        <p className="my-2 leading-5">登记信息相符不代表结论可靠，未查到记录也不能据此认定造假。</p>
        {study.sources.map((source) => (
          <div key={source.id} className="mt-3">
            <Citation source={source}>
              <span className="leading-5 text-neutral-800">{source.id} · {source.title}</span>
            </Citation>
            <p className="mt-1">
              {metadata(source)} · <span className={needsReview(source) ? "text-amber-800" : ""}>{source.integrity.label}</span>
            </p>
          </div>
        ))}
      </details>
    </>
  )
}

// Returning to a conversation while the request is running should rejoin it, not submit it again.
const running = new Map<string, Promise<Result>>()

export function DomainStudy({ threadId, turnId, generator, busy }: Props) {
  const panelId = useId()
  const [open, setOpen] = useState(false)
  const [history, setHistory] = useState<Study[] | null>(null)
  const [version, setVersion] = useState<number>()
  const [pending, setPending] = useState<"load" | "run" | null>(null)
  const [error, setError] = useState("")
  const lock = useRef(false)
  const study = history?.find((item) => item.version === version)
  const canRun = generator === model && !busy && !pending && !error && history !== null

  async function update(start = false) {
    if (lock.current) return
    const key = new URLSearchParams({ threadId, turnId }).toString()
    let task = running.get(key)
    if (start && !task) {
      if (!canRun || !history) return
      if (!window.confirm(
        "仅将本轮问题、公开检索词和所引资料的必要片段发送给拾页中选定的 " + model + "，最多调用模型 14 次。\n\n" +
        "将用公开检索词和文献标识查询外部索引、论文正文与公开新闻。结果与引文保存在本机，不会自动确认结论。继续吗？",
      )) return
      task = request<Result>("knowledge/synthesis", {
        threadId, turnId, expectedVersion: history.length, generator, cloudConfirmed: true,
      }).finally(() => running.delete(key))
      running.set(key, task)
    }
    lock.current = true
    setPending(task ? "run" : "load")
    setError("")
    try {
      const result = await (task ?? request<Result>("knowledge/synthesis?" + key))
      setHistory(result.history)
      setVersion(result.history.at(-1)?.version)
    } catch (e) {
      setError((task ? "未能确认研究结果，请先刷新本机记录。" : "读取本机记录失败。") + problem(e))
    } finally {
      lock.current = false
      setPending(null)
    }
  }

  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="ml-4 mt-3 px-0 text-xs text-neutral-500"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => {
          setOpen(!open)
          if (!open) void update()
        }}
      >
        {open ? "收起领域研究" : pending === "run" ? "领域研究 · 进行中" : "领域研究"}
      </Button>
      {open && (
        <section id={panelId} aria-label="领域研究" className="mt-2 min-w-0 border-t pt-3 text-sm [overflow-wrap:anywhere]">
          {pending && (
            <p role="status" className="flex items-center gap-2 text-xs text-neutral-500">
              <LoaderCircle className="size-4 animate-spin" />
              {pending === "run" ? "正在研究，可能需要几分钟。收起后仍会继续。" : "正在读取本机记录…"}
            </p>
          )}
          {error && (
            <div role="alert" className="text-sm text-red-700">
              {error}
              <Button variant="ghost" size="sm" onClick={() => void update()}>刷新本机记录</Button>
            </div>
          )}
          {history && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                {study ? (
                  <select
                    aria-label="领域研究版本"
                    value={version}
                    className="max-w-full rounded-md border bg-white px-2 py-1.5 text-xs"
                    onChange={(e) => setVersion(Number(e.target.value))}
                  >
                    {[...history].reverse().map((item) => (
                      <option key={item.version} value={item.version}>
                        第 {item.version} 版 · {localTime(item.created)}
                      </option>
                    ))}
                  </select>
                ) : (
                  <p className="text-neutral-600">围绕本轮问题梳理研究沿革、概念差异和前沿边界，核查论文风险。</p>
                )}
                <Button size="sm" variant="outline" disabled={!canRun} onClick={() => void update(true)}>
                  {study ? "生成新版 · 联网" : "开始领域研究 · 联网"}
                </Button>
              </div>
              {generator !== model && (
                <p className="mt-2 text-xs text-neutral-500">可查看本机历史。要发起新研究，请先在设置中选择 {model}。</p>
              )}
              {study && <StudyResult key={study.version} study={study} />}
            </>
          )}
        </section>
      )}
    </>
  )
}
