import type { Forecast } from "./Forecasts"

export const cloudName = (model: string) => /^(OpenAI|DeepSeek) · /.exec(model)?.[1] || ""

export function checkFileSize(file: File) {
  const limit = /\.pdf$/i.test(file.name.trim()) ? 40 : 10
  if (!file.size || file.size > limit * 1024 * 1024)
    throw new Error(`请选择非空且不超过 ${limit} MiB 的文件。`)
}

export type Item = {
  id: string
  title: string
  summary: string
  source: string
  lang: string
  url: string
  published: string
  feed: string
}
export type Story = Pick<Item, "id" | "title" | "summary" | "published" | "lang"> & {
  topic: string
  articles: Item[]
  previous: Item | null
  status: string
  change: string
  readable: boolean
  signal: { field: string; tags: string[]; stage: string; evidence: string; check: string; score: number }
}
export type Source = { id: string; name: string; url: string; category: string; lang: string }
export type Sync = {
  added: number
  fetched: number
  counts: Record<string, number>
  errors: { id: string; error: string }[]
  time: string
}
export type Desk = {
  day: string
  today: string
  days: Record<string, number>
  sources: Source[]
  sync: Sync | null
  events: Story[]
  recent: Story[]
  forecasts: Forecast[]
  daily: string
}
export type Library = {
  embedder: string | null
  generators: string[]
  cloud: string[]
  credentialStorage?: {
    available: boolean
    saved: string[]
    temporary: string[]
    unreadable: string[]
  }
  timeline: {
    day: string
    period: string
    note: string
    url: string
    low: number
    high: number
    actual: boolean
    change: string
  }[]
}
export const fields = ["物理 AI", "具身智能", "AI 前沿"]
export const colors: Record<string, string> = {
  "物理 AI": "#4b86d7",
  具身智能: "#dc7950",
  "AI 前沿": "#9876cb",
  其他: "#888",
}
export async function request<T>(path: string, body?: object): Promise<T> {
  const res = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers: { "X-Lab": "1", "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.headers.get("Content-Type")?.includes("application/json"))
    throw new Error("本机服务无响应，请检查服务是否正在运行。")
  const value = await res.json()
  if (!res.ok) throw new Error(value.error || "操作失败，请重试。")
  return value
}
export const problem = (e: unknown) => (e instanceof Error ? e.message : "本机服务无响应。")
export const bjDay = () => new Date(Date.now() + 28800000).toISOString().slice(0, 10)
export function dateText(day: string, year = false) {
  const date = new Date(day.slice(0, 10) + "T00:00:00")
  return (year ? date.getFullYear() + " 年 " : "") + (date.getMonth() + 1) + " 月 " + date.getDate() + " 日"
}
export function download(text: string, name: string) {
  const a = document.createElement("a")
  a.href = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }))
  a.download = name + ".md"
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 500)
}
export function read<T>(key: string, initial: T): T {
  try {
    const raw = localStorage.getItem("shiye:" + key)
    return raw === null ? initial : JSON.parse(raw)
  } catch {
    return initial
  }
}
export function keep(key: string, v: unknown) {
  localStorage.setItem("shiye:" + key, JSON.stringify(v))
}
export const times = (story: Story) => dateText(story.published) + "  " + story.published.slice(11, 16)
export const shortTitle = (s: string, n = 85) => (s.length > n ? s.slice(0, n).trim() + "…" : s)
