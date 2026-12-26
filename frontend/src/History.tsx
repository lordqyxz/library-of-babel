import { useState } from "react"
import { ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react"
import { Slider } from "@/components/ui/slider"
import { Button } from "@/components/ui/button"
import { Ask, type ResearchProps } from "./Research"
import type { Library } from "./desk"

export function History({ settings, library }: { settings: ResearchProps; library: Library }) {
  const [n, setN] = useState(3)
  const rows = library.timeline
  if (!rows.length) return null
  const current = rows[n]
  const y = (value: number) => 156 - (value - 575) * 0.86
  const x = (i: number) => 45 + 170 * i
  return (
    <div className="grid gap-7">
      <div className="rounded-[22px] bg-[#f4f7fa] p-5 sm:p-8">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="font-medium">Meta 2025 财年资本开支 · {current.period}</span>
          <a
            className="flex items-center gap-1 hover:underline"
            href={current.url}
            target="_blank"
            rel="noreferrer"
          >
            核对公告
            <ArrowUpRight size={15} />
          </a>
        </div>
        <div className="mt-5 flex items-baseline gap-3">
          <b className="text-4xl font-medium tracking-tight tabular-nums sm:text-5xl">
            {current.actual ? current.low : current.low + "–" + current.high}
          </b>
          <span className="text-sm">亿美元</span>
        </div>
        <p className="mt-2 text-sm text-neutral-600">{current.change}</p>
        <svg className="my-5 w-full" viewBox="0 -12 770 174" role="img" aria-label="各期指引范围和中点">
          {[600, 650, 700].map((v) => (
            <path key={v} d={"M 0 " + y(v) + " H 770"} stroke="#dbe2e8" strokeDasharray="4 4" />
          ))}
          {rows.slice(0, n + 1).map((r, i) => {
            const prev = rows[i - 1],
              h = y((r.low + r.high) / 2)
            return (
              <g key={r.day}>
                {prev && (
                  <path
                    d={"M " + x(i - 1) + " " + y((prev.low + prev.high) / 2) + " L " + x(i) + " " + h}
                    stroke="#65778b"
                    strokeWidth={2}
                  />
                )}
                {!r.actual && (
                  <rect
                    x={x(i) - 15}
                    y={y(r.high)}
                    width={30}
                    height={y(r.low) - y(r.high)}
                    rx={5}
                    fill="#b2d1f6"
                  />
                )}
                <circle cx={x(i)} cy={h} r={r.actual ? 8 : 5} fill={r.actual ? "#e16828" : "#274a71"} />
                <text x={x(i)} y={y(r.high) - 12} textAnchor="middle" fontSize={18}>
                  {r.actual ? r.low : r.low + "–" + r.high}
                </text>
              </g>
            )
          })}
        </svg>
        <Slider
          aria-label="回放日期"
          value={[n]}
          max={rows.length - 1}
          step={1}
          onValueChange={(v) => setN(v[0])}
          className="mx-auto w-[90%]"
        />
        <div className="mt-2 flex justify-between">
          {rows.map((r, i) => (
            <button
              key={r.day}
              aria-pressed={i === n}
              className="py-2 text-[11px] tabular-nums text-neutral-500 aria-pressed:font-semibold aria-pressed:text-neutral-950 sm:text-sm"
              onClick={() => setN(i)}
            >
              {r.day.slice(2).replaceAll("-", ".")}
            </button>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-2">
          <p className="mr-auto text-sm leading-6">{current.note}</p>
          <Button
            size="icon-sm"
            className="rounded-full"
            variant="outline"
            disabled={!n}
            aria-label="上一期"
            onClick={() => setN(n - 1)}
          >
            <ChevronLeft />
          </Button>
          <Button
            size="icon-sm"
            className="rounded-full"
            variant="outline"
            disabled={n === rows.length - 1}
            aria-label="下一期"
            onClick={() => setN(n + 1)}
          >
            <ChevronRight />
          </Button>
        </div>
      </div>
      <Ask
        {...settings}
        body={{ cutoff: current.day }}
        title={"仅查看 " + current.day + " 前已公布的资料（含当天）"}
        examples={["全年实际支出公布了吗？", "为何追加数据中心投资？", "最新资本开支指引是多少？"]}
      />
      <div>
        <h2 className="mb-2 text-lg font-semibold">当时可见的公告</h2>
        {rows
          .slice(0, n + 1)
          .reverse()
          .map((r) => (
            <a
              className="flex items-center gap-3 border-b py-4 text-sm hover:underline"
              key={r.day}
              href={r.url}
              target="_blank"
              rel="noreferrer"
            >
              <span className="text-muted-foreground">{r.day}</span>
              <span className="mr-auto">Meta · {r.period}</span>
              <ArrowUpRight size={16} />
            </a>
          ))}
        <p className="mt-4 text-xs leading-5 text-muted-foreground">
          教学案例采用五份公告的人工中文摘要。资本开支含融资租赁本金，覆盖全公司业务。本文用公告原始披露日作为截点。
        </p>
      </div>
    </div>
  )
}
