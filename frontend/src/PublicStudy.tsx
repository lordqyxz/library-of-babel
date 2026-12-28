import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { problem, request } from "./desk"
import { comparedStudy, comparisonConsent, model, StudyResult, type Study } from "./DomainStudy"

type PublicVersion = Study & { question: string }
type Progress = { studyId: string; phase: "search" | "synthesis" | "review" }
type Result = { history: PublicVersion[]; progress?: Progress }
type Recent = { studyId: string; question: string; version: number; created: string }
type Listing = { recent: Recent[]; active?: Progress }
type Props = {
  studyId: string
  generator: string
  terraAvailable: boolean
  openModelSettings: () => void
  back: () => void
  backLabel: string
  navigate: (studyId: string, replace?: boolean) => void
}

const phases = {
  search: "正在查阅公开资料",
  synthesis: "正在整理证据和适用条件",
  review: "正在逐条核对引文",
}
const running = new Map<string, Promise<Result>>()
const drafts = new Map<string, string>()
const failures = new Map<string, { version: number; message: string }>()
const read = (id: string) => request<Result>("knowledge/synthesis?" + new URLSearchParams({ studyId: id }))

function time(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" })
}

// The route keys this component by ID. Only a user confirmation creates a POST.
// Reloads and navigation rejoin an outstanding request, or observe it through local GETs.
export function PublicStudy({
  studyId,
  generator,
  terraAvailable,
  openModelSettings,
  back,
  backLabel,
  navigate,
}: Props) {
  const [question, setQuestion] = useState(() => drafts.get(studyId) || "")
  const [history, setHistory] = useState<PublicVersion[]>([])
  const [listing, setListing] = useState<Listing>({ recent: [] })
  const [version, setVersion] = useState<number>()
  const [phase, setPhase] = useState<Progress["phase"]>()
  const [loading, setLoading] = useState(!!studyId)
  const [error, setError] = useState("")
  const [needsRead, setNeedsRead] = useState(false)
  const [recentError, setRecentError] = useState("")
  const [reload, setReload] = useState(0)
  const [refresh, setRefresh] = useState(0)
  const submitting = useRef(false)
  const current = history.find((item) => item.version === version)
  const previous = current && comparedStudy(history, current)
  const other = listing.active?.studyId !== studyId ? listing.active : undefined
  const latest = history.at(-1)
  const viewingEarlier = current && current.version !== latest?.version
  const busy = loading || !!phase
  const canUseModel = terraAvailable && (!generator || generator === model)
  const text = (history[0]?.question ?? question).trim()
  const canStart =
    !busy && !viewingEarlier && !other && !needsRead && canUseModel && !!text && text.length <= 400

  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    async function list() {
      try {
        const data = await request<Listing>("knowledge/synthesis?scope=public")
        if (!alive) return
        setRecentError("")
        setListing(data)
        if (data.active && data.active.studyId !== studyId) timer = setTimeout(list, 4500)
      } catch (e) {
        if (alive) setRecentError("读取研究记录失败。" + problem(e))
      }
    }
    void list()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [studyId, refresh])

  useEffect(() => {
    if (!studyId) return
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    let observedVersion: number | undefined
    const task = running.get(studyId)
    const show = (items: PublicVersion[]) => {
      setHistory(items)
      setVersion(items.at(-1)?.version)
      if (items.length) setQuestion(items[0].question)
    }
    const finish = (data?: Result, issue = "") => {
      if (!alive) return
      alive = false
      clearTimeout(timer)
      if (data) show(data.history)
      setError(issue)
      setNeedsRead(!data)
      setPhase(undefined)
      setLoading(false)
      submitting.current = false
      if (task || observedVersion !== undefined) setRefresh((n) => n + 1)
    }
    const poll = async () => {
      try {
        const data = await read(studyId)
        if (!alive) return
        if (!task && !data.progress) {
          const failure = failures.get(studyId)
          failures.delete(studyId)
          const expected = failure?.version ?? observedVersion
          const unchanged = expected !== undefined && data.history.length <= expected
          const last = data.history.at(-1)
          const missing = last
            ? "本次研究没有保存新版，仍显示第 " + last.version + " 版。"
            : "本次研究已结束，没有保存通过核验的回答。"
          if (failure && !unchanged) drafts.delete(studyId)
          finish(data, unchanged ? failure?.message || missing : "")
          return
        }
        if (data.progress) {
          if (observedVersion === undefined) {
            observedVersion = data.history.length
            if (data.history.length) show(data.history)
          }
          setPhase(data.progress.phase)
          setLoading(false)
        }
      } catch (e) {
        if (!task) return finish(undefined, "读取本机记录失败。" + problem(e))
      }
      if (alive) timer = setTimeout(poll, 3000)
    }
    setError("")
    if (task) {
      setPhase("search")
      setLoading(false)
      task.then(
        (data) => finish(data),
        () => {
          // A lost response can hide a successful commit. Rejoin via GET before
          // offering a retry. Only start() may authorize another paid request.
          if (alive) setReload((n) => n + 1)
        },
      )
    } else setLoading(true)
    void poll()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [studyId, reload])

  function start() {
    if (submitting.current || !canStart) return
    const comparison = latest ? "、" + comparisonConsent(latest) : ""
    if (
      !window.confirm(
        "使用 " +
          model +
          " 联网研究，最多调用模型 14 次。将问题" +
          comparison +
          "和必要的公开资料片段发给 OpenAI。外部索引只接收公开检索词和文献编号。\n\n" +
          "不会读取你的文件或笔记。研究记录保存在本机。继续吗？",
      )
    )
      return
    const id = studyId || crypto.randomUUID().replaceAll("-", "")
    if (running.has(id)) return
    submitting.current = true
    drafts.set(id, text)
    const task = request<Result>("knowledge/synthesis", {
      studyId: id,
      question: text,
      expectedVersion: history.length,
      ...(latest?.availableBaseline ? { compareVersion: latest.availableBaseline } : {}),
      generator: model,
      cloudConfirmed: true,
    })
    running.set(id, task)
    void task.then(
      () => {
        drafts.delete(id)
        running.delete(id)
      },
      (e) => {
        failures.set(id, { version: history.length, message: "本次研究未能完成。" + problem(e) })
        running.delete(id)
      },
    )
    if (!studyId) {
      drafts.delete("")
      navigate(id, true)
    } else {
      setPhase("search")
      setReload((n) => n + 1)
    }
  }

  const settings = (
    <button type="button" className="underline underline-offset-4" onClick={openModelSettings}>
      打开模型设置
    </button>
  )
  const notice = error && (
    <div role="alert" className="mt-4 text-sm leading-6 text-red-700">
      {error}{" "}
      {needsRead && (
        <Button variant="ghost" size="sm" onClick={() => setReload((n) => n + 1)}>
          读取本机记录
        </Button>
      )}
    </div>
  )
  const status = phase ? (
    <p role="status" className="my-5 flex items-center gap-2 text-sm text-neutral-600">
      <span className="size-2 rounded-sm bg-neutral-500 motion-safe:animate-pulse" />
      {phases[phase]}，可能需要几分钟。你可以离开，稍后从研究记录回来。
    </p>
  ) : loading ? (
    <p role="status" className="my-5 text-sm text-neutral-500">
      正在读取记录…
    </p>
  ) : null
  return (
    <div className="mx-auto max-w-[760px] text-sm text-neutral-800 [overflow-wrap:anywhere]">
      <div className="flex items-center justify-between gap-3">
        <Button variant="ghost" size="sm" className="-ml-3 text-neutral-600" onClick={back}>
          ← {backLabel}
        </Button>
        {studyId && (
          <Button variant="ghost" size="sm" onClick={() => navigate("")}>
            新问题
          </Button>
        )}
      </div>
      {current ? (
        <section className="mt-6 motion-safe:animate-in motion-safe:fade-in" aria-label="研究结果">
          <h1 className="text-[22px] font-semibold leading-[1.55] tracking-tight">{current.question}</h1>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-[#eaeaea] pb-4 text-xs text-neutral-500">
            <select
              aria-label="研究版本"
              value={version}
              className="max-w-full cursor-pointer rounded-md bg-transparent py-1.5 text-xs"
              onChange={(e) => setVersion(Number(e.target.value))}
            >
              {[...history].reverse().map((item) => (
                <option key={item.version} value={item.version}>
                  第 {item.version} 版 · {time(item.created)}
                </option>
              ))}
            </select>
            <span>模型解读 · {current.sources.length} 份来源</span>
            {viewingEarlier ? (
              <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setVersion(latest?.version)}>
                回到最新版本
              </Button>
            ) : canUseModel ? (
              <Button
                size="sm"
                variant="ghost"
                title={model}
                className="ml-auto text-neutral-700"
                disabled={!canStart}
                onClick={start}
              >
                {error && !needsRead ? "重试研究" : "查找新证据"}
              </Button>
            ) : (
              <span className="ml-auto">{settings}</span>
            )}
          </div>
          {status}
          {notice}
          <StudyResult key={current.version} study={current} previous={previous} />
        </section>
      ) : busy ? (
        <section className="pt-16">
          {question && <h1 className="text-xl font-medium leading-8">{question}</h1>}
          {status}
        </section>
      ) : (
        <section className="pt-[13vh] motion-safe:animate-in motion-safe:fade-in" aria-label="研究问题">
          <h1 className="mb-6 text-center text-[28px] font-medium tracking-tight">
            <label htmlFor="public-study-question">你想弄懂什么？</label>
          </h1>
          <div className="rounded-xl border border-[#e1e1e1] bg-white p-3 shadow-[0_3px_18px_rgba(0,0,0,0.035)] focus-within:border-neutral-400">
            <Textarea
              id="public-study-question"
              autoFocus
              className="max-h-64 min-h-20 resize-none border-0 px-2 py-2 shadow-none focus-visible:ring-0 md:text-base"
              maxLength={400}
              placeholder="例如，人形机器人已经进厂了，离独立完成一个班次还有多远？"
              value={question}
              onChange={(e) => {
                setQuestion(e.target.value)
                drafts.set(studyId, e.target.value)
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                  e.preventDefault()
                  start()
                }
              }}
            />
            <div className="flex flex-wrap items-center justify-between gap-3 pl-2 text-xs text-neutral-500">
              {canUseModel ? (
                <span title={model}>OpenAI Terra · 仅查公开资料</span>
              ) : (
                <span>
                  联网研究需选择 {model}。{settings}
                </span>
              )}
              <Button className="px-5" disabled={!canStart} onClick={start}>
                {error && !needsRead ? "重试研究" : "联网研究"}
              </Button>
            </div>
          </div>
          <p className="mt-3 text-center text-xs leading-5 text-neutral-500">
            确认后才联网。不会读取你的文件或笔记，结果保存在本机。
          </p>
          {notice}
        </section>
      )}
      {other && (
        <button className="mt-6 text-sm underline underline-offset-4" onClick={() => navigate(other.studyId)}>
          一项研究正在进行，继续查看
        </button>
      )}
      {(listing.recent.length > 0 || recentError) && (
        <details className="mt-10 border-t border-[#eaeaea] pt-4 text-sm">
          <summary className="cursor-pointer font-medium text-neutral-600">
            研究记录{listing.recent.length > 0 && "（" + listing.recent.length + "）"}
          </summary>
          {recentError && (
            <p role="alert" className="mt-3 text-red-700">
              {recentError}{" "}
              <button className="underline" onClick={() => setRefresh((n) => n + 1)}>
                重试
              </button>
            </p>
          )}
          <ul className="mt-3 divide-y divide-neutral-100">
            {listing.recent.map((item) => (
              <li key={item.studyId}>
                <button
                  type="button"
                  onClick={() => {
                    if (item.studyId !== studyId) return navigate(item.studyId)
                    if (!busy && item.version !== latest?.version) setReload((n) => n + 1)
                    else setVersion(latest?.version)
                    window.scrollTo(0, 0)
                  }}
                  className="flex w-full items-baseline justify-between gap-6 py-3 text-left hover:underline"
                >
                  <span className="leading-6">{item.question}</span>
                  <span className="shrink-0 text-xs text-neutral-500">
                    第 {item.version} 版 · {time(item.created)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
