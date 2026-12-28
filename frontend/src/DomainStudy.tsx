import { useId, useRef, useState, type ReactNode } from "react"
import { LoaderCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { problem, request } from "./desk"

export const model = "OpenAI · gpt-6.1-terra"
const headings = [
  ["timeline", "历史脉络"],
  ["concepts", "概念差异"],
  ["frontier", "前沿与适用边界"],
  ["gaps", "证据缺口"],
] as const

type Quote = { page: number | null; excerpt: string; level?: string; context?: string; anchor?: string }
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
export type Study = {
  version: number
  created: string
  model: string
  kernel: string
  comparison?: "checked" | "noBaseline" | "uncertain" | null
  comparisonOverlap?: "all" | "some"
  comparedVersion?: number
  availableBaseline?: number
  sections: Record<(typeof headings)[number][0], Row[]> & { answer?: Row[]; next?: Row[]; change?: Row[] }
  sources: Source[]
  warnings: string[]
  metrics: { calls: number; tools: number; checked?: number; kept?: number; proposed?: number }
}
type Result = { history: Study[] }
type Props = { threadId: string; turnId: string; generator: string; busy: boolean }

export function comparisonConsent(latest: Study) {
  return latest.availableBaseline
    ? "第 " + latest.availableBaseline + " 版的主要回答（第 " + latest.version + " 版未形成可核验的短答）"
    : "第 " + latest.version + " 版可核验的主要回答（如有）"
}

export const comparedStudy = (history: Study[], current: Study) =>
  history.find((item) => item.version === (current.comparedVersion ?? current.version - 1))

const needsReview = (source: Source) => ["retracted", "mismatch", "notice"].includes(source.integrity.status)
const quoteLevel = (source: Source, quote: Quote) =>
  quote.level || (source.level === "全文片段" && !quote.page ? "摘录" : source.level)
const metadata = (source: Source, quotes = source.quotes) => {
  const levels = [...new Set(quotes.map((quote) => quoteLevel(source, quote)))].join("、")
  return [levels || source.level, source.provider, source.published?.slice(0, 10)].filter(Boolean).join(" · ")
}
const webLink = (url: string) => /^https?:\/\//i.test(url)
const versionedPaper = (source: Source) => {
  try {
    const url = new URL(source.url)
    if (url.protocol !== "https:" || url.username || url.password || url.port || url.search || url.hash)
      return null
    const match =
      url.hostname === "arxiv.org"
        ? url.pathname.match(/^\/abs\/(\d{4}\.\d{4,5}v[1-9]\d*)$/i)
        : url.hostname === "doi.org"
          ? url.pathname.match(/^\/10\.48550\/arXiv\.(\d{4}\.\d{4,5}v[1-9]\d*)$/i)
          : null
    return match?.[1] ?? null
  } catch {
    return null
  }
}
const locate = (source: Source, quote: Quote) => {
  const id = versionedPaper(source)
  if (!id) return null
  if (
    quoteLevel(source, quote) === "全文片段" &&
    quote.page &&
    Number.isSafeInteger(quote.page) &&
    quote.page > 0
  ) {
    return {
      href: "https://arxiv.org/pdf/" + id + "#page=" + quote.page,
      label: "打开 PDF 第 " + quote.page + " 页",
    }
  }
  if (
    quoteLevel(source, quote) === "网页正文" &&
    quote.anchor &&
    /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(quote.anchor)
  ) {
    return { href: "https://arxiv.org/html/" + id + "#" + quote.anchor, label: "跳到网页原文" }
  }
  return null
}

function locationLabel(source: Source, citations: Row["citations"]) {
  const quotes = citations?.filter((item) => item.id === source.id)
  if (!quotes?.length) return "来源"
  const levels = [...new Set(quotes.map((q) => quoteLevel(source, q)))]
  if (levels.length === 1 && levels[0] === "全文片段") {
    const pages = [...new Set(quotes.map((q) => q.page).filter((page) => page && page > 0))]
    if (pages.length > 0 && pages.length <= 2) return "第 " + pages.join("、") + " 页"
    return "正文"
  }
  return levels.map((level) => (level === "网页正文" ? "正文" : level)).join("、")
}

const localTime = (value: string) => {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" })
}

function Citation({
  source,
  citations,
  children,
}: {
  source: Source
  citations?: Row["citations"]
  children: ReactNode
}) {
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
          <DialogTitle className="text-base leading-6">
            {source.id} · {source.title}
          </DialogTitle>
          <DialogDescription>{metadata(source, quotes)}</DialogDescription>
        </DialogHeader>
        <div className="space-y-1">
          {!!source.sameWork?.length && (
            <p className="text-neutral-600">
              与 {source.sameWork.join("、")} 来自同一研究，不重复计为独立证据。
            </p>
          )}
          <p className={needsReview(source) ? "font-medium text-amber-800" : "font-medium"}>
            {integrity.label}
          </p>
          {integrity.reason && <p className="text-neutral-600">{integrity.reason}</p>}
          {integrity.registeredTitle && integrity.registeredTitle !== source.title && (
            <p className="text-neutral-600">登记标题 · {integrity.registeredTitle}</p>
          )}
          {integrity.status === "unknown" && !source.level.startsWith("新闻") && (
            <p>缺少可核实的登记信息，不能据此认定论文造假。</p>
          )}
          {integrity.status === "matched" && !integrity.reason && <p>登记信息相符，论文结论仍需核实。</p>}
          <div className="flex flex-wrap gap-x-4 text-xs underline underline-offset-4">
            {webLink(source.url) && (
              <a href={source.url} target="_blank" rel="noopener noreferrer">
                打开原始来源
              </a>
            )}
            {integrity.links.filter(webLink).map((url, i) => (
              <a key={i} href={url} target="_blank" rel="noopener noreferrer">
                核查依据 {i + 1}
              </a>
            ))}
          </div>
        </div>
        <div className="max-h-[44dvh] space-y-3 overflow-auto border-t pt-3">
          {quotes.length === 0 && <p className="text-neutral-500">此来源没有保留引文。</p>}
          {quotes.map((quote, i) => {
            const target = locate(source, quote)
            return (
              <blockquote key={i}>
                <p className="mb-1 text-xs text-neutral-500">
                  引文 {i + 1} · {quoteLevel(source, quote)}
                  {quote.page != null && quote.page > 0 && " · 第 " + quote.page + " 页"}
                </p>
                <mark className="whitespace-pre-wrap bg-amber-50 text-inherit">{quote.excerpt}</mark>
                {target && (
                  <p className="mt-1">
                    <a
                      className="text-xs underline underline-offset-4"
                      href={target.href}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {target.label}
                    </a>
                  </p>
                )}
                {quote.context && quote.context !== quote.excerpt && quote.context.includes(quote.excerpt) && (
                  <details className="mt-1 text-neutral-600">
                    <summary className="cursor-pointer text-xs leading-6">查看引文前后文</summary>
                    <p className="mt-1 border-l-2 border-neutral-200 pl-3 leading-6">{quote.context}</p>
                  </details>
                )}
              </blockquote>
            )
          })}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function abstractRate(row: Row, sources: Map<string, Source>) {
  if (!/(?:\d\s*[%％]|百分之)/.test(row.text) || !row.citations?.length) return false
  return row.citations.every((quote) => {
    const source = sources.get(quote.id)
    return source && ["摘要", "新闻摘要"].includes(quoteLevel(source, quote))
  })
}

function StudyRows({ rows, study }: { rows: Row[]; study: Study }) {
  const sources = new Map(study.sources.map((source) => [source.id, source]))
  return (
    <>
      {rows.map((row, i) => (
        <p key={i} className="mt-1.5 text-[15px] leading-7 text-neutral-800">
          <span className="whitespace-pre-wrap">{row.text}</span>
          {row.refs.map((id) => {
            const source = sources.get(id)
            return source ? (
              <Citation key={id} source={source} citations={row.citations}>
                <span
                  className={
                    needsReview(source)
                      ? "mx-1 text-amber-800"
                      : "mx-0.5 rounded bg-neutral-100 px-1.5 py-0.5 font-medium text-neutral-600 hover:bg-neutral-200"
                  }
                >
                  [{id}
                  {needsReview(source) && " · " + source.integrity.label}]{" "}
                  {locationLabel(source, row.citations)}
                </span>
              </Citation>
            ) : (
              <span key={id} className="ml-1 text-xs text-neutral-500">
                {id} 引文不可用
              </span>
            )
          })}
          {abstractRate(row, sources) && (
            <span className="ml-1 text-xs text-neutral-600">请在原文核对样本量和分母。</span>
          )}
        </p>
      ))}
    </>
  )
}

function highlights(study: Study) {
  const sections = study.sections
  const answer = (sections.answer || []).slice(0, 1)
  const used = new Set(answer.map((row) => row.text))
  const take = (rows: Row[]) => {
    const row = rows.find((item) => !used.has(item.text))
    if (row) used.add(row.text)
    return row ? [row] : []
  }
  const concepts = take(sections.concepts || [])
  // A contrast may be two independently verified statements. Hiding the
  // second half can distort the example even when each citation is right.
  if (concepts.length && (!answer.length || !sections.frontier?.length)) {
    const pair = (sections.concepts || []).find((row) => !used.has(row.text))
    if (pair && pair.text.length + concepts[0].text.length <= 240) concepts.push(...take([pair]))
  }
  // Give limitations of the cited experiment priority over adjacent research.
  // Keep any displaced findings in the expandable full result.
  const touchesAnswer = (row: Row) => row.refs.some((id) => answer[0]?.refs.includes(id))
  const frontier = sections.frontier || []
  const conditions = take([
    ...frontier.filter(touchesAnswer),
    ...(sections.next?.length ? (sections.gaps || []).filter(touchesAnswer) : []),
    ...frontier,
  ])
  // If there is room, keep a second short condition backed by the answer's
  // own sources on screen. Readers shouldn't have to hunt for its denominator.
  if (answer.length && !concepts.length && !sections.change?.length && conditions.length) {
    const related = frontier.filter(
      (row) =>
        row.text.length + conditions[0].text.length <= 180 &&
        row.refs.some((id) => answer[0].refs.includes(id) && !conditions[0].refs.includes(id)),
    )
    conditions.push(...take(related))
  }
  const next = take(sections.next?.length ? sections.next : sections.gaps || [])
  return { answer, concepts, conditions, next }
}

function scopeNote(study: Study, previous: Study, label: string) {
  const levels = (version: Study) =>
    version.sources
      .filter((source) => source.id.startsWith("S") && !needsReview(source))
      .flatMap((source) => source.quotes.map((q) => quoteLevel(source, q)))
  const abstracts = (values: string[]) =>
    values.length > 0 && values.every((v) => v === "摘要" || v === "新闻摘要")
  const hasPaper = (values: string[]) => values.some((v) => v === "全文片段" || v === "网页正文")
  const before = levels(previous),
    now = levels(study)
  if (abstracts(before) && hasPaper(now)) return label + "的外部引文只有摘要，本轮引用了论文正文。"
  if (hasPaper(before) && abstracts(now)) return "本轮只有外部摘要，不能据此推翻" + label + "的正文依据。"
  return ""
}

export function StudyResult({ study, previous }: { study: Study; previous?: Study }) {
  const risk = study.sources.filter(needsReview)
  const kernel =
    ({ native: "拾页", pi: "Pi", dsh: "DSH", deep: "Deep Agents" } as Record<string, string>)[study.kernel] ||
    study.kernel
  const current = highlights(study)
  const displayed = new Set(
    [...current.answer, ...current.concepts, ...current.conditions, ...current.next].map((row) => row.text),
  )
  const prior = previous && highlights(previous)
  const reference = study.comparedVersion ? "第 " + study.comparedVersion + " 版" : "上一版"
  const shortReference = study.comparedVersion ? reference : "上版"
  const includePrior =
    study.comparison === "uncertain" && !study.sections.change?.length && !!prior?.answer.length
  const showPrior = !current.answer.length && includePrior
  const priorBlock = includePrior && previous && prior && (
    <section className="mt-4 border-l-2 border-neutral-200 pl-4" aria-label={shortReference + "回答"}>
      <h4 className="font-semibold">
        第 {previous.version} 版的回答 ·{" "}
        {showPrior
          ? "本轮未核实"
          : study.comparedVersion
            ? (previous.version + 2 === study.version ? "第 " + (study.version - 1) + " 版" : "中间各版") +
              "没有短答"
            : "本轮尚未确定变化"}
      </h4>
      <StudyRows rows={prior.answer} study={previous} />
    </section>
  )
  const remaining = [
    ["补充回答", study.sections.answer || []],
    ...headings.map(([key, heading]) => [heading, study.sections[key] || []] as const),
    ["更多核查问题", study.sections.next || []],
  ] as const
  const hasRemaining = remaining.some(([, rows]) => rows.some((row) => !displayed.has(row.text)))
  return (
    <>
      {showPrior ? (
        priorBlock
      ) : (
        <section className="mt-5" aria-label="主要回答">
          <h4 className="font-semibold">主要回答</h4>
          {current.answer.length ? (
            <StudyRows rows={current.answer} study={study} />
          ) : (
            <p className="mt-2 text-neutral-500">
              {study.sections.answer === undefined
                ? "旧版未单列直接回答，下方保留了当时的研究内容。"
                : previous?.sections.answer?.length
                  ? "本轮还不足以直接回答。" + reference + "的回答尚未重新证实，可展开下方对照。"
                  : "现有资料还不足以直接回答这个问题。"}
            </p>
          )}
        </section>
      )}
      {!!current.answer.length && prior?.answer[0]?.text !== current.answer[0].text && priorBlock}
      {current.concepts.length > 0 && (
        <section className="mt-4">
          <h4 className="font-semibold">{showPrior ? "本轮查到的例子与解释" : "怎么理解"}</h4>
          <StudyRows rows={current.concepts} study={study} />
        </section>
      )}
      {previous && !!study.sections.change?.length && (
        <section className="mt-4">
          <h4 className="font-semibold">{shortReference}判断有何变化</h4>
          <StudyRows rows={study.sections.change} study={study} />
          {study.comparisonOverlap && (
            <p className="mt-1 text-xs leading-5 text-neutral-600">
              {study.comparisonOverlap === "all"
                ? "这条对照沿用" + shortReference + "引用的研究，未增加独立验证。"
                : "这条对照的部分依据来自" + shortReference + "已引用的研究。"}
            </p>
          )}
        </section>
      )}
      {previous && !study.sections.change?.length && study.comparison && (
        <p className="mt-4 text-sm leading-6 text-neutral-600">
          {study.comparison === "noBaseline"
            ? "上一版缺少可核验的直接回答，本次没有判断它是否改变。"
            : (scopeNote(study, previous, reference) || "可以展开对照查看两版引文。") +
              "目前还不能判断是否需要修改" +
              reference +
              "。"}
        </p>
      )}
      {current.conditions.length > 0 && (
        <section className="mt-4">
          <h4 className="font-semibold">适用条件与限制</h4>
          <StudyRows rows={current.conditions} study={study} />
        </section>
      )}
      {current.next.length > 0 && (
        <section className="mt-4">
          <h4 className="font-semibold">{study.sections.next?.length ? "下一步核查" : "还有哪些未知"}</h4>
          <StudyRows rows={current.next} study={study} />
        </section>
      )}
      {risk.length > 0 && (
        <section className="mt-4 space-y-2 border-l-2 border-amber-300 pl-3 text-amber-900">
          <h4 className="font-medium">优先核查的论文</h4>
          <p className="text-xs leading-5">下列来源未用作判断依据。更正可能只涉及局部内容，请按通知核对。</p>
          {risk.map((source) => (
            <div key={source.id}>
              <Citation source={source}>
                <strong>
                  {source.id} · {source.integrity.label}
                </strong>{" "}
                · {source.title}
              </Citation>
              {source.integrity.reason && <p className="text-xs leading-5">{source.integrity.reason}</p>}
            </div>
          ))}
        </section>
      )}
      {study.warnings
        .filter((w) => /未获取可引用|未形成通过|中断|检索上限|外部依据仅有摘要|停止发起新检索/.test(w))
        .map((warning) => (
          <p key={warning} className="mt-2 text-xs leading-5 text-amber-800">
            {warning}
          </p>
        ))}
      {previous && prior && (
        <details className="mt-5 border-t pt-3">
          <summary className="cursor-pointer font-medium">
            {study.comparedVersion
              ? "对照" + reference + "的回答"
              : "对照上一版（第 " + previous.version + " 版）"}
          </summary>
          <p className="mt-2 text-xs text-neutral-500">两版的引文编号各自独立。请结合原文核对变化。</p>
          <div className="mt-3 grid min-w-0 gap-4 md:grid-cols-2">
            {(
              [
                [previous, prior],
                [study, current],
              ] as const
            ).map(([item, content]) => (
              <section
                key={item.version}
                className="min-w-0 [overflow-wrap:anywhere]"
                aria-label={`第 ${item.version} 版`}
              >
                <h4 className="font-medium">第 {item.version} 版</h4>
                <p className="mt-2 text-xs text-neutral-500">主要回答</p>
                {content.answer.length ? (
                  <StudyRows rows={content.answer} study={item} />
                ) : (
                  <p className="mt-2 text-neutral-500">尚未得到直接回答。</p>
                )}
                {!content.answer.length && content.concepts.length > 0 && (
                  <>
                    <p className="mt-2 text-xs text-neutral-500">概念线索</p>
                    <StudyRows rows={content.concepts} study={item} />
                  </>
                )}
                {content.conditions.length > 0 && (
                  <>
                    <p className="mt-2 text-xs text-neutral-500">适用条件与限制</p>
                    <StudyRows rows={content.conditions} study={item} />
                  </>
                )}
              </section>
            ))}
          </div>
        </details>
      )}
      {hasRemaining && (
        <details className="mt-5 border-t pt-3">
          <summary className="cursor-pointer font-medium">展开完整研究脉络</summary>
          {remaining.map(([heading, allRows]) => {
            const rows = allRows.filter((row) => !displayed.has(row.text))
            return (
              rows.length > 0 && (
                <section key={heading} className="mt-4">
                  <h4 className="font-medium">{heading}</h4>
                  <StudyRows rows={rows} study={study} />
                </section>
              )
            )
          })}
        </details>
      )}
      <details className="mt-4 text-xs leading-5 text-neutral-600">
        <summary className="cursor-pointer">
          研究范围与限制{study.warnings.length > 0 && `（${study.warnings.length}）`}
        </summary>
        <p className="mt-2">
          模型解读 · {study.model} · {kernel} · 模型调用 {study.metrics.calls} 次 · 工具调用{" "}
          {study.metrics.tools} 次
        </p>
        {study.warnings.map((warning, i) => (
          <p key={i} className="mt-1">
            {warning}
          </p>
        ))}
      </details>
      <details className="mt-5 border-t border-neutral-100 pt-3 text-xs text-neutral-600">
        <summary>来源与核查依据（{study.sources.length}）</summary>
        <p className="my-2 leading-5">登记信息相符不代表结论可靠，未查到记录也不能据此认定造假。</p>
        {study.sources.map((source) => (
          <div key={source.id} className="mt-3">
            <Citation source={source}>
              <span className="leading-5 text-neutral-800">
                {source.id} · {source.title}
              </span>
            </Citation>
            <p className="mt-1">
              {metadata(source)} ·{" "}
              <span className={needsReview(source) ? "text-amber-800" : ""}>{source.integrity.label}</span>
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
  const latest = history?.at(-1)
  const viewingEarlier = study && study.version !== latest?.version
  const canRun = !viewingEarlier && generator === model && !busy && !pending && !error && history !== null

  async function update(start = false) {
    if (lock.current) return
    const key = new URLSearchParams({ threadId, turnId }).toString()
    let task = running.get(key)
    if (start && !task) {
      if (!canRun || !history) return
      if (
        !window.confirm(
          "仅将本轮问题、公开检索词和所引资料的必要片段" +
            (latest ? "，以及" + comparisonConsent(latest) + "作为对照，" : "") +
            "发送给拾页中选定的 " +
            model +
            "，最多调用模型 14 次。\n\n" +
            "将用公开检索词和文献标识查询外部索引、论文正文与公开新闻。结果与引文保存在本机，不会自动确认结论。继续吗？",
        )
      )
        return
      task = request<Result>("knowledge/synthesis", {
        threadId,
        turnId,
        expectedVersion: history.length,
        ...(latest?.availableBaseline ? { compareVersion: latest.availableBaseline } : {}),
        generator,
        cloudConfirmed: true,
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
        <section
          id={panelId}
          aria-label="领域研究"
          className="mt-2 min-w-0 border-t pt-3 text-sm [overflow-wrap:anywhere]"
        >
          {pending && (
            <p role="status" className="flex items-center gap-2 text-xs text-neutral-500">
              <LoaderCircle className="size-4 animate-spin" />
              {pending === "run" ? "正在研究，可能需要几分钟。收起后仍会继续。" : "正在读取本机记录…"}
            </p>
          )}
          {error && (
            <div role="alert" className="text-sm text-red-700">
              {error}
              <Button variant="ghost" size="sm" onClick={() => void update()}>
                刷新本机记录
              </Button>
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
                  <p className="text-neutral-600">
                    围绕本轮问题梳理研究沿革、概念差异和前沿边界，核查论文风险。
                  </p>
                )}
                {viewingEarlier ? (
                  <Button size="sm" variant="ghost" onClick={() => setVersion(latest?.version)}>
                    回到最新版本
                  </Button>
                ) : (
                  <Button size="sm" variant="outline" disabled={!canRun} onClick={() => void update(true)}>
                    {study ? "生成新版 · 联网" : "开始领域研究 · 联网"}
                  </Button>
                )}
              </div>
              {generator !== model && (
                <p className="mt-2 text-xs text-neutral-500">
                  可查看本机历史。要发起新研究，请先在设置中选择 {model}。
                </p>
              )}
              {study && (
                <StudyResult key={study.version} study={study} previous={comparedStudy(history, study)} />
              )}
            </>
          )}
        </section>
      )}
    </>
  )
}
