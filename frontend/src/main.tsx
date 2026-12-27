import { useEffect, useMemo, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import {
  ArrowDownWideNarrow,
  ArrowRight,
  Bookmark,
  BookOpenText,
  CalendarDays,
  ChevronDown,
  Clock3,
  Compass,
  FileText,
  Layers,
  Menu,
  PanelLeft,
  Plus,
  RefreshCw,
  Rss,
  Search,
  Settings2,
  SlidersHorizontal,
  Target,
  X,
  Sparkles,
  LibraryBig, Network, MessagesSquare, Boxes, ListChecks, HardDrive, Route
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet"
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { Ask, Research } from "./Research"
import { Vault, ClassicKnowledgeAsk as KnowledgeAsk, SpaceField } from "./Vault"
import { ItemPanel } from "./ItemPanel"
import { RelationMap } from "./RelationMap"
import { Automation } from "./Automation"
import { Compare } from "./Compare"
import { Topics } from "./Topics"
import { Concepts } from "./Concepts"
import { MinimalApp } from "./MinimalApp"
import { spacesOf, type Catalog, type KnowledgeDetail } from "./knowledge"
import { Forecasts } from "./Forecasts"
import { History } from "./History"
import { AddArticle, Preferences, type Prefs } from "./Settings"
import { Daily, SaveButton, StoryView, type CheckResult } from "./Reading"
import {
  request,
  problem,
  fields,
  colors,
  times,
  dateText,
  read,
  keep,
  bjDay,
  type Story,
  type Desk,
  type Library,
  type Sync,
} from "./desk"
import "./style.css"

const sections = [
  { id: "vault", label: "知识库", icon: LibraryBig },
  { id: "topics", label: "研究专题", icon: BookOpenText },
  { id: "concepts", label: "概念沿革", icon: Route },
  { id: "graph", label: "关系图谱", icon: Network },
  { id: "answer", label: "知识问答", icon: MessagesSquare },
  { id: "compare", label: "研究对照", icon: Layers },
  { id: "feed", label: "新闻情报", icon: Compass },
  { id: "ask", label: "新闻问答", icon: Sparkles },
  { id: "saved", label: "我的收藏", icon: Bookmark },
  { id: "forecasts", label: "预测追踪", icon: Target },
  { id: "history", label: "事件回放", icon: Clock3 },
  { id: "research", label: "临时资料", icon: BookOpenText },
  { id: "runs", label: "研究任务", icon: ListChecks },
  { id: "tools", label: "插件管理", icon: Boxes },
] as const
type Page = (typeof sections)[number]["id"]
const route = () => sections.find(s=>s.id===window.location.hash.slice(1).split("/")[0])?.id || "vault"
type Popup = "feeds" | "models" | "add" | "daily" | "date" | null
type Initial = { title: string; source: string; url: string; issued: string } | null
const blank: Library = { embedder: null, generators: [], cloud: [], timeline: [] }

function App() {
  const [catalog,setCatalog]=useState<Catalog>({items:[],archived:[],edges:[]})
  const [catalogError,setCatalogError]=useState(""),[loaded,setLoaded]=useState(false)
  const [panel,setPanel]=useState<string|null|undefined>(),[space,setSpace]=useState("")
  const [capture,setCapture]=useState<Story|null>(null),[destination,setDestination]=useState("默认空间")
  const [saving,setSaving]=useState(false),[saveError,setSaveError]=useState("")
  const [askIds,setAskIds]=useState<string[]|null>(null)
  const [managementOpen,setManagementOpen]=useState(()=>["runs","tools"].includes(route()))
  const [topicReturn,setTopicReturn]=useState("")
  const [topicRefresh,setTopicRefresh]=useState(0)
  const [compareStart,setCompareStart]=useState<{ids:string[];focus:string;question:string}>({ids:[],focus:"",question:""})
  const catalogVersion=useRef(0), libraryVersion=useRef(0), sourcesReady=useRef(false), sourceOpening=useRef(false)
  const [deskLoading,setDeskLoading]=useState(true)
  const [desk, setDesk] = useState<Desk>(),
    [library, setLibrary] = useState<Library>(blank)
  const [options, setOptions] = useState<Prefs>(() => ({
    ...read<Prefs>("prefs", { feeds: [], auto: true, generator: "", method: "hybrid", limit: 3 }),
    generator: "",
    browse: false,
  }))
  const [page, setPage] = useState<Page>(route),
    [popup, setPopup] = useState<Popup>(window.location.hash === "#models" ? "models" : null),
    [side, setSide] = useState(false),
    [collapse, setCollapse] = useState(false)
  const [filter, setFilter] = useState("全部"),
    [range, setRange] = useState("近 7 天"),
    [sort, setSort] = useState("最新发布")
  const [search, setSearch] = useState(""),
    [lang, setLang] = useState("全部语言")
  const [busy, setBusy] = useState(false),
    [fault, setFault] = useState(""),
    [msg, setMsg] = useState(""),
    [limit, setLimit] = useState(16)
  const [saved, setSaved] = useState<Story[]>(() => read("saved", [])),
    [detail, setDetail] = useState<Story | null>(null)
  const [initial, setInitial] = useState<Initial>(null)
  const [check, setCheck] = useState<{ story: Story; result?: CheckResult }>()
  const attempted = useRef(new Set<string>())
  const timer = useRef<number>(0),
    revision = useRef(0),
    dayRef = useRef(bjDay()),
    trigger = useRef(false)
  const searchRef = useRef<HTMLInputElement>(null)
  const nav = sections.find((s) => s.id === page)!
  const newsSection=["feed","ask","saved","history","forecasts"].includes(page)
  const management=page==="tools"||page==="runs"
  const newsBusy=useRef(false)
  const today = desk?.today || bjDay(),
    day = desk?.day || today
  const notify = (s: string) => {
    setMsg(s)
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setMsg(""), 4000)
  }
  const sets = { generator: options.generator, method: options.method, limit: options.limit, notify }

  async function initialRead<T>(path:string, current:()=>boolean):Promise<T>{
    try{return await request<T>(path)}catch(e){
      if(!(e instanceof TypeError)||!current())throw e
      await new Promise<void>(resolve=>window.setTimeout(resolve,500))
      if(!current())throw e
      return request<T>(path)
    }
  }
  async function loadKnowledge(initial=false){
    const id=++catalogVersion.current
    try{
      const result=initial?await initialRead<Catalog>("knowledge",()=>id===catalogVersion.current):await request<Catalog>("knowledge")
      if(id===catalogVersion.current){setCatalog(result);setCatalogError("");setLoaded(true)}
      return result
    }catch(e){if(id===catalogVersion.current)setCatalogError(problem(e))}
  }
  function askItems(ids:string[]){
    setPanel(undefined)
    toPage("answer")
    setAskIds(ids)
  }
  function compareItems(ids:string[], focus="", question=""){
    toPage("compare")
    setCompareStart({ids,focus,question})
  }
  const findSaved=(s:Story, source=catalog)=>[...source.items,...source.archived].find(i=>i.origin==="news:"+s.articles[0].id || (!!s.articles[0].url && i.url===s.articles[0].url))
  async function startCapture(s:Story){
    const current=await loadKnowledge()
    if(!current){notify("无法检查知识库，请重试");return}
    const saved=findSaved(s,current)
    if(saved){setDetail(null);setPanel(saved.id);return}
    setDetail(null);setSaveError("");setDestination(space||"默认空间");setCapture(s)
  }
  async function storeNews(){
    if(!capture||saving)return
    setSaving(true);setSaveError("")
    try{
      const result=await request<{item:KnowledgeDetail}>("knowledge/news",{id:capture.articles[0].id,space:destination})
      await loadKnowledge()
      setCapture(null);setDetail(null);setSpace("");setPanel(result.item.id)
      notify("已将报道摘要和出处保存到知识库")
    }catch(e){setSaveError(problem(e));void loadKnowledge()}finally{setSaving(false)}
  }

  async function refresh(when = dayRef.current, initial = false) {
    const stamp = ++revision.current
    dayRef.current = when
    setDeskLoading(true)
    try {
      const path = "desk?day=" + when
      const data = initial ? await initialRead<Desk>(path,()=>stamp===revision.current) : await request<Desk>(path)
      if (stamp === revision.current) {
        setDesk(data)
        setFault("")
        if (!sourcesReady.current) {
          sourcesReady.current = true
          setOptions(o => {
            const active = o.feeds.filter(id => data.sources.some(s => s.id === id))
            return {...o, feeds: active.length ? active : data.sources.filter(s => s.category !== "财经").map(s => s.id)}
          })
        }
        return data
      }
    } catch (e) {
      if (stamp === revision.current) setFault(problem(e))
    } finally {
      if (stamp === revision.current) setDeskLoading(false)
    }
  }
  async function scan(initial = false) {
    const stamp=++libraryVersion.current
    try {
      const value=initial?await initialRead<Library>("library",()=>stamp===libraryVersion.current):await request<Library>("library")
      if(stamp===libraryVersion.current)setLibrary(value)
    } catch (e) {
      if(stamp===libraryVersion.current)notify(problem(e))
    }
  }
  async function openFeeds(){
    setSide(false)
    if(desk){setPopup("feeds");return}
    if(sourceOpening.current)return
    sourceOpening.current=true
    try{if(await refresh())setPopup("feeds")}
    finally{sourceOpening.current=false}
  }
  async function autoRead(data: Desk, ids: string[]) {
    if (data.day !== data.today) return
    const story = [...data.events, ...data.recent]
      .filter(
        (s) =>
          s.readable &&
          fields.includes(s.topic) &&
          s.articles.every((a) => ids.includes(a.feed)) &&
          !attempted.current.has(s.id),
      )
      .sort((a, b) => b.signal.score - a.signal.score || b.published.localeCompare(a.published))[0]
    if (!story) {
      notify("没有尚未核查的公开研究报道")
      return
    }
    attempted.current.add(story.id)
    setCheck({ story })
    try {
      const result = await request<CheckResult>("investigate", {
        id: story.id,
        day: story.published.slice(0, 10),
        method: options.method,
        feeds: ids,
      })
      setCheck({ story, result })
    } catch (e) {
      setCheck({ story, result: { ok: false, log: [problem(e)] } })
    }
  }
  async function sync(ids = options.feeds, silent = false, browse = options.browse) {
    if (trigger.current) return
    trigger.current = true
    setBusy(true)
    try {
      const result = await request<Sync>("sync", { ids: ids.length ? ids : undefined })
      if (dayRef.current === today) dayRef.current = bjDay()
      const data = await refresh()
      if (!silent || result.errors.length)
        notify(
          "新增 " +
            result.added +
            " 篇报道" +
            (result.errors.length ? "，" + result.errors.length + " 个来源未能更新，已保留原记录。" : ""),
        )
      if (browse && data) await autoRead(data, ids)
    } catch (e) {
      notify(problem(e))
    } finally {
      setBusy(false)
      trigger.current = false
    }
  }
  useEffect(() => {
    void scan(true)
    void loadKnowledge(true)
    void refresh(dayRef.current,true)
    function keydown(e: KeyboardEvent) {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("[role=dialog]")
      ) {
        e.preventDefault()
        toPage("vault")
        window.setTimeout(() => document.getElementById("vault-search")?.focus(), 80)
      }
    }
    const openSettingsLink = () => {
      if (window.location.hash === "#models") setPopup("models")
      else {setPage(route());setDetail(null);setPanel(undefined);setPopup(null);setSide(false)}
    }
    window.addEventListener("keydown", keydown)
    window.addEventListener("hashchange", openSettingsLink)
    return () => {
      revision.current++
      catalogVersion.current++
      libraryVersion.current++
      window.removeEventListener("keydown", keydown)
      window.removeEventListener("hashchange", openSettingsLink)
    }
  }, [])
  useEffect(() => {
    if (popup !== "models" && window.location.hash === "#models")
      window.history.replaceState(null, "", "#"+page)
  }, [popup])
  useEffect(() => {
    if (!newsSection || !options.auto || !options.feeds.length || !desk) {newsBusy.current=false;return}
    if(!newsBusy.current && (!desk.sync || Date.now()-Date.parse(desk.sync.time)>1800000))void sync(options.feeds,true)
    newsBusy.current=true
    const id = setInterval(() => void sync(options.feeds, true), 1800000)
    return () => clearInterval(id)
  }, [options.feeds, options.auto, options.browse, options.method, today,newsSection,!!desk])
  useEffect(()=>{if(management)setManagementOpen(true)},[management])
  useEffect(() => {
    setLimit(16)
  }, [filter, range, lang, page, search, sort, day])
  function toPage(p: Page, topic = "全部") {
    window.history.pushState(null,"","#"+p)
    setTopicReturn("")
    if(["vault","graph","answer","compare"].includes(p))void loadKnowledge()
    if(p==="compare")setCompareStart({ids:[],focus:"",question:""})
    if(p==="answer")setAskIds(null)
    setPage(p)
    setFilter(topic)
    setSide(false)
    setSearch("")
    setLang("全部语言")
    setDetail(null)
    setPanel(undefined)
    setPopup(null)
    window.scrollTo({ top: 0 })
  }
  function chooseDay(date: string) {
    if (!date || date > today) return
    setPopup(null)
    setRange("当日")
    void refresh(date)
  }
  function bookmark(story: Story) {
    const exists = saved.some((e) => e.id === story.id)
    const list = exists ? saved.filter((e) => e.id !== story.id) : [story, ...saved]
    try {
      keep("saved", list)
      setSaved(list)
      notify(exists ? "已取消收藏" : "已加入我的收藏")
    } catch {
      notify("浏览器存储空间不足。")
    }
  }
  const all = useMemo(() => {
    if (page === "saved") return saved
    if (!desk) return []
    return range === "当日" ? desk.events : [...desk.events, ...desk.recent]
  }, [page, desk, saved, range])
  const selected = useMemo(() => {
    const query = search.trim().toLocaleLowerCase()
    const result = all.filter(
      (e) =>
        (filter === "全部" ? page === "saved" || e.topic !== "其他" : e.topic === filter) &&
        (lang === "全部语言" || e.lang === (lang === "中文" ? "zh" : "en")) &&
        (!query ||
          [e.title, e.summary, e.topic, e.signal.stage, ...e.signal.tags, ...e.articles.map((a) => a.source)]
            .join(" ")
            .toLowerCase()
            .includes(query)),
    )
    return result.sort(
      (a, b) =>
        (sort === "研究优先" ? b.signal.score - a.signal.score : 0) || b.published.localeCompare(a.published),
    )
  }, [all, filter, lang, search, sort, page])
  const chosen = useMemo(() => {
    if (page !== "feed" || search || filter === "其他") return null
    const score = (story: Story) =>
      story.signal.score +
      (story.lang === "zh" ? 14 : 0) +
      (story.topic === "具身智能" ? 6 : 0) +
      (story.articles[0].feed === "arxiv_ro" ? 0 : 4) +
      (story.summary.length > 28 ? 8 : 0)
    const choices = selected.filter((e) => e.summary && e.title.length <= 135)
    return choices.sort((a, b) => score(b) - score(a))[0] || selected[0]
  }, [selected, page, search, filter])
  const list = selected.filter((e) => e.id !== chosen?.id)
  const isNews = page === "feed" || page === "saved"
  const marked = (s: Story) => saved.some((e) => e.id === s.id)
  const sourcesError = desk?.sync?.errors.length || 0
  const headerDay =
    dateText(day, true) +
    " · " +
    ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"][
      new Date(day + "T12:00:00").getDay()
    ]
  const sidePanel = (
    <div className="flex h-full flex-col bg-[#f8f8f8] px-3.5 pt-5 pb-4 text-[14px]">
      <div className="mb-8 flex items-center justify-between px-2.5">
        <button aria-label="拾页首页" className="flex items-center gap-2.5" onClick={() => toPage("vault")}>
          <img src="/mark.svg" alt="" className="size-7"/>
          <span className="flex flex-col items-start leading-tight">
            <span className="text-[21px] font-medium tracking-[-.025em]">拾页</span>
            <span aria-hidden="true" className="mt-0.5 whitespace-nowrap text-[11px] font-normal tracking-normal text-neutral-500">Library of Babel</span>
          </span>
        </button>
        <Button
          aria-label="收起侧边栏"
          variant="ghost"
          size="icon-sm"
          className="hidden text-neutral-500 lg:flex"
          onClick={() => setCollapse(true)}
        >
          <PanelLeft />
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <nav className="grid gap-1">
          {sections.filter(s=>!["runs","tools"].includes(s.id)&&(!["ask","saved","history","forecasts"].includes(s.id)||newsSection)).map(({ id, label, icon: Icon }) => (
            <div key={id}>
            {["vault","answer"].includes(id)&&<p className={cn("mb-2 px-3 text-xs text-neutral-500",id!=="vault"&&"mt-6")}>{id==="vault"?"工作空间":id==="answer"?"应用":"管理"}</p>}
            <button
              key={id}
              className={cn(
                "nav-item",
                id === page && "nav-active",
                ["ask","saved","history","forecasts"].includes(id)&&"pl-8! text-[13px]!",
              )}
              aria-current={id === page ? "page" : undefined}
              onClick={() => toPage(id)}
            >
              <Icon />
              {label}
              {id === "saved" && saved.length > 0 && (
                <span className="ml-auto text-xs text-neutral-500">{saved.length}</span>
              )}
            </button>
            </div>
          ))}
        </nav>
      </div>
      <div className="grid gap-1 border-t pt-3">
        <button className="nav-item" aria-expanded={managementOpen} onClick={() => setManagementOpen(v => !v)}>
          <Boxes />管理
          <ChevronDown className={cn("ml-auto transition-transform", managementOpen && "rotate-180")} />
          {sourcesError > 0 && <span aria-label={sourcesError + " 个来源上次未更新"} className="size-1.5 rounded-full bg-amber-500" />}
        </button>
        {managementOpen && <>
          {sections.filter(s => s.id === "runs" || s.id === "tools").map(({ id, label, icon: Icon }) => (
            <button key={id} className={cn("nav-item pl-8!", id === page && "nav-active")}
              aria-current={id === page ? "page" : undefined} onClick={() => toPage(id)}>
              <Icon />{label}
            </button>
          ))}
          <button className="nav-item pl-8!" onClick={() => void openFeeds()}>
            <Rss />订阅来源
            <span className="ml-auto text-xs text-neutral-500">{!desk ? (deskLoading ? "…" : "重试") : options.feeds.length}</span>
          </button>
          <button className="nav-item pl-8!" onClick={() => { setSide(false); setPopup("models") }}>
            <Settings2 />模型与检索
          </button>
        </>}
      </div>
    </div>
  )
  const newForecast = () => {
    if (!detail) return
    const a = detail.articles[0]
    setInitial({ title: a.title, source: a.source, url: a.url, issued: a.published.slice(0, 10) })
    toPage("forecasts")
  }
  return (
    <>
      {!collapse && (
        <aside className="fixed inset-y-0 left-0 z-10 hidden w-[226px] border-r border-neutral-100 lg:block xl:w-[242px]">
          {sidePanel}
        </aside>
      )}
      <Sheet open={side} onOpenChange={setSide}>
        <SheetContent side="left" className="w-[275px] gap-0 border-none p-0">
          <SheetTitle className="sr-only">主菜单</SheetTitle>
          <SheetDescription className="sr-only">导航、来源和设置</SheetDescription>
          {sidePanel}
        </SheetContent>
      </Sheet>
      <main className={cn("min-h-screen min-w-0", !collapse && "lg:ml-[226px] xl:ml-[242px]")}>
        <header className="h-[66px]"><div className="mx-auto flex h-full w-full max-w-[1112px] items-center gap-3 px-5 sm:px-10 lg:px-12 xl:px-14">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            aria-label="展开菜单"
            onClick={() => setSide(true)}
          >
            <Menu />
          </Button>
          {collapse && (
            <Button
              variant="ghost"
              size="icon"
              className="hidden lg:inline-flex"
              aria-label="展开侧边栏"
              onClick={() => setCollapse(false)}
            >
              <PanelLeft />
            </Button>
          )}
          <span className="text-base font-medium sm:hidden">拾页</span>
          {!newsSection&&<><span className="hidden items-center gap-2.5 text-[13px] text-neutral-500 sm:flex">{management?"管理":page==="vault"||page==="graph"||page==="topics"||page==="concepts"?"工作空间":"应用"}<span className="text-neutral-300">/</span><span className="text-neutral-800">{nav.label}</span></span>
            <button className="ml-auto flex items-center gap-2 rounded-full px-2.5 py-2 text-xs text-neutral-500 hover:bg-muted" onClick={()=>setPopup("models")} title="配置模型和检索"><HardDrive size={15}/>{options.generator||"本机 · 仅摘录"}<ChevronDown size={14}/></button></>}
          {newsSection&&desk && (
            <button
              className="hidden items-center gap-2 text-sm text-neutral-500 hover:text-black sm:flex"
              onClick={() => setPopup("date")}
            >
              <CalendarDays size={16} />
              {headerDay}
              <ChevronDown size={14} />
            </button>
          )}
          {newsSection&&<div className="ml-auto flex items-center gap-1 sm:gap-2">
            <span className="mr-1 hidden text-xs text-neutral-500 md:inline">
              {busy ? "正在更新来源…" : desk?.sync ? "更新于 " + desk.sync.time.slice(11, 16) : "尚未更新"}
            </span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="刷新订阅"
              className="rounded-full"
              title="刷新订阅"
              onClick={() => sync()}
              disabled={busy}
            >
              <RefreshCw className={busy ? "animate-spin" : ""} />
            </Button>
            <Button
              variant="outline"
              className="rounded-full border-neutral-200"
              onClick={() => setPopup("add")}
            >
              <Plus />
              收录
            </Button>
            <Button className="rounded-full px-4!" onClick={() => setPopup("daily")} disabled={!desk}>
              <FileText />
              研究日报
            </Button>
          </div>}
        </div></header>
        <div className="mx-auto w-full max-w-[1112px] px-5 pt-5 pb-24 sm:px-10 sm:pt-8 lg:px-12 xl:px-14">
          {catalogError&&<div role="alert" className="mb-5 flex items-center gap-3 rounded-xl bg-amber-50 p-4 text-sm">{catalogError}<Button variant="outline" onClick={()=>void loadKnowledge()}>重新加载知识库</Button></div>}
          {newsSection&&fault && (
            <div className="mb-5 flex items-center gap-3 rounded-xl bg-amber-50 p-4 text-sm">
              {fault}
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  void refresh()
                }}
              >
                重试
              </Button>
            </div>
          )}
          {page==="topics"&&<h1 className="sr-only">研究专题</h1>}
          {page!=="vault"&&page!=="topics"&&page!=="concepts"&&<div className="mb-6 flex flex-wrap items-center justify-between gap-4 sm:mb-8">
            <h1 className="text-[30px] leading-[1.2] font-medium tracking-[-0.025em] sm:text-[32px]">
              {nav.label}
            </h1>
            {isNews && (
              <label className="flex h-10 w-[46%] min-w-36 items-center gap-2 rounded-full border border-neutral-200 px-3.5 text-sm text-neutral-500 focus-within:border-neutral-500 sm:w-[250px]">
                <Search className="size-4 shrink-0" />
                <input
                  className="min-w-0 flex-1 text-neutral-900 outline-none! placeholder:text-neutral-400"
                  aria-label="搜索标题、来源或标签"
                  placeholder="搜索动态"
                  ref={searchRef}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {search ? (
                  <button aria-label="清空搜索" onClick={() => setSearch("")}>
                    <X size={15} />
                  </button>
                ) : (
                  <kbd className="hidden text-[11px] text-neutral-400 sm:inline">Ctrl K</kbd>
                )}
              </label>
            )}
            {newsSection && !isNews && page !== "history" && (
              <Button className="rounded-full" variant="outline" onClick={() => setPopup("date")}>
                <CalendarDays />
                {day}
              </Button>
            )}
          </div>}
          {page==="vault"&&loaded&&<Vault catalog={catalog} open={setPanel} space={space} setSpace={setSpace} refresh={async()=>{await loadKnowledge()}} ask={askItems} compare={ids=>compareItems(ids)} notify={notify} news={desk?[...desk.events,...desk.recent].filter(s=>fields.includes(s.topic)).sort((a,b)=>b.signal.score-a.signal.score):[]} goNews={()=>toPage("feed")} story={setDetail}/>}
          {page==="answer"&&loaded&&<KnowledgeAsk catalog={catalog} ids={askIds??catalog.items.slice(0,100).map(i=>i.id)} choose={setAskIds} open={setPanel} settings={sets} back={()=>toPage("vault")}/>}
          {topicReturn&&(page==="answer"||page==="compare")&&<Button className="mb-5 rounded-full" size="sm" variant="ghost" onClick={()=>{const back=topicReturn;toPage("topics");window.history.replaceState(null,"",back)}}>← 返回专题</Button>}
          {page==="concepts"&&<Concepts open={setPanel} compare={compareItems} notify={notify} refreshToken={topicRefresh}/>}
          {page==="topics"&&<Topics open={setPanel} ask={ids=>{const back=window.location.hash;askItems(ids);setTopicReturn(back)}} compare={(ids,focus,question)=>{const back=window.location.hash;compareItems(ids,focus,question);setTopicReturn(back)}} refreshKnowledge={async()=>{await loadKnowledge()}} refreshToken={topicRefresh} notify={notify}/>}
          {page==="compare"&&loaded&&<Compare key={JSON.stringify(compareStart)} catalog={catalog} initialIds={compareStart.ids} initialFocus={compareStart.focus} initialQuestion={compareStart.question} method={options.method} generator={options.generator} refresh={async()=>{await loadKnowledge()}} openVault={()=>toPage("vault")} notify={notify}/>}
          {page==="graph"&&loaded&&<RelationMap catalog={catalog} open={setPanel} ask={askItems}/>}
          {(page==="runs"||page==="tools")&&<Automation catalog={catalog} feeds={options.feeds} mode={page} notify={notify} refresh={async()=>{await loadKnowledge()}} openVault={()=>toPage("vault")}/>}
          {options.browse && page === "feed" && day === today && check && (
            <button
              type="button"
              onClick={() => setDetail(check.story)}
              className="mb-5 flex w-full items-center gap-2 rounded-xl bg-neutral-50 px-4 py-3 text-left text-sm hover:bg-neutral-100"
            >
              <BookOpenText size={16} className="shrink-0" />
              <span className="shrink-0">
                {!check.result ? "正在浏览" : check.result.ok ? "查看自动核查" : "核查已停止"}
              </span>
              <span className="truncate text-neutral-500">{check.story.title}</span>
              <ArrowRight size={16} className="ml-auto shrink-0" />
            </button>
          )}
          {isNews && (
            <div className="mb-6 flex flex-wrap items-center justify-between gap-y-3">
              <div className="-ml-1 flex flex-wrap gap-1">
                {["全部", ...fields, ...(page === "feed" ? ["其他"] : [])].map((t) => (
                  <button
                    key={t}
                    aria-pressed={filter === t}
                    onClick={() => setFilter(t)}
                    className="rounded-full px-3.5 py-2 text-[13px] font-medium text-neutral-600 transition-colors hover:bg-neutral-100 aria-pressed:bg-neutral-900 aria-pressed:text-white sm:px-4 sm:text-sm"
                  >
                    {t}
                  </button>
                ))}
              </div>
              <div className="flex gap-1">
                {page === "feed" && (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="sm" className="rounded-full font-normal">
                        <CalendarDays />
                        {range === "当日" ? (day === today ? "今天" : day) : range}
                        <ChevronDown />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem
                        onSelect={() => {
                          setRange("当日")
                          void refresh(today)
                        }}
                      >
                        今天
                      </DropdownMenuItem>
                      <DropdownMenuItem
                        onSelect={() => {
                          setRange("近 7 天")
                          void refresh(today)
                        }}
                      >
                        近 7 天
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => setPopup("date")}>指定日期</DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rounded-full font-normal"
                      aria-label="按语言筛选"
                    >
                      <SlidersHorizontal />
                      {lang === "全部语言" ? "语言" : lang}
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {["全部语言", "中文", "英文"].map((t) => (
                      <DropdownMenuItem key={t} onSelect={() => setLang(t)}>
                        {t}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
          )}
          {!desk && !fault && (
            <div className="grid gap-6">
              <Skeleton className="h-65 rounded-2xl" />
              <Skeleton className="h-28" />
              <Skeleton className="h-28" />
            </div>
          )}
          {desk && isNews && (
            <>
              {chosen && (
                <article className="feature">
                  <button
                    onClick={() => setDetail(chosen)}
                    aria-label={"阅读 " + chosen.title}
                    className="group relative block w-full overflow-hidden rounded-[18px] bg-[#d5e7f2]"
                  >
                    <img
                      className="aspect-[1.5] w-full object-cover transition-transform duration-500 group-hover:scale-[1.025]"
                      src="/cover.png"
                      alt="栏目插画，机械手托起橙色球体"
                    />
                    <span className="absolute right-3 bottom-3 rounded-full bg-white/80 px-2.5 py-1 text-[10px] text-neutral-600">
                      栏目配图
                    </span>
                  </button>
                  <div className="flex min-w-0 flex-col items-start justify-center">
                    <div className="flex items-center gap-2 text-[13px] font-medium">
                      <i className="size-2 rounded-full" style={{ background: colors[chosen.topic] }} />
                      {range === "近 7 天" ? "本周精选" : "当日精选"}
                      <span className="text-neutral-300">/</span>
                      <span className="font-normal text-neutral-500">{chosen.topic}</span>
                    </div>
                    <button
                      onClick={() => setDetail(chosen)}
                      className="mt-3 text-left hover:text-neutral-600"
                    >
                      <h2 className="line-clamp-3 text-[23px] leading-[1.37] font-semibold tracking-[-.025em] xl:text-[27px]">
                        {chosen.title}
                      </h2>
                    </button>
                    <p className="mt-3 line-clamp-3 text-[14px] leading-[1.8] text-neutral-600">
                      {chosen.summary || chosen.signal.check}
                    </p>
                    <div className="mt-3 text-xs text-neutral-500">
                      {chosen.articles[0].source}　·　{dateText(chosen.published)}
                    </div>
                    <div className="mt-4 flex items-center gap-3">
                      <Button onClick={() => setDetail(chosen)} className="rounded-full px-4!">
                        查看分析
                        <ArrowRight />
                      </Button>
                      <SaveButton saved={marked(chosen)} onClick={() => bookmark(chosen)} />
                    </div>
                  </div>
                </article>
              )}
              {!selected.length ? (
                <div className="my-10 rounded-2xl border border-dashed py-14 text-center">
                  <Layers className="mx-auto mb-4 text-neutral-400" size={30} />
                  <h2 className="font-medium">
                    {busy ? "正在收录研究动态" : page === "saved" ? "暂无匹配的收藏" : "当前范围没有匹配报道"}
                  </h2>
                  <p className="my-3 text-sm text-neutral-500">
                    {page === "saved"
                      ? "在报道旁点书签，可以稍后回看。"
                      : "试试近 7 天、切换方向，或手动补充来源。"}
                  </p>
                  <Button
                    className="rounded-full"
                    variant="outline"
                    onClick={() => {
                      toPage("feed")
                      setRange("近 7 天")
                      void refresh(today)
                    }}
                  >
                    查看近 7 天
                  </Button>
                </div>
              ) : null}
              {list.length > 0 && (
                <section className={cn("mt-8", chosen && "mt-11")}>
                  <div className="flex items-center justify-between border-b pb-3">
                    <h2 className="text-lg font-semibold tracking-tight">
                      {search
                        ? "搜索结果"
                        : page === "saved"
                          ? "已收藏"
                          : sort === "最新发布"
                            ? "最新收录"
                            : "研究优先"}{" "}
                      <span className="ml-1 text-sm font-normal text-neutral-400">{list.length}</span>
                    </h2>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          className="rounded-full text-sm font-normal text-neutral-600"
                          variant="ghost"
                          size="sm"
                        >
                          <ArrowDownWideNarrow />
                          {sort}
                          <ChevronDown />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        {["最新发布", "研究优先"].map((t) => (
                          <DropdownMenuItem key={t} onSelect={() => setSort(t)}>
                            {t}
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                  {list.slice(0, limit).map((s) => (
                    <article key={s.id} className="flex items-start gap-2 border-b py-5 sm:gap-6 sm:py-6">
                      <button onClick={() => setDetail(s)} className="group min-w-0 flex-1 text-left">
                        <div className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-neutral-500 sm:text-[13px]">
                          <i className="size-1.5 rounded-full" style={{ background: colors[s.topic] }} />
                          <span className="text-neutral-700">{s.topic}</span>
                          <span className="text-neutral-300">·</span>
                          {s.articles[0].source}
                          <span className="text-neutral-300">·</span>
                          {times(s)}
                          {s.articles.length > 1 && <span> · {s.articles.length} 篇来源</span>}
                        </div>
                        <h3 className="text-[17px] leading-[1.5] font-semibold tracking-[-.018em] transition-colors group-hover:text-neutral-500 sm:text-[19px]">
                          {s.title}
                        </h3>
                        {s.summary && s.summary !== s.title && (
                          <p className="mt-1.5 line-clamp-2 text-sm leading-[1.8] text-neutral-500">
                            {s.summary}
                          </p>
                        )}
                        <div className="mt-3 flex flex-wrap gap-1.5 text-xs text-neutral-600">
                          {s.previous && (
                            <span className="tag bg-emerald-50! text-emerald-800">{s.status}</span>
                          )}
                          {s.signal.stage !== "待核实" && <span className="tag">{s.signal.stage}</span>}
                          {s.signal.tags.slice(0, 3).map((t) => (
                            <span className="tag" key={t}>
                              {t}
                            </span>
                          ))}
                        </div>
                      </button>
                      <SaveButton saved={marked(s)} onClick={() => bookmark(s)} />
                    </article>
                  ))}
                  {list.length > limit && (
                    <Button
                      variant="outline"
                      className="mx-auto mt-6 flex rounded-full"
                      onClick={() => setLimit(limit + 16)}
                    >
                      加载更多
                      <ChevronDown />
                    </Button>
                  )}
                </section>
              )}
            </>
          )}
          {desk && page === "ask" && (
            <div className="grid gap-5">
              <div className="flex items-center gap-1 text-sm">
                {["当日", "近 7 天"].map((v) => (
                  <Button
                    key={v}
                    variant={v === range ? "default" : "ghost"}
                    className="rounded-full"
                    onClick={() => setRange(v)}
                  >
                    {v}
                  </Button>
                ))}
              </div>
              <Ask
                {...sets}
                title="从所选时段的研究报道中查找证据"
                body={{ newsDay: day, week: range === "近 7 天" }}
                examples={[
                  "世界模型如何帮助机器人控制？",
                  "哪些研究提到了真机实验？",
                  "自动驾驶有哪些新进展？",
                ]}
              />
              <p className="text-sm leading-6 text-muted-foreground">
                仅检索所选期间已收录的物理 AI、具身智能和 AI 前沿标题与摘要。结果可展开对照三种检索排名。
              </p>
            </div>
          )}
          {desk && page === "forecasts" && (
            <Forecasts
              items={desk.forecasts}
              day={day}
              onChange={async () => {
                await refresh()
              }}
              notify={notify}
              initial={initial}
              onConsumed={() => setInitial(null)}
            />
          )}
          {page === "history" && <History settings={sets} library={library} />}
          {page === "research" && <Research {...sets} />}
        </div>
      </main>
      {panel!==undefined&&<ItemPanel key={panel||"new"} itemId={panel} items={catalog.items} edges={catalog.edges} spaces={spacesOf(catalog.items)} initialSpace={space||"默认空间"} onClose={()=>setPanel(undefined)} onChanged={async()=>{await loadKnowledge();if(page==="topics"||page==="concepts")setTopicRefresh(v=>v+1)}} onAsk={id=>{const back=page==="topics"?window.location.hash:"";askItems([id]);if(back)setTopicReturn(back)}} onCompare={id=>{const back=page==="topics"?window.location.hash:"";compareItems([id],id);if(back)setTopicReturn(back)}} onOpen={setPanel} notify={notify}/>}
      {detail && (
        <StoryView
          capture={()=>void startCapture(detail)}
          inLibrary={!!findSaved(detail)}
          key={detail.id}
          settings={sets}
          automatic={options.browse && check?.story.id === detail.id ? check.result : undefined}
          close={() => setDetail(null)}
          story={detail}
          saved={marked(detail)}
          save={() => bookmark(detail)}
          track={newForecast}
          openSettings={() => { setDetail(null); setPopup("models") }}
          refresh={async () => {
            setSaved((prev) => {
              const next = prev.filter((s) => s.id !== detail.id)
              keep("saved", next)
              return next
            })
            await refresh()
          }}
        />
      )}
      {capture&&<Dialog open onOpenChange={v=>{if(!v&&!saving)setCapture(null)}}><DialogContent>
        <DialogTitle>存入知识库</DialogTitle>
        <DialogDescription>保存主报道的摘要、链接、日期和研究标签。网页核查片段不会写入。</DialogDescription>
        <p className="line-clamp-3 text-sm font-medium">{capture.title}</p>
        <SpaceField space={destination} setSpace={setDestination} catalog={catalog}/>
        {saveError&&<p role="alert" className="text-sm text-red-700">{saveError}</p>}
        <div className="flex justify-end gap-2"><Button variant="outline" disabled={saving} onClick={()=>setCapture(null)}>取消</Button><Button disabled={saving||!destination.trim()} onClick={storeNews}>确认保存</Button></div>
      </DialogContent></Dialog>}
      {desk && (popup === "feeds" || popup === "models") && (
        <Preferences
          desk={desk}
          library={library}
          value={options}
          mode={popup}
          close={() => setPopup(null)}
          rescan={() => scan()}
          apply={(v) => {
            setOptions(v)
            keep("prefs", { ...v, generator: "", browse: false })
            if (popup === "feeds") {
              setCheck(undefined)
              void sync(v.feeds, false, !!v.browse)
            } else notify("已更新检索设置")
            setPopup(null)
          }}
        />
      )}
      {desk && popup === "daily" && <Daily desk={desk} settings={sets} close={() => setPopup(null)} />}
      {desk && popup === "add" && (
        <AddArticle
          desk={desk}
          close={() => setPopup(null)}
          done={(date) => {
            chooseDay(date)
            toPage("feed")
            notify("已收录。未识别研究方向时可在“其他”查看。")
          }}
        />
      )}
      {desk && popup === "date" && (
        <Dialog
          open
          onOpenChange={(v) => {
            if (!v) setPopup(null)
          }}
        >
          <DialogContent className="sm:max-w-sm">
            <DialogTitle>选择日期</DialogTitle>
            <DialogDescription>按北京时间查看当日归档、研究日报和截至当天的预测状态。</DialogDescription>
            <form
              className="flex items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                chooseDay(String(new FormData(e.currentTarget).get("day")))
              }}
            >
              <Input type="date" name="day" aria-label="查看日期" required max={today} defaultValue={day} />
              <Button className="rounded-full">查看</Button>
            </form>
            <div className="grid max-h-60 overflow-auto">
              {[...new Set([today, ...Object.keys(desk.days)])]
                .sort()
                .reverse()
                .map((d) => (
                  <button
                    key={d}
                    onClick={() => chooseDay(d)}
                    className="flex justify-between rounded-lg p-2.5 text-sm hover:bg-muted"
                  >
                    <span>
                      {d}
                      {d === today ? " · 今天" : ""}
                    </span>
                    <span className="text-muted-foreground">{desk.days[d] || 0} 篇原始报道</span>
                  </button>
                ))}
            </div>
          </DialogContent>
        </Dialog>
      )}
      {msg && (
        <div
          role="status"
          className="fixed bottom-6 left-1/2 z-100 w-max max-w-[90vw] -translate-x-1/2 rounded-2xl bg-neutral-900 px-5 py-3 text-sm text-white shadow-lg"
        >
          {msg}
        </div>
      )}
    </>
  )
}
createRoot(document.getElementById("root")!).render(new URLSearchParams(location.search).get("classic") === "1" ? <App /> : <MinimalApp />)
