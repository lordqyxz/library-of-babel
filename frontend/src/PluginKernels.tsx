import { useEffect, useState } from "react"
import { problem, request } from "./desk"

type Kernel = "native" | "pi" | "dsh" | "deep"
type Tool = {
  id: string
  title: string
  enabled: boolean
  kernel?: Kernel
  piAvailable?: boolean
  dshAvailable?: boolean
  deepAvailable?: boolean
}
type Runtime = { tools: Tool[] }

export function PluginKernels() {
  const [tools, setTools] = useState<Tool[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const load = async () => {
    setLoading(true)
    setError("")
    try {
      setTools((await request<Runtime>("runtime")).tools)
    } catch (e) {
      setError(`读取插件内核失败：${problem(e)}`)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    void load()
  }, [])
  const change = async (id: string, kernel: Kernel) => {
    setLoading(true)
    setError("")
    try {
      setTools((await request<Runtime>("runtime/kernel", { id, kernel })).tools)
    } catch (e) {
      setError(`切换失败：${problem(e)}`)
    } finally {
      setLoading(false)
    }
  }
  const switchable = tools.filter((tool) => tool.kernel !== undefined)
  return (
    <details className="border-t border-neutral-200 py-4 text-sm">
      <summary className="cursor-pointer font-medium">插件内核</summary>
      <p className="mt-3 text-neutral-500">
        领域研究和主动研究可切换工具循环。其余插件切换单次模型调用方式。
      </p>
      {error && (
        <p role="alert" className="mt-2 text-red-700">
          {error}{" "}
          <button type="button" className="underline" onClick={() => void load()}>
            重试
          </button>
        </p>
      )}
      {!loading && !error && !switchable.length && <p className="mt-3 text-neutral-500">暂无可切换的插件。</p>}
      {switchable.map((tool) => (
        <label key={tool.id} className="mt-3 flex items-center justify-between gap-4">
          <span>
            {tool.title}
            {!tool.enabled && <span className="ml-2 text-neutral-500">已停用</span>}
          </span>
          <select
            aria-label={`${tool.title}内核`}
            className="rounded-md border border-neutral-200 bg-background px-2 py-1"
            disabled={loading}
            value={tool.kernel}
            onChange={(event) => void change(tool.id, event.target.value as Kernel)}
          >
            <option value="native">拾页</option>
            <option value="pi" disabled={!tool.piAvailable}>
              Pi{!tool.piAvailable ? "（未安装）" : ""}
            </option>
            <option value="dsh" disabled={!tool.dshAvailable}>
              DSH{!tool.dshAvailable ? "（未安装）" : ""}
            </option>
            {tool.deepAvailable !== undefined && (
              <option value="deep" disabled={!tool.deepAvailable}>
                Deep Agents{!tool.deepAvailable ? "（未安装）" : ""}
              </option>
            )}
          </select>
        </label>
      ))}
    </details>
  )
}
