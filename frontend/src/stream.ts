import type { Catalog, KnowledgeItem } from "./knowledge"
import type { Memory } from "./TopicMemory"

export type Follow = {
  id: string
  name: string
  question: string
  revision: number
  keywords: string[]
  feeds: string[]
  pending?: number
  asOf?: string
  refreshErrors?: { id: string; error: string }[]
}
export type Candidate = {
  id: string
  title: string
  source: string
  published: string
  summary: string
  url: string
  feed?: string
  reasons: string[]
}
export type StreamView = {
  topic: Follow
  materialIds: string[]
  linkedIds: string[]
  memories: Memory[]
  candidates: Candidate[]
  dismissed: Candidate[]
}
type Ref = { kind: "item" | "candidate"; id: string }
export type StreamGroup = { id: string; members: Ref[]; reasons: string[] }
export type StreamData = {
  catalog: Catalog
  views: StreamView[]
  groups: StreamGroup[]
  failed: { id: string; name: string }[]
  unfollowed: { id: string; name: string; revision: number }[]
}
export type StreamNode = Ref & {
  key: string
  title: string
  source: string
  url: string
  published: string
  summary: string
  follows: Follow[]
  item?: KnowledgeItem
  candidate?: Candidate
}
type CommonProps = {
  data: StreamData
  focus: string
  open: (id: string) => void
  research: (id: string) => void
  selectFocus: (id: string) => void
}
export type TraceProps = CommonProps & {
  generators: string[]
  generator: string
  openModels: () => void
  center: string
  back: () => void
  ask: (ids: string[]) => void
}
export type ActivityProps = CommonProps & {
  startStudy: () => void
  trace: (center: string) => void
  action: (topic: Follow, id: string, op: "save" | "dismiss" | "restore") => Promise<void>
  pending: string
  update: (topic: Follow) => Promise<void>
  updateAll: () => Promise<void>
  manage: (focus: string) => void
  add: () => void
}

// Use the same membership for the feed, evidence paths and library. A missing focus is never global.
export function streamNodes(data: StreamData, focus: string) {
  const nodes = new Map<string, StreamNode>()
  const memberships = new Map<string, Follow[]>()
  for (const view of data.views) {
    if (focus && focus !== view.topic.id) continue
    for (const id of view.materialIds) {
      const list = memberships.get(id) ?? []
      list.push(view.topic)
      memberships.set(id, list)
    }
    for (const candidate of view.candidates) {
      const key = "candidate:" + candidate.id
      const existing = nodes.get(key)
      if (existing) existing.follows.push(view.topic)
      else nodes.set(key, { ...candidate, candidate, key, kind: "candidate", follows: [view.topic] })
    }
  }
  for (const item of data.catalog.items) {
    const follows = memberships.get(item.id) ?? []
    if (item.archived || (focus && !follows.length)) continue
    const key = "item:" + item.id
    nodes.set(key, { ...item, item, key, kind: "item", summary: item.excerpt, follows })
  }
  return nodes
}

export function streamGroups(data: StreamData, focus: string) {
  const nodes = streamNodes(data, focus)
  const groups = data.groups.flatMap(({ id, members, reasons }) => {
    const visible = members.flatMap((m) => nodes.get(m.kind + ":" + m.id) ?? [])
    return visible.length ? [{ id, members: visible, reasons: visible.length > 1 ? reasons : [] }] : []
  })
  if (!focus) return groups
  // A hidden source must not move a visible group to the top of a filtered feed.
  const timestamp = (node: StreamNode) => {
    const value = node.published || node.item?.updated || ""
    const date = value.length === 10 ? value + "T00:00:00+08:00" : value
    return Date.parse(date) || 0
  }
  return groups.sort((a, b) => timestamp(b.members[0]) - timestamp(a.members[0]))
}
