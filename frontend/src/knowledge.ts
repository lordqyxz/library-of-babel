export type KnowledgeItem = {
  id: string
  kind: "note" | "file" | "news"
  title: string
  tags: string[]
  space: string
  source: string
  url: string
  origin: string
  published: string
  created: string
  updated: string
  revision: number
  archived: boolean
  excerpt: string
  pageCount: number
}
export type KnowledgeDetail = KnowledgeItem & { pages: { page: number; text: string }[] }
export type Catalog = { items: KnowledgeItem[]; archived: KnowledgeItem[]; edges: [string,string][] }
export type Feature = {id:string; title:string; description:string; optional:boolean; access:string; enabled:boolean}
export type Run = {
  id:string; app:string; label:string; status:string; started:string; ended:string; error:string
  steps: {id:string; title:string; status:string; summary:string}[]
}
export type Activity = {tools:Feature[]; runs:Run[]}
export const kinds = {note:"笔记",file:"文件",news:"新闻"}
export const spacesOf = (items:KnowledgeItem[]) => [...new Set(["默认空间", ...items.map(i=>i.space)])]
export function sharedTags(a: KnowledgeItem, b: KnowledgeItem) {
  const set = new Set(b.tags.map(t=>t.toLowerCase()))
  return a.tags.filter(t=>set.has(t.toLowerCase()))
}
export function related(a:KnowledgeItem, catalog:Catalog) {
  const linked = new Set(catalog.edges.filter(p=>p.includes(a.id)).flat())
  return catalog.items.filter(i => i.id!==a.id).map(item=>({
    item,manual:linked.has(item.id),common:sharedTags(item,a)
  })).filter(i=>i.manual || i.common.length)
    .sort((x,y)=>Number(y.manual)-Number(x.manual)||y.common.length-x.common.length)
}
