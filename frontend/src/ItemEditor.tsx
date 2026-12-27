import { useId } from "react"
import { FolderOpen, Hash } from "lucide-react"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import type { KnowledgeDetail } from "./knowledge"

export function draftFor(item: KnowledgeDetail | null, initialSpace: string) {
  return {
    title: item?.title ?? "",
    text: item?.kind === "note" ? item.pages.map((page) => page.text).join("\n\n") : "",
    space: item?.space || initialSpace || "默认空间",
    tags: item?.tags.join("，") ?? "",
    published: item?.kind === "file" ? (item.published || "").slice(0, 10) : "",
  }
}

export type Draft = ReturnType<typeof draftFor>

export function tagsOf(text: string) {
  const labels = new Map<string, string>()
  for (const entry of text.split(/[,，、;；\n]/)) {
    const tag = entry.trim().replace(/^#+/, "").trim()
    const key = tag.toLowerCase()
    if (tag && !labels.has(key)) labels.set(key, tag)
  }
  return [...labels.values()]
}

export function validateDraft(draft: Draft, note: boolean) {
  if (!draft.title.trim()) return "请填写标题。"
  if (Array.from(draft.title.trim()).length > 400) return "标题不能超过 400 字。"
  if (Array.from(draft.space.trim()).length > 64) return "空间名不能超过 64 字。"
  const tags = tagsOf(draft.tags)
  if (tags.length > 20) return "每份材料最多添加 20 个标签。"
  if (tags.some((tag) => Array.from(tag).length > 32)) return "每个标签不能超过 32 字。"
  if (note && !draft.text.trim()) return "请填写笔记正文。"
  if (note && Array.from(draft.text).length > 50000) return "笔记超过 5 万字，请拆分后保存。"
  return ""
}

type EditorProps = {
  draft: Draft
  update: (draft: Draft) => void
  spaces: string[]
  note: boolean
  file?: boolean
  save: () => void
  busy: boolean
}

export function ItemEditor({ draft, update, spaces, note, file, save, busy }: EditorProps) {
  const list = useId()
  const tags = tagsOf(draft.tags)
  return (
    <form
      id="knowledge-edit"
      onSubmit={(event) => {
        event.preventDefault()
        save()
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.nativeEvent.isComposing) {
          event.preventDefault()
          event.currentTarget.requestSubmit()
        }
      }}
    >
      <fieldset disabled={busy} className="grid min-w-0 gap-6">
        <Textarea
          aria-label="标题"
          autoFocus
          required
          rows={1}
          value={draft.title}
          onChange={(e) => update({ ...draft, title: e.target.value.replace(/[\r\n]+/g, " ") })}
          placeholder="输入标题"
          className="min-h-10 resize-none rounded-none border-0 p-0 text-2xl leading-snug font-semibold tracking-tight shadow-none placeholder:text-neutral-400 focus-visible:ring-0 md:text-[28px]"
        />
        <div className="grid min-w-0 gap-4 text-sm sm:grid-cols-[2fr_3fr]">
          <label className="grid min-w-0 gap-2">
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <FolderOpen size={14} />
              空间
            </span>
            <Input
              list={list}
              autoComplete="off"
              value={draft.space}
              onChange={(e) => update({ ...draft, space: e.target.value })}
              placeholder="选择或输入新空间"
              className="rounded-xl shadow-none"
            />
            <datalist id={list}>
              {[...new Set(["默认空间", ...spaces])].map((name) => (
                <option key={name} value={name} />
              ))}
            </datalist>
          </label>
          <label className="grid min-w-0 gap-2">
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Hash size={14} />
              标签
            </span>
            <Input
              value={draft.tags}
              onChange={(e) => update({ ...draft, tags: e.target.value })}
              placeholder="用逗号分隔多个标签"
              className="rounded-xl shadow-none"
            />
          </label>
        </div>
        {file && (
          <label className="grid max-w-xs gap-2 text-sm">
            <span className="text-xs text-muted-foreground">发表日期（可选）</span>
            <Input
              type="date"
              aria-label="发表日期"
              value={draft.published}
              onChange={(e) => update({ ...draft, published: e.target.value })}
              className="rounded-xl shadow-none"
            />
            <span className="text-xs text-muted-foreground">按原始来源填写；留空表示日期未知。</span>
          </label>
        )}
        {tags.length > 0 && (
          <div className="-mt-2 flex flex-wrap gap-1.5">
            {tags.slice(0, 20).map((tag) => (
              <span
                key={tag}
                className="rounded-md bg-[#f0f2ed] px-2 py-1 text-xs text-[#536248] [overflow-wrap:anywhere]"
              >
                {tag}
              </span>
            ))}
            {tags.length > 20 && <span className="text-xs text-red-700">最多 20 个标签</span>}
          </div>
        )}
        {note ? (
          <div className="border-t pt-5">
            <Textarea
              required
              aria-label="笔记正文"
              placeholder="在这里写下你的想法…"
              value={draft.text}
              onChange={(e) => update({ ...draft, text: e.target.value })}
              className="min-h-[38dvh] resize-none rounded-none border-0 p-0 leading-8 shadow-none focus-visible:ring-0 md:text-base"
            />
          </div>
        ) : (
          <p className="border-t pt-4 text-sm leading-6 text-muted-foreground">
            可以修改标题、空间与标签，收录时的正文和来源会保留。
          </p>
        )}
      </fieldset>
    </form>
  )
}
