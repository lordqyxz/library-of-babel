import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from "react"
import { ArrowRight, ArrowUpRight, BookOpen, Check, ChevronDown, FileText, FileUp, FolderOpen, LoaderCircle, MessageCircle, Newspaper, NotebookPen, Plus, Search, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Dialog, DialogContent, DialogTitle, DialogHeader, DialogFooter, DialogDescription } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { cn } from "@/lib/utils"
import { Ask, type ResearchProps } from "./Research"
const Conversation = lazy(() => import("./Conversation").then(module => ({default: module.Conversation})))
import { type Catalog, type KnowledgeItem, kinds, spacesOf } from "./knowledge"
import { checkFileSize, problem, request, dateText, type Story } from "./desk"

const icons={note:NotebookPen,file:FileText,news:Newspaper}

export function SpaceField({space, setSpace, catalog}:{space:string;setSpace:(s:string)=>void;catalog:Catalog}){
 return <label className="grid gap-2 text-sm">保存到空间
   <Input value={space} onChange={e=>setSpace(e.target.value)} maxLength={64} placeholder="选择或新建空间" list="knowledge-spaces"/>
   <datalist id="knowledge-spaces">{spacesOf(catalog.items).map(s=><option key={s} value={s}/>)}</datalist>
 </label>
}

type Props={
 catalog:Catalog; open:(id:string|null)=>void; refresh:()=>Promise<void>; notify:(s:string)=>void
 ask:(ids:string[])=>void; compare:(ids:string[])=>void; news:Story[]; goNews:()=>void; story:(s:Story)=>void
 space:string; setSpace:(s:string)=>void; minimal?:boolean;onAdd?:()=>void; onStudy?:()=>void; scoped?:boolean; headerActions?:ReactNode
}

