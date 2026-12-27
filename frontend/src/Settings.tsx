import { useCallback, useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import {
  Dialog,
  DialogTitle,
  DialogHeader,
  DialogContent,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog"
import { ChevronDown, ExternalLink, KeyRound, RefreshCw } from "lucide-react"
import { cloudName, fields, problem, request, type Desk, type Library } from "./desk"
export type Prefs = {
  method: string
  generator: string
  limit: number
  feeds: string[]
  auto: boolean
  browse?: boolean
}
export function Choice({
  value,
  items,
  change,
  label,
  disabled,
}: {
  value: string
  items: [string, string][]
  change: (v: string) => void
  label: string
  disabled?: boolean
}) {
  return (
    <Select value={value} onValueChange={change} disabled={disabled}>
      <SelectTrigger aria-label={label} className="w-full min-w-0 rounded-xl shadow-none">
        <SelectValue />
      </SelectTrigger>
      <SelectContent className="rounded-xl">
        {items.map(([key, name]) => (
          <SelectItem key={key} value={key}>
            {name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

const providers = {
  openai: { name: "OpenAI", model: "gpt-4.1-mini" },
  deepseek: { name: "DeepSeek", model: "deepseek-flash" },
}
type Provider = keyof typeof providers

function ProviderKeys({
  current,
  library,
  busy,
  setBusy,
  rescan,
  choose,
}: {
  current: string
  library: Library
  busy: boolean
  setBusy: (value: boolean) => void
  rescan: () => Promise<void>
  choose: (name: string) => void
}) {
  const storage = library.credentialStorage
  const registered = library.generators.includes(current)
  const [provider, setProvider] = useState<Provider>(
    cloudName(current) === "DeepSeek" ||
      (!cloudName(current) && storage?.saved.includes("deepseek") && !storage.saved.includes("openai"))
      ? "deepseek"
      : "openai",
  )
  const [remember, setRemember] = useState(true)
  const persist = storage?.available && remember
  const saved = storage?.saved.includes(provider)
  const unreadable = storage?.unreadable.includes(provider)
  const temporary = storage?.temporary.includes(provider)
  const [expanded, setExpanded] = useState(() => window.location.hash === "#models")
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")
  const [models, setModels] = useState<{ models: string[]; configured: string; available: boolean } | null>(
    null,
  )
  const [nextModel, setNextModel] = useState("")
  const requestVersion = useRef(0)
  const modelInput = useRef<HTMLInputElement>(null)
  const password = useRef<HTMLInputElement>(null)
  const selected = providers[provider]
  const configured = library.cloud.find((name) => cloudName(name) === selected.name)
  const defaultModel = configured?.slice(selected.name.length + " · ".length) || selected.model

  useEffect(() => {
    const openKeys = () => {
      if (window.location.hash !== "#models") return
      setExpanded(true)
      requestAnimationFrame(() => password.current?.closest("details")?.scrollIntoView({ block: "nearest" }))
    }
    openKeys()
    window.addEventListener("hashchange", openKeys)
    return () => window.removeEventListener("hashchange", openKeys)
  }, [])

  const resetModelOptions = useCallback(() => {
    requestVersion.current++
    setModels(null)
    setNextModel("")
  }, [])

  useEffect(() => {
    resetModelOptions()
    return () => {
      requestVersion.current++
    }
  }, [current, provider, registered, resetModelOptions])

  async function listModels() {
    if (busy || provider !== "openai" || cloudName(current) !== "OpenAI" || !registered) return
    const token = ++requestVersion.current
    setBusy(true)
    setNotice("")
    setError("")
    try {
      const result = await request<{ models: string[]; configured: string; available: boolean }>(
        "knowledge/models",
        { generator: current },
      )
      if (token !== requestVersion.current) return
      if (
        !Array.isArray(result.models) ||
        typeof result.configured !== "string" ||
        typeof result.available !== "boolean" ||
        !result.models.every((model) => typeof model === "string" && model.length > 0)
      )
        throw Error("invalid")
      setModels(result)
      setNextModel("")
    } catch {
      if (token === requestVersion.current) {
        setModels(null)
        setError("未能读取可用模型，请检查配置和服务后重试。")
      }
    } finally {
      setBusy(false)
    }
  }

  async function switchModel() {
    if (
      busy ||
      !models ||
      !nextModel ||
      !models.models.includes(nextModel) ||
      provider !== "openai" ||
      !registered ||
      cloudName(current) !== "OpenAI"
    )
      return
    const token = ++requestVersion.current
    setBusy(true)
    setError("")
    setNotice("")
    let switched = false
    try {
      const result = await request<{ name: string }>("knowledge/model/switch", {
        generator: current,
        model: nextModel,
      })
      if (token !== requestVersion.current) return
      if (typeof result.name !== "string" || !result.name.startsWith("OpenAI · ")) throw Error("invalid")
      switched = true
      choose(result.name)
      await rescan()
      setNotice("模型已切换，请点击「应用设置」使用。")
    } catch {
      if (token === requestVersion.current || switched)
        setError(
          switched ? "模型已切换，但列表刷新失败，请重新打开设置检查。" : "未能切换模型，请检查配置后重试。",
        )
    } finally {
      setBusy(false)
    }
  }

  function erase() {
    if (password.current) password.current.value = ""
  }

  async function configure(action: "load" | "clear" | "forget") {
    if (busy) return
    const clear = action !== "load"
    const forget = action === "forget"
    if (
      forget &&
      !window.confirm(`删除此电脑上已保存的 ${selected.name} 密钥？这也会清除本次载入的密钥，环境变量不受影响。`)
    )
      return
    const key = clear ? "" : password.current?.value.trim() || ""
    erase()
    setNotice("")
    setError("")
    const model = modelInput.current?.value.trim() || ""
    if (!clear) {
      if (!model || /^sk-/i.test(model) || model === key) {
        if (modelInput.current) modelInput.current.value = defaultModel
        setError("请检查模型名，密钥只能填在下方的密码框。")
        return
      }
      if (!key) {
        setError("请填写 " + selected.name + " 的 API 密钥。")
        return
      }
      if (provider === "deepseek" && /^sk-(proj|svcacct)-/.test(key)) {
        setError("这是 OpenAI 项目密钥，请切换到 OpenAI 或填写 DeepSeek 密钥。")
        return
      }
    }
    setBusy(true)
    let updated = false
    try {
      if (clear) {
        await request("provider", { provider, clear: true, ...(forget && { forget: true }) })
        resetModelOptions()
        updated = true
        await rescan()
        if (cloudName(current) === selected.name) choose("")
        setNotice(
          forget
            ? `已删除 ${selected.name} 的已保存密钥，并清除本次配置。环境变量不受影响。`
            : `已清除 ${selected.name} 临时密钥。` + (saved ? "" : "环境变量中的配置仍可使用。"),
        )
      } else {
        const { name } = await request<{ name: string }>("provider", {
          provider,
          model,
          key,
          ...(persist && { remember: true }),
        })
        // 即使型号不变，新密钥的可用模型也可能不同。
        resetModelOptions()
        updated = true
        await rescan()
        choose(name)
        const status = persist ? "已保存并载入" : "已载入"
        setNotice(`${status} ${selected.name}，尚未验证密钥。点击「应用设置」选用该模型。`)
      }
    } catch {
      // 只显示固定文案，避免异常响应把提交的内容带回页面。
      if (updated) setError("配置已更新，但状态刷新失败。请重新扫描模型。")
      else if (forget) setError("未能删除已保存的密钥，请检查 Windows 凭据管理器后重试。")
      else if (clear) setError("未能清除密钥，请检查本机服务后重试。")
      else if (persist) setError("保存失败，请检查模型名、密钥和 Windows 凭据管理器后重试。")
      else setError("载入失败，请检查本机服务、模型名和密钥是否完整。")
    } finally {
      erase()
      setBusy(false)
    }
  }

  return (
    <details
      className="group border-y py-3"
      open={expanded}
      onToggle={(e) => {
        setExpanded(e.currentTarget.open)
        if (!e.currentTarget.open) erase()
      }}
    >
      <summary className="flex list-none items-center gap-2 font-medium">
        <KeyRound size={16} />
        配置云端 API
        <ChevronDown size={16} className="ml-auto transition-transform group-open:rotate-180" />
      </summary>
      <form
        autoComplete="off"
        className="mt-3 grid min-w-0 gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          void configure("load")
        }}
      >
        <div className="grid min-w-0 gap-3 sm:grid-cols-[145px_minmax(0,1fr)]">
          <div className="grid gap-1.5">
            <span>服务商</span>
            <Choice
              label="服务商"
              value={provider}
              disabled={busy}
              items={[
                ["openai", "OpenAI"],
                ["deepseek", "DeepSeek"],
              ]}
              change={(v) => {
                erase()
                setProvider(v === "deepseek" ? "deepseek" : "openai")
                setError("")
                setNotice("")
              }}
            />
          </div>
          <label className="grid min-w-0 gap-1.5">
            模型名
            <Input
              key={provider + ":" + defaultModel}
              ref={modelInput}
              defaultValue={defaultModel}
              spellCheck={false}
              autoComplete="off"
              disabled={busy}
              maxLength={128}
            />
          </label>
        </div>
        {unreadable && (
          <p role="alert" className="text-xs leading-5 text-amber-800">
            无法读取已保存的 {selected.name} 密钥。请检查 Windows 凭据管理器，或重新保存密钥。
          </p>
        )}
        {(temporary || saved) && (
          <p className="text-xs leading-5 text-muted-foreground [overflow-wrap:anywhere]">
            {configured || selected.name} ·{" "}
            {temporary
              ? "仅本次使用" + (saved ? "，已保存的配置仍保留" : "")
              : "密钥已保存，重启服务后自动载入"}
          </p>
        )}
        <label className="grid gap-1.5">
          {selected.name} API 密钥
          <Input
            ref={password}
            type="password"
            autoComplete="off"
            spellCheck={false}
            disabled={busy}
            placeholder={
              saved && persist
                ? "输入新密钥以替换已保存的密钥"
                : provider === "openai" ? "粘贴 OpenAI Platform 密钥" : "粘贴 DeepSeek 密钥"
            }
          />
        </label>
        {storage?.available && (
          <label className="flex items-center gap-2">
            <Checkbox
              checked={remember}
              onCheckedChange={(value) => setRemember(value === true)}
              disabled={busy}
            />
            在此电脑上记住密钥
          </label>
        )}
        <p className="text-xs leading-5 text-muted-foreground">
          {!storage?.available && "此处无法使用 Windows 凭据管理器。"}
          {!persist && saved && "不会覆盖已保存的密钥。"}
          {persist
            ? "密钥仅保存在当前用户的 Windows 凭据管理器中。"
            : "临时密钥仅存于本机服务内存，重启服务即清除。"}
          载入时不会请求云端。
        </p>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={busy} size="sm" className="rounded-full">
            {persist ? (saved || unreadable ? "替换已保存的密钥" : "保存并载入") : "载入本次服务"}
          </Button>
          {(temporary || !storage?.available) && (
            <Button
              type="button"
              disabled={busy}
              size="sm"
              variant="ghost"
              className="rounded-full"
              onClick={() => void configure("clear")}
            >
              清除临时密钥
            </Button>
          )}
          {storage?.available && (saved || unreadable) && (
            <Button
              type="button"
              disabled={busy}
              size="sm"
              variant="ghost"
              className="rounded-full text-destructive"
              onClick={() => void configure("forget")}
            >
              删除已保存的密钥
            </Button>
          )}
        </div>
        {provider === "openai" && cloudName(current) === "OpenAI" && registered && (
          <div className="grid gap-2 border-t pt-3">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="w-fit rounded-full"
              disabled={busy}
              onClick={() => void listModels()}
            >
              查看可用模型
            </Button>
            <p className="text-xs text-muted-foreground">点击后向 OpenAI 查询模型列表。</p>
            {models && (
              <>
                <p className="text-xs text-muted-foreground">
                  当前模型 {models.configured}
                  {models.available ? " 可用。" : " 当前不可用，请选择可用模型。"}
                </p>
                {models.models.length ? (
                  <>
                    <label className="grid gap-1.5 text-xs">
                      可用模型
                      <select
                        aria-label="可用模型"
                        value={nextModel}
                        disabled={busy}
                        onChange={(e) => setNextModel(e.target.value)}
                        className="h-9 w-full rounded-xl border bg-background px-3 text-sm"
                      >
                        <option value="">选择模型</option>
                        {models.models.map((model) => (
                          <option key={model} value={model}>
                            {model}
                          </option>
                        ))}
                      </select>
                    </label>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="w-fit rounded-full"
                      disabled={busy || !nextModel || nextModel === models.configured}
                      onClick={() => void switchModel()}
                    >
                      切换模型
                    </Button>
                  </>
                ) : (
                  <p className="text-xs text-muted-foreground">未发现可用模型。</p>
                )}
              </>
            )}
          </div>
        )}
        {busy && (
          <p role="status" className="text-xs text-muted-foreground">
            正在更新本机服务…
          </p>
        )}
        {notice && (
          <p role="status" className="text-xs leading-5 text-emerald-800">
            {notice}
          </p>
        )}
        {error && (
          <p role="alert" className="text-xs leading-5 text-red-700">
            {error}
          </p>
        )}
      </form>
    </details>
  )
}

export function Preferences({
  close,
  mode,
  value,
  desk,
  library,
  apply,
  rescan,
}: {
  close: () => void
  mode: "feeds" | "models"
  value: Prefs
  desk: Desk
  library: Library
  apply: (p: Prefs) => void
  rescan: () => Promise<void>
}) {
  const [form, setForm] = useState(value)
  const [configuring, setConfiguring] = useState(false)
  const update = (v: Partial<Prefs>) => setForm((f) => ({ ...f, ...v }))
  const feeds = mode === "feeds"
  return (
    <Dialog
      open
      onOpenChange={(v) => {
        if (!v) close()
      }}
    >
      <DialogContent className="sm:max-w-[500px]">
        <DialogHeader>
          <DialogTitle>{feeds ? "订阅来源" : "模型与检索"}</DialogTitle>
          <DialogDescription>
            {feeds
              ? "订阅时收录所选来源的标题、摘要与链接。关闭来源后保留已收录的内容。"
              : "向量计算始终在本机完成。只有主动选择生成模型并提交分析时才会调用它。"}
          </DialogDescription>
        </DialogHeader>
        {feeds ? (
          <div>
            <label className="mb-3 flex items-center justify-between gap-3 rounded-xl bg-muted p-3.5 text-sm">
              页面打开时每 30 分钟刷新
              <Switch checked={form.auto} onCheckedChange={(auto) => update({ auto })} />
            </label>
            <label className="mb-3 flex items-center justify-between gap-3 rounded-xl border p-3.5 text-sm">
              <span>
                刷新后自动核查一条重点进展
                <span className="mt-1 block text-xs leading-5 text-neutral-500">
                  本次打开期间，从近 7
                  天所选来源中挑选。独立浏览器只读访问，最多尝试两个网页，不调用生成模型。回看历史日期时暂停。
                </span>
              </span>
              <Switch
                aria-label="自动核查一条重点进展"
                checked={!!form.browse}
                onCheckedChange={(browse) => update({ browse })}
              />
            </label>
            <div className="max-h-[48dvh] space-y-2 overflow-y-auto pr-2">
              {Array.from(new Set(desk.sources.map((s) => s.category))).map((c) => (
                <div key={c}>
                  <h4 className="pt-2 text-xs text-neutral-500">{c}</h4>
                  {desk.sources
                    .filter((s) => s.category === c)
                    .map((s) => {
                      const error = desk.sync?.errors.find((e) => e.id === s.id)?.error
                      const count = desk.sync?.counts[s.id]
                      return (
                        <div
                          key={s.id}
                          className="flex items-center gap-3 border-b py-3 text-sm last:border-0"
                        >
                          <div className="mr-auto">
                            <a
                              href={s.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 hover:underline"
                            >
                              {s.name}
                              <ExternalLink size={12} />
                            </a>
                            {error && <p className="text-xs text-amber-700">{error}</p>}
                          </div>
                          <span className="text-xs text-neutral-500">
                            {s.lang === "zh" ? "中文" : "英文"}
                            {count !== undefined && " · " + count + " 条"}
                          </span>
                          <Switch
                            aria-label={s.name}
                            checked={form.feeds.includes(s.id)}
                            onCheckedChange={(v) =>
                              update({
                                feeds: v ? [...form.feeds, s.id] : form.feeds.filter((k) => k !== s.id),
                              })
                            }
                          />
                        </div>
                      )
                    })}
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="grid min-w-0 gap-4 text-sm">
            <div className="flex items-center justify-between rounded-xl bg-muted px-4 py-3">
              <span>{library.embedder ? "BGE-M3 · 本机向量检索可用" : "未连接 BGE-M3，使用 BM25"}</span>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="重新扫描模型"
                onClick={rescan}
                disabled={configuring}
              >
                <RefreshCw />
              </Button>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-2">
                <span>检索方法</span>
                <Choice
                  label="检索方法"
                  value={form.method}
                  change={(method) => update({ method })}
                  items={[
                    ["hybrid", "混合排序"],
                    ["vector", "向量检索"],
                    ["bm25", "关键词 · BM25"],
                  ]}
                />
              </div>
              <div className="space-y-2">
                <span>候选片段</span>
                <Choice
                  label="候选片段"
                  value={String(form.limit)}
                  change={(n) => update({ limit: +n })}
                  items={[1, 3, 5, 8].map((n) => ["" + n, "前 " + n + " 条"])}
                />
              </div>
            </div>
            <div className="space-y-2">
              <span>生成模型</span>
              <Choice
                label="生成模型"
                disabled={configuring}
                value={form.generator || "none"}
                change={(v) => update({ generator: v === "none" ? "" : v })}
                items={[
                  ["none", "关闭 · 只看证据和摘录"],
                  ...library.generators.map((n): [string, string] => [n, n]),
                ]}
              />
            </div>
            <p className="text-sm leading-6 text-muted-foreground">
              {cloudName(form.generator)
                ? "提交时会将问题、摘要或相关片段发送给 " + cloudName(form.generator) + "。"
                : form.generator
                  ? "问题和相关片段只发往本机模型服务。"
                  : "无需生成模型即可订阅、筛选、检索和导出。"}
            </p>
            <ProviderKeys
              current={form.generator}
              library={library}
              busy={configuring}
              setBusy={setConfiguring}
              rescan={rescan}
              choose={(generator) => update({ generator })}
            />
            <details className="text-sm">
              <summary>本机模型与环境变量</summary>
              <p className="mt-2 text-sm leading-6 text-muted-foreground [overflow-wrap:anywhere]">
                自动识别本机 Ollama 生成模型。其他本机服务可在启动前设置 LOCAL_BASE_URL 与 LOCAL_MODEL。
                使用环境变量时，OpenAI 对应 OPENAI_API_KEY 和 OPENAI_MODEL，DeepSeek 对应 DEEPSEEK_API_KEY 和
                DEEPSEEK_MODEL。修改后重启本机服务。请勿将密钥粘贴到提问框。
              </p>
            </details>
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" className="rounded-full" onClick={close}>
            取消
          </Button>
          <Button
            className="rounded-full"
            disabled={configuring || (feeds && !form.feeds.length)}
            onClick={() => apply(form)}
          >
            {feeds ? "保存并刷新" : "应用设置"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function AddArticle({
  desk,
  close,
  done,
}: {
  desk: Desk
  close: () => void
  done: (day: string) => void
}) {
  const [topic, setTopic] = useState("auto"),
    [lang, setLang] = useState("zh"),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false)
  return (
    <Dialog
      open
      onOpenChange={(o) => {
        if (!o) close()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>收录报道</DialogTitle>
          <DialogDescription>
            录入订阅源外的论文或新闻。只保存你填写的内容，不自动请求链接。
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid min-w-0 gap-4 text-sm"
          onSubmit={async (e) => {
            e.preventDefault()
            const row = Object.fromEntries(new FormData(e.currentTarget))
            setBusy(true)
            try {
              await request("article/add", { ...row, lang, topic: topic === "auto" ? "" : topic })
              done(String(row.published).slice(0, 10))
            } catch (e) {
              setError(problem(e))
            } finally {
              setBusy(false)
            }
          }}
        >
          <label className="grid gap-1.5">
            报道标题
            <Input name="title" required maxLength={400} />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="grid gap-1.5">
              来源名称
              <Input name="source" required maxLength={100} />
            </label>
            <label className="grid min-w-0 gap-1.5">
              发布日期
              <Input name="published" type="date" max={desk.today} defaultValue={desk.day} required />
            </label>
          </div>
          <label className="grid gap-1.5">
            原文链接
            <Input name="url" type="url" placeholder="https://…" />
          </label>
          <label className="grid gap-1.5">
            内容摘要
            <Textarea
              name="summary"
              className="min-h-24 max-h-40 resize-y rounded-xl"
              maxLength={5000}
              required
              placeholder="粘贴摘要、实验结果或引用片段"
            />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <Choice
              label="研究方向"
              items={[["auto", "自动识别方向"], ...fields.map((f): [string, string] => [f, f])]}
              value={topic}
              change={setTopic}
            />
            <Choice
              label="语言"
              items={[
                ["zh", "中文"],
                ["en", "英文"],
              ]}
              value={lang}
              change={setLang}
            />
          </div>
          <label className="grid gap-1.5">
            事件标识（可选）
            <Input name="thread" maxLength={150} placeholder="同一研究的多次进展可填相同标识" />
          </label>
          {error && (
            <p role="alert" className="text-sm text-red-700">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={busy} className="rounded-full">
              确认收录
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
