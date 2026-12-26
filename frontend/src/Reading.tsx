import { useState } from "react"
import {
  ArrowDownToLine,
  ArrowUpRight,
  Bookmark,
  Check,
  Copy,
  ExternalLink,
  FileText,
  LoaderCircle,
  Plus,
  Sparkles,
  Trash2,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet"
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog"
import { Ask, type ResearchProps } from "./Research"
import { cloudName, dateText, download, fields, problem, request, times, type Desk, type Item, type Story } from "./desk"

type Insight = { summary: string; delta: string; proof: string; limitations: string; refs: Item[] }
type Intro = { intro: string; refs: Item[] }
export type CheckResult = {
  ok: boolean
  log: string[]
  query?: string
  url?: string
  source?: string
  kind?: string
  paragraphs?: { number: number; score: number; text: string }[]
}

function Verify({ story, method, automatic }: { story: Story; method: string; automatic?: CheckResult }) {
  const [query, setQuery] = useState(""),
    [busy, setBusy] = useState(false),
    [manual, setResult] = useState<CheckResult>(),
    [error, setError] = useState("")
  const result = manual || (!busy && !error ? automatic : undefined)
  return (
    <div className="mt-6 border-y py-5">
      <h3 className="font-semibold">核查原文</h3>
      <p className="my-2 text-sm leading-6 text-neutral-500">
        独立浏览器只读访问公开来源，最多尝试两篇。自动检索实验条件，也可以指定一个问题。正文仅在本次核查中使用。
      </p>
      <form
        className="mt-3 flex flex-wrap gap-2"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError("")
          setResult(undefined)
          try {
            setResult(
              await request<CheckResult>("investigate", {
                id: story.id,
                day: story.published.slice(0, 10),
                query,
                method,
              }),
            )
          } catch (err) {
            setError(problem(err))
          } finally {
            setBusy(false)
          }
        }}
      >
        <Input
          className="min-w-36 flex-1 rounded-xl shadow-none"
          placeholder="例如，真机测试了多少次？"
          aria-label="原文核查问题"
          maxLength={400}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          disabled={busy}
        />
        <Button variant="outline" className="rounded-full" disabled={busy}>
          {busy ? <LoaderCircle className="animate-spin" /> : <FileText />}
          {busy ? "正在读取和检索" : "浏览并核查"}
        </Button>
      </form>
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          {error}
        </p>
      )}
      {result && (
        <div className="mt-4 text-sm">
          {!manual && <p className="mb-2 font-medium">本次刷新自动核查记录</p>}
          <ol className="list-inside list-decimal space-y-1 text-[13px] leading-6 text-neutral-500">
            {result.log.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
          {result.ok && (
            <>
              <a
                className="my-3 inline-flex items-center gap-1 font-medium underline underline-offset-4"
                href={result.url}
                target="_blank"
                rel="noreferrer"
              >
                {result.source} · {result.kind}
                <ArrowUpRight size={15} />
              </a>
              <p className="mb-3 text-xs text-muted-foreground">检索词　{result.query}</p>
              {result.paragraphs?.map((p) => (
                <details key={p.number} className="mb-2 rounded-xl bg-neutral-50 p-3">
                  <summary className="font-medium">
                    片段 {p.number}　相关分 {p.score.toFixed(4)}
                  </summary>
                  <p className="mt-2 leading-6 whitespace-pre-wrap text-neutral-700">{p.text}</p>
                </details>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  )
}
export function SourceLink({ article: a, index }: { article: Item; index?: number }) {
  const info = (
    <>
      <div className="flex items-center justify-between gap-2 text-xs text-neutral-500">
        <span>
          {index ? "[" + index + "] " : ""}
          {a.source}　{a.published.slice(0, 10)}
        </span>
        {a.url && <ArrowUpRight size={16} />}
      </div>
      <div className="mt-1 text-[14px] leading-6">{a.title}</div>
    </>
  )
  const css = "block border-b py-3.5 text-left last:border-0"
  return a.url ? (
    <a
      className={css + " hover:underline underline-offset-4"}
      href={a.url}
      target="_blank"
      rel="noopener noreferrer"
    >
      {info}
    </a>
  ) : (
    <div className={css}>{info}</div>
  )
}
export function SaveButton({ saved, onClick }: { saved: boolean; onClick: () => void }) {
  return (
    <Button
      variant="ghost"
      size="icon"
      className="rounded-full"
      title={saved ? "取消收藏" : "收藏"}
      aria-label={saved ? "取消收藏" : "收藏"}
      aria-pressed={saved}
      onClick={onClick}
    >
      <Bookmark fill={saved ? "currentColor" : "none"} />
    </Button>
  )
}
export function StoryView({
  story: s,
  close,
  track,
  save,
  saved,
  settings,
  openSettings,
  refresh,
  automatic,
  capture,
  inLibrary,
}: {
  capture: () => void
  inLibrary: boolean
  automatic?: CheckResult
  story: Story
  close: () => void
  track: () => void
  save: () => void
  saved: boolean
  settings: ResearchProps
  openSettings: () => void
  refresh: () => Promise<void>
}) {
  const [insight, setInsight] = useState<(Insight & { generator: string }) | null>(null),
    [busy, setBusy] = useState(false)
  const [error, setError] = useState(""),
    [deleting, setDeleting] = useState(false)
  const first = s.articles[0]
  const cloud = cloudName(settings.generator)
  async function analyze() {
    if (!settings.generator) {
      openSettings()
      return
    }
    setBusy(true)
    setError("")
    try {
      setInsight({
        generator: settings.generator,
        ...await request<Insight>("analyze", {
          id: s.id,
          day: s.published.slice(0, 10),
          generator: settings.generator,
        }),
      })
    } catch (err) {
      setError(problem(err))
    } finally {
      setBusy(false)
    }
  }
  async function remove() {
    try {
      await request("article/delete", { id: first.id })
      await refresh()
      close()
      settings.notify("已移除手动收录的报道")
    } catch (e) {
      setError(problem(e))
    }
  }
  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) close()
      }}
    >
      <SheetContent className="w-full gap-0 overflow-y-auto p-0 sm:max-w-[630px]">
        <div className="flex flex-wrap items-center gap-1 border-b px-4 py-3 pr-12 sm:px-6 sm:pr-14">
          <span className="mr-auto basis-full text-sm font-medium sm:basis-auto">报道详情</span>
          <SaveButton saved={saved} onClick={save} />
          <Button size="sm" className="rounded-full" onClick={capture}>
            {inLibrary?"在知识库打开":"存入知识库"}
          </Button>
          <Button variant="outline" size="sm" className="rounded-full" onClick={track}>
            <Plus />
            记为预测
          </Button>
        </div>
        <div className="min-w-0 px-6 py-8 [overflow-wrap:anywhere] sm:px-9">
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <Badge variant="secondary">{s.topic}</Badge>
            <span className="text-xs text-neutral-500">
              {first.source} · {times(s)}
            </span>
          </div>
          <SheetTitle className="text-[25px] leading-[1.38] font-semibold tracking-tight text-balance">
            {s.title}
          </SheetTitle>
          <SheetDescription className="mt-4 text-[15px] leading-7 text-neutral-650">
            {s.summary || "订阅源未提供摘要，请阅读原始报道。"}
          </SheetDescription>
          {first.url && (
            <Button asChild variant="link" className="mt-1 px-0!">
              <a href={first.url} target="_blank" rel="noopener noreferrer">
                阅读原文
                <ExternalLink />
              </a>
            </Button>
          )}
          <div className="mt-6 rounded-2xl bg-[#f6f7f7] px-5 py-5 text-sm leading-6">
            <div className="flex items-center justify-between gap-4">
              <strong className="text-base">证据核对</strong>
              <span className="text-xs text-neutral-500">标题与摘要 · 规则识别</span>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Badge className="rounded-md">{s.signal.stage}</Badge>
              {s.signal.tags.map((tag) => (
                <Badge key={tag} variant="outline" className="rounded-md bg-white">
                  {tag}
                </Badge>
              ))}
            </div>
            {s.signal.evidence && (
              <blockquote className="mt-4 border-l-2 border-neutral-300 pl-3 text-neutral-600">
                {s.signal.evidence}
              </blockquote>
            )}
            <p className="mt-3">
              <b>还需核实　</b>
              {s.signal.check}
            </p>
          </div>
          <h3 className="mt-7 mb-2 font-semibold">与过去相比</h3>
          <p className="text-sm leading-6 text-neutral-600">{s.change}</p>
          {s.previous && <SourceLink article={s.previous} />}
          {s.readable && <Verify story={s} method={settings.method} automatic={automatic} />}
          <div className="my-6 rounded-2xl border px-5 py-5">
            <div className="flex items-center justify-between gap-3">
              <h3 className="flex items-center gap-2 font-semibold">
                <Sparkles size={18} />
                研究简析
              </h3>
              <Button size="sm" className="rounded-full" disabled={busy} onClick={analyze}>
                {busy && <LoaderCircle className="animate-spin" />}
                {settings.generator ? (insight ? "重新分析" : "分析这条进展") : "选择模型"}
              </Button>
            </div>
            {!insight && (
              <p className="mt-3 text-sm leading-6 text-neutral-500">
                {settings.generator
                  ? cloud
                    ? "将把这组新闻的标题、摘要和历史对照发给 " + cloud + "。"
                    : "使用 " + settings.generator + " 整理进展与证据。"
                  : "连接本机、OpenAI 或 DeepSeek 模型后，可生成带出处的中文解读。"}
              </p>
            )}
            {error && (
              <p role="alert" className="mt-3 text-sm text-red-700">
                {error}
              </p>
            )}
            {insight && (
              <>
                {(
                  [
                    ["summary", "核心进展"],
                    ["delta", "新增信息"],
                    ["proof", "实验依据"],
                    ["limitations", "证据局限"],
                  ] as const
                ).map(([k, t]) => (
                  <div key={k} className="mt-4 text-sm leading-6">
                    <strong>{t}</strong>
                    <p className="mt-1 text-neutral-700">{insight[k]}</p>
                  </div>
                ))}
                <p className="mt-4 text-xs text-neutral-500">
                  由 {insight.generator} 生成，编号对应下方材料，请核对原文。
                </p>
                {insight.refs.map((a, i) => (
                  <SourceLink key={a.url || i} article={a} index={i + 1} />
                ))}
              </>
            )}
          </div>
          <Ask
            {...settings}
            body={{ newsDay: s.published.slice(0, 10), eventId: s.id }}
            examples={["这项工作解决了什么问题？", "有没有真机测试证据？"]}
            title="追问报道摘要"
          />
          <h3 className="mt-8 font-semibold">当日来源 · {s.articles.length}</h3>
          {s.articles.map((a) => (
            <SourceLink key={a.id} article={a} />
          ))}
          {first.feed === "manual" && (
            <div className="mt-5">
              <Button
                variant="ghost"
                className="text-red-700"
                onClick={() => (deleting ? remove() : setDeleting(true))}
              >
                <Trash2 />
                {deleting ? "确认从本地删除" : "移除手动收录"}
              </Button>
              {deleting && (
                <Button variant="ghost" onClick={() => setDeleting(false)}>
                  取消
                </Button>
              )}
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}

export function Daily({ desk, settings, close }: { desk: Desk; settings: ResearchProps; close: () => void }) {
  const [draft, setDraft] = useState<Intro | null>(null),
    [busy, setBusy] = useState(false),
    [copied, setCopied] = useState(false),
    [error, setError] = useState("")
  const [head, ...rest] = desk.daily.split("\n")
  const output = draft
    ? head +
      "\n\n" +
      draft.intro +
      "\n\n" +
      draft.refs.map((a, i) => "[" + (i + 1) + "] " + a.source + " · " + a.title + " " + a.url).join("\n") +
      "\n" +
      rest.join("\n")
    : desk.daily
  const hasNews = desk.events.some((e) => fields.includes(e.topic))
  async function compose() {
    setError("")
    setBusy(true)
    try {
      setDraft(await request<Intro>("compose", { day: desk.day, generator: settings.generator }))
    } catch (e) {
      setError(problem(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(v) => {
        if (!v) close()
      }}
    >
      <DialogContent className="gap-4 sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="text-xl">{dateText(desk.day)}研究日报</DialogTitle>
          <DialogDescription>
            限所选北京时间当日的三个研究方向。优先中英文各 6 条，可直接复制 Markdown。
          </DialogDescription>
        </DialogHeader>
        {hasNews && settings.generator && (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-muted-foreground">
              {cloudName(settings.generator)
                ? "将选中报道的标题和短摘要发给 " + cloudName(settings.generator)
                : settings.generator}
            </span>
            <Button variant="outline" className="rounded-full" size="sm" disabled={busy} onClick={compose}>
              {busy ? <LoaderCircle className="animate-spin" /> : <Sparkles />}生成三句导读
            </Button>
          </div>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        <pre className="max-h-[49dvh] overflow-y-auto rounded-xl bg-muted p-4 font-sans text-sm leading-6 break-words whitespace-pre-wrap">
          {output}
        </pre>
        <div className="flex justify-end gap-2">
          <Button
            className="rounded-full"
            variant="outline"
            onClick={() => {
              navigator.clipboard
                .writeText(output)
                .then(() => setCopied(true))
                .catch(() => setError("无法访问剪贴板，请使用下载。"))
            }}
          >
            {copied ? <Check /> : <Copy />}
            {copied ? "已复制" : "复制"}
          </Button>
          <Button className="rounded-full" onClick={() => download(output, "拾页-研究日报-" + desk.day)}>
            <ArrowDownToLine />
            下载日报
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
