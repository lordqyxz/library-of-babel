import { useEffect, useRef, useState, type ComponentProps, type FormEvent } from "react"
import { ArrowUpRight, ChartNoAxesColumn, LoaderCircle, Plus, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type Seed = { title: string; source: string; url: string; issued: string }
export type Forecast = Seed & {
  id: string
  unit: string
  low: number
  high: number
  due: string
  actual: number | null
  actual_date: string
  actual_source: string
  actual_url: string
  status: string
  delta: number | null
}

type Props = {
  items: Forecast[]
  day: string
  onChange: () => Promise<void>
  notify: (s: string) => void
  initial?: Seed | null
  onConsumed: () => void
}

type Editor =
  | { kind: "add"; seed?: Seed }
  | { kind: "settle"; item: Forecast }
  | { kind: "delete"; item: Forecast }
const labels = { add: "新建预测", settle: "记录实际值", delete: "删除预测" }
const filters = ["全部", "跟踪中", "待核验", "已核验"] as const

async function save(kind: Editor["kind"], body: object) {
  const response = await fetch("/api/forecast/" + kind, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Lab": "1" },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.error || "保存失败，请稍后重试。")
  }
}

function Field({ label, ...props }: ComponentProps<"input"> & { label: string }) {
  return (
    <label className="grid min-w-0 gap-1.5 text-sm font-medium">
      {label}
      <Input required {...props} className="h-10 min-w-0 rounded-lg font-normal shadow-none" />
    </label>
  )
}

function Source({ label, url }: { label: string; url: string }) {
  return /^https?:\/\//i.test(url) ? (
    <a
      className="break-words underline decoration-neutral-300 underline-offset-3 hover:text-black"
      href={url}
      target="_blank"
      rel="noopener noreferrer"
    >
      {label}
      <ArrowUpRight className="ml-0.5 inline size-3.5 align-text-bottom" />
    </a>
  ) : (
    <span className="break-words">{label}</span>
  )
}

function format(value: number) {
  return value.toLocaleString("zh-CN", { maximumSignificantDigits: 17 })
}

function Range({ item }: { item: Forecast }) {
  const { low, high, actual, unit } = item
  const min = Math.min(low, actual ?? low)
  const max = Math.max(high, actual ?? high)
  const x = (n: number) => (min === max ? 50 : 8 + 84 * ((n - min) / (max - min)))
  const range = low === high ? format(low) : format(low) + " 至 " + format(high)
  const outside = actual !== null && (actual < low || actual > high)
  return (
    <div className="min-w-0 space-y-3 tabular-nums">
      <div className="grid grid-cols-2 gap-4 text-xs text-neutral-500">
        <div>
          <span className="mr-1.5 inline-block h-1.5 w-4 rounded-full bg-neutral-400 align-middle" />
          预测区间
          <p className="mt-1 text-base font-medium break-words text-neutral-900">
            {range} {unit}
          </p>
        </div>
        <div>
          {actual !== null && (
            <span
              className={
                "mr-1.5 inline-block size-2 rounded-full " + (outside ? "bg-amber-600" : "bg-emerald-700")
              }
            />
          )}
          实际值
          <p className="mt-1 text-base font-medium break-words text-neutral-900">
            {actual === null ? (
              <span className="font-normal text-neutral-500">尚未披露</span>
            ) : (
              format(actual) + " " + unit
            )}
          </p>
        </div>
      </div>
      <div aria-hidden="true" className="relative flex h-4 items-center">
        <div className="h-px w-full bg-neutral-200" />
        <div
          className="absolute h-2 min-w-0.5 rounded-full bg-neutral-400"
          style={{ left: x(low) + "%", width: x(high) - x(low) + "%" }}
        />
        {actual !== null && (
          <div
            className={
              "absolute size-3.5 -translate-x-1/2 rounded-full border-2 border-white " +
              (outside ? "bg-amber-600" : "bg-emerald-700")
            }
            style={{ left: x(actual) + "%" }}
          />
        )}
      </div>
      {outside && item.delta !== null && (
        <p className="text-xs text-amber-800">
          {item.status} {format(Math.abs(item.delta))} {unit}
        </p>
      )}
    </div>
  )
}