export function Vault({catalog,open,refresh,notify,ask,compare,news,goNews,story,space,setSpace,minimal,onAdd,onStudy,scoped,headerActions}:Props){
 const [filter,setFilter]=useState("all"),[search,setSearch]=useState(""),[limit,setLimit]=useState(35)
 const [checked,setChecked]=useState<string[]>([]),[samples,setSamples]=useState(false)
 const [files,setFiles]=useState<File[]>([]),[target,setTarget]=useState("默认空间"),[busy,setBusy]=useState(false),[errors,setErrors]=useState<string[]>([])
 const ref=useRef<HTMLInputElement>(null)
 const [matches,setMatches]=useState<{key:string; ids:string[]}|null>(null)
 const [searchError,setSearchError]=useState("")
 const query=search.trim()
 const activeFilter=scoped&&filter==="archived"?"all":filter
 const searchKey=activeFilter==="archived"?"1":"0"
 useEffect(()=>{
  if(!query){setMatches(null);setSearchError("");return}
  let active=true
  setMatches(null);setSearchError("")
  const timer=window.setTimeout(()=>{
   void request<{ids:string[]}>("knowledge/search?q="+encodeURIComponent(query)+"&archived="+searchKey)
    .then(result=>{if(active)setMatches({key:query+"\0"+searchKey,ids:result.ids})})
    .catch(e=>{if(active)setSearchError(problem(e))})
  },200)
  return ()=>{active=false;window.clearTimeout(timer)}
 },[query,searchKey,catalog])
 const matched=matches?.key===query+"\0"+searchKey?new Set(matches.ids):null
 const all=activeFilter==="archived"?catalog.archived:catalog.items
 const list=all.filter(i=>(!space||i.space===space)&&(activeFilter==="all"||activeFilter==="archived"||i.kind===activeFilter)&&
  (!query||!!matched?.has(i.id)))
 const ids=list.filter(i=>checked.includes(i.id)&&!i.archived).map(i=>i.id)
 const initial=!catalog.items.length&&!catalog.archived.length
 const visible=new Set([...catalog.items,...catalog.archived].map(i=>i.origin))
 const suggestions=news.filter(s=>!visible.has("news:"+s.articles[0].id)).slice(0,3)
 useEffect(()=>{setLimit(35);setChecked([])},[space,activeFilter,search,scoped])
 useEffect(()=>{if(scoped&&filter==="archived")setFilter("all")},[scoped,filter])
 function toggle(id:string){
   if(!checked.includes(id)&&checked.length>=100){notify("一次最多选择 100 条");return}
   setChecked(old=>old.includes(id)?old.filter(k=>k!==id):[...old,id])
 }
 async function example(){
  setSamples(true)
  try{const r=await request<{added:number}>("knowledge/samples",{});await refresh();setSpace("");setFilter("all");setSearch("");notify("已加入 "+r.added+" 条机器人研究示例")}
  catch(e){notify(problem(e))}finally{setSamples(false)}
 }
 async function upload(){
   setBusy(true)
   const failed:File[]=[],messages:string[]=[]
   for(const f of files){
     try{
       checkFileSize(f)
       const url="/api/knowledge/import?name="+encodeURIComponent(f.name)+"&space="+encodeURIComponent(target.trim())
       const res=await fetch(url,{method:"POST",headers:{"X-Lab":"1"},body:f})
       if(!res.ok)throw Error((await res.json()).error||"未能导入")
     }catch(e){failed.push(f);messages.push(f.name+" · "+problem(e))}
   }
   const added=files.length-failed.length
   setFiles(failed);setErrors(messages);setBusy(false)
   if(added){setSpace("");setFilter("all");setSearch("");await refresh();notify("已保存 "+added+" 份文件的文字和页码")}
 }
 return <>
  <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
    <h1 className={minimal?"text-[28px] leading-[36px] font-semibold":"text-[30px] leading-tight font-medium tracking-tight sm:text-[32px]"}>知识库</h1>
    {minimal&&headerActions&&<div className="flex min-w-0 flex-wrap items-center gap-2">{headerActions}</div>}
    {!minimal&&<div className="flex gap-2">
    <input ref={ref} className="hidden" type="file" multiple accept=".pdf,.md,.txt" onChange={e=>{setFiles(Array.from(e.target.files||[]));setTarget(space||"默认空间");setErrors([]);e.target.value=""}}/>
    <Button variant="outline" className="rounded-full" onClick={()=>ref.current?.click()}><FileUp/>导入文件</Button>
    <Button className="rounded-full" onClick={()=>open(null)}><Plus/>新建笔记</Button>
    </div>}
  </div>
  {initial&&!minimal&&<div className="mb-7 border-y border-neutral-200 py-5"><div className="flex flex-wrap items-center justify-between gap-4"><div><p className="font-medium">从资料开始</p><p className="mt-1 text-sm leading-6 text-neutral-500">导入文件、新建笔记，或试用机器人研究示例。</p></div><Button variant="outline" className="rounded-full" onClick={example} disabled={samples}>{samples?<LoaderCircle className="animate-spin"/>:null}导入示例资料<ArrowRight/></Button></div></div>}
  <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
   <div className={minimal?"flex flex-wrap gap-6":"flex flex-wrap gap-1"}>
    {Object.entries({all:"全部",...kinds,...(minimal&&scoped?{}:{archived:"已归档"})}).map(([k,v])=>
     <button key={k} className={minimal?cn("border-b-2 px-0 py-2 text-sm transition-colors",activeFilter===k?"border-neutral-800 font-medium text-neutral-900":"border-transparent text-neutral-500 hover:text-neutral-900"):cn("rounded-full px-3 py-1.5 text-sm transition-colors",activeFilter===k?"bg-neutral-900 text-white":"text-neutral-600 hover:bg-neutral-100")} aria-pressed={activeFilter===k} onClick={()=>setFilter(k)}>{v}</button>)}
   </div>
   <div className="flex max-w-full items-center gap-2">
    <DropdownMenu><DropdownMenuTrigger asChild><Button className="max-w-[128px] rounded-full font-normal" size="sm" variant="ghost"><FolderOpen/><span className="truncate">{space||"全部空间"}</span><ChevronDown/></Button></DropdownMenuTrigger>
    <DropdownMenuContent align="end" className="max-h-[45vh] max-w-[290px]">{["",...spacesOf([...catalog.items,...catalog.archived])].map(s=><DropdownMenuItem key={s} onSelect={()=>setSpace(s)}><span className="truncate">{s||"全部空间"}</span>{s===space&&<Check className="ml-auto"/>}</DropdownMenuItem>)}</DropdownMenuContent></DropdownMenu>
    <label className="flex h-9 min-w-0 items-center gap-2 rounded-full border px-3 text-sm text-neutral-500"><Search size={15}/><input id="vault-search" className="w-32 min-w-0 text-neutral-900 outline-none!" placeholder="搜索知识库" aria-label="搜索知识库" value={search} onChange={e=>setSearch(e.target.value)}/>{search&&<button aria-label="清除搜索" onClick={()=>setSearch("")}><X size={15}/></button>}</label>
   </div>
  </div>
  {searchError?<p role="alert" className="border-y py-8 text-sm text-red-700">搜索失败：{searchError}</p>:query&&!matched?<p role="status" className="border-y py-8 text-sm text-neutral-500">正在搜索知识库…</p>:list.length>0?<div>
   <div className="flex min-h-12 flex-wrap items-center gap-2 border-y px-2 py-2 text-xs text-neutral-500">
   {activeFilter!=="archived"&&<Checkbox aria-label="选择当前列表" checked={ids.length===Math.min(100,list.length)?true:ids.length?"indeterminate":false} onCheckedChange={()=>setChecked(ids.length?[]:list.slice(0,100).map(i=>i.id))}/>}
   {ids.length?<><span>已选 {ids.length} 条</span><button onClick={()=>setChecked([])} className="underline">清空</button></>:<span>{list.length} 条资料 · 最近更新</span>}
   {ids.length>=2&&ids.length<=4&&<Button size="sm" variant="outline" className="rounded-full" onClick={()=>compare(ids)}>研究对照</Button>}
   {activeFilter!=="archived"&&<Button size="sm" variant={ids.length?"default":"outline"} className="ml-auto rounded-full" onClick={()=>ask(ids.length?ids:list.slice(0,100).map(i=>i.id))}><MessageCircle/>{ids.length?"向选中资料提问":list.length>100?"向前 100 条提问":"向这些资料提问"}</Button>}
   </div>
   {list.slice(0,limit).map(i=>{
     const Icon=icons[i.kind]
     return <div className="group flex items-center gap-3 border-b px-2 py-4 hover:bg-neutral-50" key={i.id}>
       {!i.archived&&<Checkbox aria-label={"选择 "+i.title} checked={checked.includes(i.id)} onCheckedChange={()=>toggle(i.id)}/>}
       <button onClick={()=>open(i.id)} className="flex min-w-0 flex-1 items-start gap-3 text-left sm:gap-4">
       <span className={cn("mt-1 hidden size-10 shrink-0 place-items-center rounded-xl sm:grid","bg-neutral-100 text-neutral-600")}><Icon size={20}/></span>
       <span className="min-w-0 flex-1"><span className="line-clamp-2 leading-6 font-medium tracking-[-.015em] [overflow-wrap:anywhere]">{i.title}</span>
        <span className="mt-1 block truncate text-[13px] text-neutral-500">{i.excerpt}</span>
        <span className="mt-2 flex flex-wrap items-center gap-2 text-xs text-neutral-500"><span className="max-w-[180px] truncate">{kinds[i.kind]} · {i.space}</span>{i.tags.slice(0,3).map(t=><span key={t} className="max-w-28 truncate rounded-md bg-neutral-100 px-2 py-0.5">{t}</span>)}</span>
       </span>
       <span className="mt-1 hidden shrink-0 text-xs text-neutral-500 md:block">{dateText(i.updated)}　v{i.revision}</span>
       <ArrowUpRight size={18} className="mt-1 shrink-0 text-neutral-400 group-hover:text-black"/>
       </button></div>})}
    {list.length>limit&&<Button className="mx-auto mt-6 flex rounded-full" variant="outline" onClick={()=>setLimit(limit+35)}>加载更多</Button>}
  </div>:initial&&!search&&activeFilter==="all"&&!space&&minimal&&scoped?<div className="border-t py-16 text-center text-sm text-neutral-500">当前关注暂无资料。可以从动态收录，或在知识库中关联已有资料。</div>:initial&&!search&&activeFilter==="all"&&!space&&minimal?(
   <div className="border-t py-24 text-center">
    <p className="text-neutral-700">还没有资料</p>
    <p className="mt-2 text-sm text-neutral-500">让拾页帮你查找公开资料，或用自己的文件和笔记提问。</p>
    <div className="mt-5 flex justify-center gap-2">
     {onStudy && <Button onClick={onStudy}>从问题开始</Button>}
     <Button variant="outline" onClick={onAdd}>添加资料</Button>
    </div>
   </div>
  ):initial&&!search&&activeFilter==="all"&&!space?<section className="mt-7">
    <div className="flex items-center justify-between border-b pb-3"><h2 className="text-base font-semibold">来自新闻情报</h2><Button size="sm" variant="ghost" className="rounded-full font-normal" onClick={goNews}>浏览全部<ArrowRight/></Button></div>
    {suggestions.map(s=><button key={s.id} className="group flex w-full items-center gap-4 border-b py-5 text-left" onClick={()=>story(s)}>
      <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-[#f5f5f4]"><Newspaper size={19}/></span>
      <span className="min-w-0 flex-1"><span className="mb-1 block text-xs text-neutral-500">{s.articles[0].source}　·　{dateText(s.published)}　·　{s.topic}</span><span className="line-clamp-2 font-medium group-hover:underline">{s.title}</span></span><ArrowUpRight size={18} className="text-neutral-500"/>
    </button>)}
    {!suggestions.length&&<p className="py-6 text-sm leading-6 text-neutral-500">这里会展示订阅中的近期研究。打开报道后，可将其保存到知识库。</p>}
  </section>:<div className="border-y py-16 text-center text-sm text-neutral-500">{activeFilter==="archived"&&!search?"这个范围暂时没有归档资料。":"没有匹配的资料。"}<button className="ml-2 underline" onClick={()=>{setSearch("");setFilter("all");setSpace("")}}>查看全部资料</button></div>}
  <Dialog open={files.length>0} onOpenChange={v=>{if(!v&&!busy)setFiles([])}}><DialogContent>
    <DialogHeader><DialogTitle>导入知识库</DialogTitle><DialogDescription>保存文字和原页码，原文件留在原处。文本型 PDF 每份上限 40 MiB，TXT 和 Markdown 每份上限 10 MiB。</DialogDescription></DialogHeader>
    <div className="max-h-36 overflow-y-auto text-sm">{files.map((f,i)=><div key={i} className="truncate py-1">{f.name}</div>)}</div>
    <SpaceField space={target} setSpace={setTarget} catalog={catalog}/>
    {errors.length>0&&<p role="alert" className="max-h-28 overflow-auto text-sm text-red-700 [overflow-wrap:anywhere]">{errors.join("　")}</p>}
    <DialogFooter><Button variant="outline" disabled={busy} onClick={()=>setFiles([])}>取消</Button><Button disabled={busy||!target.trim()} onClick={upload}>{busy&&<LoaderCircle className="animate-spin"/>}导入 {files.length} 份资料</Button></DialogFooter>
  </DialogContent></Dialog>
 </>
}

export function KnowledgeAsk(props: React.ComponentProps<typeof Conversation>){
 return <Suspense fallback={<p role="status" className="text-sm text-neutral-500">正在加载问答…</p>}><Conversation {...props}/></Suspense>
}

export function ClassicKnowledgeAsk({catalog,ids,choose,open,back,settings,initialQuery,initialGenerate,backLabel}:{catalog:Catalog;ids:string[];choose:(v:string[])=>void;open:(id:string)=>void;back:()=>void;settings:ResearchProps;initialQuery?:string;initialGenerate?:boolean;backLabel?:string}){
 const [keyword,setKeyword]=useState("")
 const [picker,setPicker]=useState(false)
 const selected=catalog.items.filter(i=>ids.includes(i.id))
 const keyList=selected.map(i=>i.id)
 const examples=selected.some(i=>i.origin.startsWith("sample:"))?["哪些研究比较了仿真和真机的结果？","抓取动作发生偏移后怎样修正？"]:[]
 const versions=Object.fromEntries(selected.map(i=>[i.id,i.revision]))
 return <section className="max-w-[860px]">
   <div className="mb-5 rounded-2xl border px-4 py-3">
    <div className="flex flex-wrap items-center gap-2">
      <FolderOpen size={17}/><strong className="mr-auto text-sm font-medium">已选 {selected.length} / {catalog.items.length} 条知识</strong>
      <Button variant="ghost" size="sm" className="rounded-full" onClick={back}>{backLabel||"返回知识库"}</Button>
      {catalog.items.length>0&&<Button variant="outline" size="sm" className="rounded-full" onClick={()=>setPicker(!picker)}>{picker?"完成选择":"更改范围"}<ChevronDown/></Button>}
    </div>
    {picker?<div className="pt-4">
      <Input placeholder="搜索标题或空间" value={keyword} onChange={e=>setKeyword(e.target.value)}/>
      <div className="mt-2 max-h-56 overflow-y-auto">
      {catalog.items.filter(i=>(i.title+i.space).toLowerCase().includes(keyword.toLowerCase())).map(i=><label key={i.id} className="flex cursor-pointer items-center gap-3 rounded-lg p-2 text-sm hover:bg-neutral-50">
       <Checkbox checked={ids.includes(i.id)} disabled={!ids.includes(i.id)&&keyList.length>=100} onCheckedChange={()=>choose(ids.includes(i.id)?keyList.filter(k=>k!==i.id):[...keyList,i.id])}/>
       <span className="min-w-0 flex-1 truncate">{i.title}</span><span className="max-w-36 truncate text-xs text-neutral-500">{i.space}</span>
      </label>)}</div>
      <Button size="sm" variant="ghost" onClick={()=>choose(keyList.length?[]:catalog.items.slice(0,100).map(i=>i.id))}>{keyList.length?"清空选择":"选择前 100 条"}</Button></div>:
      <div className="mt-2 flex flex-wrap gap-2">{selected.slice(0,5).map(i=><button key={i.id} onClick={()=>open(i.id)} className="max-w-56 truncate rounded-lg bg-neutral-100 px-2.5 py-1.5 text-xs hover:bg-neutral-200">{i.title}</button>)}{selected.length>5&&<span className="self-center text-xs">另有 {selected.length-5} 份</span>}</div>}
    {!catalog.items.length&&<p className="mt-2 text-sm text-neutral-500">在知识库新建笔记、导入文件或保存新闻后即可提问。</p>}
   </div>
   <Ask {...settings} initialQuery={initialQuery} initialGenerate={initialGenerate} title="" onOpenItem={open} knowledgeSources={Object.fromEntries(selected.map(i=>[i.id,i.source]))} body={{knowledge:true,keys:keyList,versions}} examples={examples}/>
  </section>
}
