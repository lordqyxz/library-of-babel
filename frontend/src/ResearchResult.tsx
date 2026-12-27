import type { ReactNode } from "react"

type StudyEvidence = { key: string; quote: string }
type StudySource = {
  key: string; title: string; url: string; published: string; authors: string[]
  institutions: string[]; group: string; independent: boolean
  id: string; revision: number; page: number
}
export type Study = {
  version: number; created: string; status: "revised" | "retained" | "uncertain"
  summary: string; evidence: StudyEvidence[]
  changes: { kind: "support" | "counter" | "limit"; text: string; evidence: StudyEvidence[] }[]
  caveat: string; queries: string[]; sources: StudySource[]; searched: number
  warnings: string[]; stale: boolean
}
type Citation = { id: string; revision: number; title: string; page: number | null; excerpt: string; published?: string | null }
type Props = { studies: Study[]; showCitation: (citation: Citation) => void }

const statusLabel = { revised: "认识有变化", retained: "暂维持原结论", uncertain: "尚不确定" } as const
const changeLabel = { support: "支持", counter: "反证", limit: "限制" } as const

function References({ study, evidence, showCitation }: { study: Study; evidence: StudyEvidence[]; showCitation: Props["showCitation"] }) {
  return <ul>{evidence.map((item, index) => {
    const source = study.sources.find((candidate) => candidate.key === item.key)
    return <li key={`${item.key}-${index}`} className="mt-2">
      {source ? <button className="underline underline-offset-4" onClick={() => showCitation({
        id: source.id, revision: source.revision, title: source.title, page: source.page,
        excerpt: item.quote, published: source.published,
      })}>
        {source.title} · v{source.revision}{source.page > 0 ? ` · 第 ${source.page} 页` : ""}
      </button> : <span>{item.key}</span>}
      <p className="mt-1 whitespace-pre-wrap">“{item.quote}”</p>
    </li>
  })}</ul>
}

function SearchDetails({ study, showCitation, historical = false }: { study: Study; showCitation: Props["showCitation"]; historical?: boolean }) {
  const evidence = historical ? [...study.evidence, ...study.changes.flatMap((change) => change.evidence)] : study.evidence
  return <details className="mt-3 text-xs text-neutral-600">
    <summary className="cursor-pointer">{historical ? "查看当时引用与搜索" : "引用与搜索经过"}</summary>
    {evidence.length > 0 && <References study={study} evidence={evidence} showCitation={showCitation} />}
    <p className="mt-2">检索 {study.searched} 篇公开摘要{study.queries.length ? ` · 检索词：${study.queries.join("、")}` : ""}</p>
    {study.sources.map((source) => <div key={source.key} className="mt-2">
      <span>{source.title}{source.published ? ` · ${source.published.slice(0, 10)}` : ""}
        {source.authors?.length ? ` · ${source.authors.join("、")}` : ""}
        {source.institutions?.length ? ` · ${source.institutions.join("、")}` : ""}
        {source.group ? ` · ${source.group}` : ""}{source.independent ? " · 可能来自独立研究团队，仍需核实" : ""}
      </span>
      {/^https?:\/\//i.test(source.url) && <> · <a href={source.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-4">原链接</a></>}
    </div>)}
    {study.warnings.map((warning, index) => <p key={index} className="mt-2">{warning}</p>)}
  </details>
}

function Changes({ study, showCitation, historical = false }: { study: Study; showCitation: Props["showCitation"]; historical?: boolean }) {
  return <>{study.changes.map((change, index): ReactNode => <div key={index} className={historical ? "mt-1" : "mt-3 leading-6"}>
    <span className="text-neutral-500">{changeLabel[change.kind]} · </span>{change.text}
    {!historical && change.evidence.length > 0 && <details className="mt-1 text-xs text-neutral-600">
      <summary className="cursor-pointer">查看引用</summary>
      <References study={study} evidence={change.evidence} showCitation={showCitation} />
    </details>}
  </div>)}</>
}

export function ResearchResult({ studies, showCitation }: Props) {
  const study = studies[studies.length - 1]
  return <section className="mt-6 border-t border-neutral-200 pt-4" aria-label="主动研究结果">
    <p className="text-xs text-neutral-500">主动研究 · {statusLabel[study.status]} · 第 {study.version} 版{study.stale ? " · 资料已变化" : ""}</p>
    <p className="mt-2 whitespace-pre-wrap leading-7">{study.summary}</p>
    <Changes study={study} showCitation={showCitation} />
    {study.caveat && <p className="mt-3 text-neutral-500">{study.caveat}</p>}
    <SearchDetails study={study} showCitation={showCitation} />
    {studies.length > 1 && <details className="mt-3 text-xs text-neutral-500">
      <summary className="cursor-pointer">历史研究版本（{studies.length - 1}）</summary>
      {studies.slice(0, -1).map((old) => <div key={old.version} className="mt-2">
        <p>第 {old.version} 版 · {old.created} · {statusLabel[old.status]}{old.stale ? " · 资料已变化" : ""}</p>
        <p className="whitespace-pre-wrap">{old.summary}</p>
        <Changes study={old} showCitation={showCitation} historical />
        {old.caveat && <p className="mt-2">{old.caveat}</p>}
        <SearchDetails study={old} showCitation={showCitation} historical />
      </div>)}
    </details>}
  </section>
}