function Fields({ editor, day }: { editor: Editor; day: string }) {
  if (editor.kind === "delete") {
    return <p className="text-sm font-medium break-words">{editor.item.title}</p>
  }
  if (editor.kind === "settle") {
    const { item } = editor
    return (
      <>
        <p className="text-sm font-medium break-words">{item.title}</p>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label={"实际值（" + item.unit + "）"} name="actual" type="number" step="any" />
          <Field
            label="披露日期"
            name="actual_date"
            type="date"
            min={item.issued}
            max={day}
            defaultValue={day}
          />
        </div>
        <Field label="实际值来源" name="actual_source" maxLength={300} placeholder="公司财报、交易所公告等" />
        <Field
          label="披露链接（选填）"
          name="actual_url"
          type="url"
          required={false}
          maxLength={4096}
          placeholder="https://"
        />
      </>
    )
  }
  const seed = editor.seed
  return (
    <>
      <Field
        label="预测指标"
        name="title"
        defaultValue={seed?.title}
        maxLength={1000}
        placeholder="公司名称、报告期与指标"
      />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Field label="下限" name="low" type="number" step="any" />
        <Field label="上限" name="high" type="number" step="any" />
        <div className="col-span-2 sm:col-span-1">
          <Field label="单位" name="unit" placeholder="如 亿元" maxLength={80} />
        </div>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field
          label="预测发布日期"
          name="issued"
          type="date"
          max={day}
          defaultValue={seed?.issued.slice(0, 10) || day}
        />
        <Field label="预计核验日期" name="due" type="date" />
      </div>
      <Field
        label="预测来源"
        name="source"
        defaultValue={seed?.source}
        maxLength={300}
        placeholder="发布预测的机构或媒体"
      />
      <Field
        label="原文链接（选填）"
        name="url"
        type="url"
        defaultValue={seed?.url}
        required={false}
        maxLength={4096}
        placeholder="https://"
      />
    </>
  )
}

