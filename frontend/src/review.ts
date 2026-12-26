import type { Memory, MemoryEvidence } from "./TopicMemory"

export type ReviewEvidence = MemoryEvidence & {
  signal?: "limit" | "support" | "conflict" | "insufficient"
  priority?: number
}
export type Proposal = {
  statement: string
  reason: string
  evidence: ReviewEvidence
  pending: ReviewEvidence[]
}
export type ReviewView = { memories?: Memory[]; proposals?: Proposal[] }
export type ReviewRow =
  | { kind: "memory"; memory: Memory; evidence: ReviewEvidence }
  | { kind: "proposal"; proposal: Proposal; evidence: ReviewEvidence }
export function reviewRows(data: ReviewView): ReviewRow[] {
  const rows: ReviewRow[] = [
    ...(data.memories || []).flatMap((memory) =>
      memory.pending.map((evidence) => ({
        kind: "memory" as const,
        memory,
        evidence: evidence as ReviewEvidence,
      })),
    ),
    ...(data.proposals || []).flatMap((proposal) =>
      proposal.pending.map((evidence) => ({ kind: "proposal" as const, proposal, evidence })),
    ),
  ]
  return rows
    .filter((row) => row.evidence.signal && Number.isFinite(row.evidence.priority))
    .sort((a, b) =>
      a.kind === b.kind
        ? (b.evidence.priority ?? 0) - (a.evidence.priority ?? 0)
        : a.kind === "memory"
          ? -1
          : 1,
    )
}
