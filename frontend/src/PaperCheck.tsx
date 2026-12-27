import { useId, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { problem, request } from "./desk"
import type { KnowledgeDetail } from "./knowledge"

type Integrity = {
  status: "retracted" | "mismatch" | "notice" | "matched" | "unknown"
  label: string
  reason: string
  links: string[]
  registeredTitle: string
}

const doi = /^10\.\d{4,9}\/[a-z0-9._;()/+:~-]{1,200}$/i
const arxiv = /^(?:\d{4}\.\d{4,5}|[a-z][a-z.-]{0,30}\/\d{7})(?:v[1-9]\d{0,3})?$/i

// Strip URL parameters locally. Only identifiers understood by the registry lookup are eligible.
function identifier(value: string) {
  const raw = value.trim().replace(/^(?:doi|arxiv)\s*[:：]\s*/i, "")
  if (/^https?:\/\//i.test(raw)) {
    try {
      const url = new URL(raw)
      if (url.username || url.password) return ""
      const path = decodeURIComponent(url.pathname.slice(1))
      if (/^(?:(?:www|dx)\.)?doi\.org$/.test(url.host) && doi.test(path)) return path
      if (/^(?:(?:www|export)\.)?arxiv\.org$/.test(url.host)) {
        const id = /^(?:abs|html|pdf)\/(.+?)(?:\.pdf)?$/i.exec(path)?.[1]
        if (id && arxiv.test(id)) return id
      }
    } catch {
      return ""
    }
    return ""
  }
  return doi.test(raw) || arxiv.test(raw) ? raw : ""
}

function suggestedId(item: KnowledgeDetail) {
  const link = identifier(item.url)
  if (link) return link
  const first = item.pages[0]
  if (!first || first.page > 1) return ""
  const candidates = new Set<string>()
  for (const line of first.text.slice(0, 1200).split(/\r?\n/).slice(0, 16)) {
    if (/^\s*[#\d.\s]*(?:abstract\b|introduction\b|references\b|bibliography\b|摘要|引言|参考文献|参考资料|\[\d+\])/i.test(line)) break
    const token = /^\s*((?:doi|arxiv)\s*[:：]\s*\S+|https?:\/\/\S+)/i.exec(line)?.[1]
    if (!token || (item.kind !== "file" && !/^https?:\/\//i.test(token))) continue
    const id = identifier(token.replace(/[.,，。;；]+$/, ""))
    if (id) candidates.add(id)
  }
  return candidates.size === 1 ? [...candidates][0] : ""
}

function Finding({ result }: { result: Integrity }) {
  const links = result.links.filter((url) => /^https?:\/\//i.test(url))
  return (
    <div role="status" className="space-y-1 border-t pt-3 leading-5">
      <p className={result.status === "matched" ? "font-medium" : "font-medium text-amber-800"}>{result.label}</p>
      {result.registeredTitle && <p>登记题名 · {result.registeredTitle}</p>}
      <p>{result.reason}</p>
      {links.length ? (
        <div className="flex flex-wrap gap-x-4">
          {links.map((url, index) => (
            <a key={index} href={url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-4">
              {url.split("/")[2]}
            </a>
          ))}
        </div>
      ) : <p>暂无可打开的登记记录，请到出版方页面核对编号与版本。</p>}
      {result.status !== "matched" && <p className="text-muted-foreground">仅凭登记信息不能认定论文造假。</p>}
    </div>
  )
}

export function PaperCheck({ item }: { item: KnowledgeDetail }) {
  const panel = useId()
  const [initial] = useState(() => suggestedId(item))
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState(item.title.replace(/\.pdf$/i, ""))
  const [input, setInput] = useState(initial)
  const [result, setResult] = useState<Integrity>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const sequence = useRef(0)
  if (item.kind !== "file" && !initial) return null
  const id = identifier(input)

  function reset() {
    sequence.current++
    setBusy(false)
    setResult(undefined)
    setError("")
  }

  async function check() {
    if (!id || !title.trim() || busy) return
    reset()
    const token = sequence.current
    setBusy(true)
    try {
      const data = await request<{ integrity: Integrity }>("knowledge/paper-status", { title: title.trim(), identifier: id })
      if (token === sequence.current) setResult(data.integrity)
    } catch (e) {
      if (token === sequence.current) setError(problem(e))
    } finally {
      if (token === sequence.current) setBusy(false)
    }
  }

  return (
    <>
      <Button type="button" variant="ghost" size="sm" className="mt-2 h-auto px-0 py-1 text-xs text-muted-foreground"
        aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        {open ? "收起论文核查" : "核查论文"}
      </Button>
      {open && (
        <section id={panel} aria-label="核查论文" className="mt-2 space-y-3 border-l pl-4 text-xs">
          <p className="leading-5 text-muted-foreground">仅向公开索引发送编号。题名在本机比对，不调用模型，也不修改资料。</p>
          <label className="block">论文题名
            <Input className="mt-1.5" value={title} maxLength={2048} onChange={(e) => { reset(); setTitle(e.target.value) }} />
          </label>
          <div className="flex items-end gap-2">
            <label className="min-w-0 flex-1">DOI 或 arXiv 编号
              <Input className="mt-1.5" value={input} maxLength={2048} placeholder="输入编号或粘贴 DOI、arXiv 链接"
                onChange={(e) => { reset(); setInput(e.target.value) }} />
            </label>
            <Button type="button" variant="outline" disabled={!id || !title.trim() || busy} onClick={() => void check()}>
              {busy ? "正在核查…" : "查询公开记录"}
            </Button>
          </div>
          {!id && <p className="text-muted-foreground">请从论文首页或出版方页面核对编号，避免使用参考文献的编号。</p>}
          {error && <p role="alert" className="text-red-700">{error}</p>}
          {result && <Finding result={result} />}
        </section>
      )}
    </>
  )
}