export function Forecasts({ items, day, onChange, notify, initial, onConsumed }: Props) {
  const [editor, setEditor] = useState<Editor | null>(null)
  const [filter, setFilter] = useState<(typeof filters)[number]>("全部")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const consumed = useRef<Seed | null>(null)
  useEffect(() => {
    if (!initial) {
      consumed.current = null
    } else if (consumed.current !== initial) {
      consumed.current = initial
      setEditor({ kind: "add", seed: initial })
      setError("")
      onConsumed()
    }
  }, [initial, onConsumed])

  function open(next: Editor) {
    setEditor(next)
    setError("")
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editor || saving) return
    const values = Object.fromEntries(new FormData(event.currentTarget))
    const body = editor.kind === "add" ? values : { ...values, id: editor.item.id }
    setSaving(true)
    setError("")
    try {
      await save(editor.kind, body)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "保存失败，请检查网络。")
      return
    } finally {
      setSaving(false)
    }
    setEditor(null)
    setFilter("全部")
    try {
      await onChange()
      notify({ add: "已添加预测", settle: "已记录实际值", delete: "已删除预测" }[editor.kind])
    } catch {
      notify("已保存，刷新列表失败，请重新加载页面。")
    }
  }

  // 顶部日期切换后，旧请求的结果可能短暂留在页面上。只展示截点之前的披露。
  const entries = items
    .filter((item) => item.issued <= day)
    .map((item) => {
      if (item.actual !== null && item.actual_date && item.actual_date <= day) return item
      return {
        ...item,
        actual: null,
        delta: null,
        actual_date: "",
        actual_source: "",
        actual_url: "",
        status: item.due <= day ? "待核验" : "跟踪中",
      }
    })
  const visible = entries.filter(
    (item) => filter === "全部" || (filter === "已核验" ? item.actual !== null : item.status === filter),
  )
  return (
    <section aria-label="预测记录" className="min-w-0 text-neutral-900">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-5">
        <p className="text-sm text-neutral-500">
          截至 {day}，共 {entries.length} 项预测
        </p>
        <Button
          className="rounded-full bg-neutral-950 text-white hover:bg-neutral-800"
          onClick={() => open({ kind: "add" })}
        >
          <Plus /> 新建预测
        </Button>
      </div>
      {entries.length > 0 && (
        <div className="flex flex-wrap gap-1 border-b border-neutral-200 pb-3">
          {filters.map((name) => (
            <Button
              key={name}
              size="sm"
              variant="ghost"
              aria-pressed={name === filter}
              className={name === filter ? "rounded-full bg-neutral-100" : "rounded-full text-neutral-500"}
              onClick={() => setFilter(name)}
            >
              {name}
            </Button>
          ))}
        </div>
      )}
      {!visible.length && (
        <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-20 text-center">
          <ChartNoAxesColumn className="size-8 text-neutral-400" strokeWidth={1.5} />
          <p className="text-lg font-medium">
            {entries.length ? "暂无符合条件的预测" : "这个日期还没有预测记录"}
          </p>
          {entries.length ? (
            <Button variant="link" onClick={() => setFilter("全部")}>
              查看全部预测
            </Button>
          ) : (
            <p className="text-sm leading-6 text-neutral-500">
              从新闻中选取可核验的指标，记录预测区间和来源。实际值公布后，回来对照原文，查看结果是否落在区间内。
            </p>
          )}
        </div>
      )}
      {visible.map((item) => (
        <article
          key={item.id}
          className="grid min-w-0 gap-6 border-b border-neutral-200 py-6 md:grid-cols-2 md:gap-10"
        >
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-neutral-500">
              <Badge
                className={
                  item.actual === null
                    ? item.status === "待核验"
                      ? "bg-amber-50 text-amber-900"
                      : "bg-neutral-100 text-neutral-600"
                    : item.delta === 0
                      ? "bg-emerald-50 text-emerald-800"
                      : "bg-amber-50 text-amber-900"
                }
              >
                {item.status}
              </Badge>
              <span>预计 {item.due} 核验</span>
            </div>
            <h3 className="mt-3 text-base leading-6 font-medium break-words">{item.title}</h3>
            <div className="mt-3 space-y-1 text-xs leading-5 text-neutral-500">
              <p>
                {item.issued} 预测 · <Source label={item.source} url={item.url} />
              </p>
              {item.actual !== null && (
                <p>
                  {item.actual_date} 披露 · <Source label={item.actual_source} url={item.actual_url} />
                </p>
              )}
            </div>
          </div>
          <div className="flex min-w-0 flex-col justify-between gap-4">
            <Range item={item} />
            <div className="flex items-center justify-end gap-2">
              <Button
                variant="outline"
                size="sm"
                className="rounded-full shadow-none"
                onClick={() => open({ kind: "settle", item })}
              >
                {item.actual === null ? "填写实际值" : "更新披露"}
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={"删除预测 " + item.title}
                className="rounded-full text-neutral-500 hover:text-red-700"
                onClick={() => open({ kind: "delete", item })}
              >
                <Trash2 />
              </Button>
            </div>
          </div>
        </article>
      ))}
      <Dialog
        open={!!editor}
        onOpenChange={(show) => {
          if (!show && !saving) setEditor(null)
        }}
      >
        {editor && (
          <DialogContent
            className="max-h-[90dvh] overflow-y-auto rounded-2xl bg-white p-5 sm:p-6"
            showCloseButton={!saving}
          >
            <DialogHeader className="text-left">
              <DialogTitle>{labels[editor.kind]}</DialogTitle>
              <DialogDescription className="pr-3 text-sm leading-6 text-neutral-500">
                {editor.kind === "add" && "请对照原文填写预测区间和单位。单点预测的上下限填同一数值。"}
                {editor.kind === "settle" &&
                  "按实际披露日记录，单位与预测保持一致。同日录入会替换原值，后续披露会保留此前记录。"}
                {editor.kind === "delete" && "这会永久删除该预测和所有日期的披露记录，无法撤销。"}
              </DialogDescription>
            </DialogHeader>
            <form className="grid min-w-0 gap-4" onSubmit={submit}>
              <Fields editor={editor} day={day} />
              {error && (
                <p role="alert" className="text-sm text-red-700">
                  {error}
                </p>
              )}
              <DialogFooter className="mt-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={saving}
                  className="rounded-full shadow-none"
                  onClick={() => setEditor(null)}
                >
                  取消
                </Button>
                <Button
                  type="submit"
                  disabled={saving}
                  className={
                    editor.kind === "delete"
                      ? "rounded-full bg-red-700 text-white hover:bg-red-800"
                      : "rounded-full bg-neutral-950 text-white hover:bg-neutral-800"
                  }
                >
                  {saving && <LoaderCircle className="animate-spin" />}
                  {editor.kind === "delete" ? "确认删除" : "保存"}
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        )}
      </Dialog>
    </section>
  )
}
