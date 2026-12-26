import { useEffect, useState } from "react"
import { Check, ChevronDown, Clock3, LoaderCircle, Play, RefreshCw, Settings2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Switch } from "@/components/ui/switch"
import { Choice } from "./Settings"
import { SpaceField } from "./Vault"
import { fields, problem, request } from "./desk"
import type {Activity, Catalog} from "./knowledge"

const state:Record<string,string>={running:"执行中",done:"已完成",failed:"失败",cancelled:"已取消",skipped:"已跳过",pending:"等待中"}
type Props={catalog:Catalog; feeds:string[]; refresh:()=>Promise<void>; mode:"tools"|"runs"; notify:(s:string)=>void; openVault:()=>void}
export function Automation({catalog,feeds,refresh,mode,notify,openVault}:Props){
 const [data,setData]=useState<Activity>({tools:[],runs:[]}),[failure,setFailure]=useState("")
 const [pending,setPending]=useState(""),[modal,setModal]=useState(false),[topic,setTopic]=useState("具身智能")
 const [space,setSpace]=useState("默认空间"),[limit,setLimit]=useState("3"),[sync,setSync]=useState(false)
 const [started,setStarted]=useState(""),[expanded,setExpanded]=useState("")
 const running=data.runs.some(r=>r.status==="running")
 async function load(){
   try{setData(await request<Activity>("runtime"));setFailure("")}catch(e){setFailure(problem(e))}
 }
 useEffect(()=>{void load()},[mode])
 useEffect(()=>{
   if(!running&&!started)return
   const id=window.setInterval(load,1400)
   return ()=>window.clearInterval(id)
 },[running,started])
 useEffect(()=>{
   const run=data.runs.find(r=>r.id===started)
   if(!run||run.status==="running")return
   void refresh();setStarted("");notify(run.status==="done"?run.steps.at(-1)?.summary||"任务已完成":run.error||"任务已停止")
 },[data.runs,started])
 async function act(action:string,payload:object){
   setPending(action);setFailure("")
   try{
     const r=await request<{id?:string}>("runtime/"+action,payload)
     if(action==="collect"&&r.id){setExpanded(r.id);setStarted(r.id);setModal(false)}
     if(action==="cancel")notify("将在当前步骤结束后停止，已完成操作保留。")
     await load()
   }catch(e){setFailure(problem(e))}
   finally{setPending("")}
 }
 const disabled=data.tools.filter(t=>!t.enabled).map(t=>t.id)
 return <div className="text-sm">
  {failure&&!modal&&<p role="alert" className="mb-4 text-red-700">{failure}</p>}
  {mode==="tools"?<>
    <p className="mb-6 text-sm leading-6 text-neutral-500">这些工具由知识库和应用共享。关闭可选插件会阻止后续调用，已有知识仍可查阅。</p>
    {data.tools.map(t=><div key={t.id} className="flex items-center gap-4 border-b py-5">
     <Settings2 size={18} className="hidden text-neutral-500 sm:block"/>
     <div className="mr-auto min-w-0">
       <div className="flex flex-wrap items-center gap-2"><strong className="text-base font-medium">{t.title}</strong><span className="rounded-md bg-muted px-2 py-0.5 text-xs text-neutral-500">{t.access}</span></div>
       <p className="mt-1.5 leading-6 text-neutral-500">{t.description}</p>
     </div>
     {t.optional?<Switch disabled={!!pending} aria-label={t.title} checked={t.enabled} onCheckedChange={enabled=>act("toggle",{id:t.id,enabled})}/>:<span className="shrink-0 text-xs text-neutral-500">内置</span>}
    </div>)}
   </>:<>
   <div className="mb-8 flex flex-wrap items-center justify-between gap-4 border-y border-neutral-200 py-5 sm:py-6">
     <div className="max-w-[520px]"><h2 className="text-lg font-semibold">研究资料收录</h2><p className="mt-2 leading-6 text-neutral-600">按研究方向从近七天的订阅中选题，跳过已有资料，保存原始摘要和出处。全程不调用生成模型。</p></div>
     <Button className="rounded-full" disabled={running||!!started||!feeds.length} onClick={()=>{setFailure("");setModal(true)}}><Play/>启动任务</Button>
   </div>
   <div className="flex items-center justify-between border-b pb-3">
     <h2 className="text-base font-semibold">最近运行</h2>
     <div className="flex gap-1"><Button className="rounded-full" size="sm" variant="ghost" onClick={()=>{void refresh();openVault()}}>查看知识库</Button>
     <Button className="rounded-full" aria-label="刷新运行记录" size="icon-sm" variant="ghost" onClick={load}><RefreshCw/></Button></div>
   </div>
   {!data.runs.length&&<p className="py-12 text-center text-neutral-500">工具运行后会在这里留下步骤记录。</p>}
   {data.runs.map(r=><div key={r.id} className="border-b">
    <button onClick={()=>setExpanded(expanded===r.id?"":r.id)} aria-expanded={expanded===r.id} className="flex w-full items-center gap-3 py-4 text-left">
     {r.status==="running"?<LoaderCircle size={18} className="animate-spin"/>:r.status==="done"?<Check size={18} className="text-[#47745c]"/>:<Clock3 size={18}/>}
     <div className="min-w-0 flex-1"><b className="font-medium">{r.label}</b><p className="mt-1 text-xs text-neutral-500">{r.app}　·　{r.started.replace("T"," ").slice(0,19)}　·　{r.steps.length} 步</p></div>
     <span className="text-xs text-neutral-500">{state[r.status]}</span><ChevronDown size={16} className={expanded===r.id?"rotate-180":""}/>
    </button>
    {expanded===r.id&&<div className="mb-4 ml-2 border-l pl-6">
     {r.steps.map((s,i)=><div key={i} className="flex flex-wrap gap-x-4 gap-y-1 py-2"><span>{i+1}　{s.title}</span><span className="text-neutral-500">{s.summary||state[s.status]}</span></div>)}
     {r.error&&<p className="mt-2 text-red-700">{r.error}</p>}
     {r.status==="running"&&r.steps.some(s=>s.status==="pending")&&<Button size="sm" variant="outline" disabled={!!pending} onClick={()=>act("cancel",{id:r.id})}>停止后续步骤</Button>}
    </div>}
   </div>)}
   <Dialog open={modal} onOpenChange={v=>{if(!pending){setModal(v);setFailure("")}}}><DialogContent>
    <DialogHeader><DialogTitle>启动研究资料收录</DialogTitle><DialogDescription>仅运行一次。将所选订阅源的重点报道存入指定空间，每条资料可独立归档。</DialogDescription></DialogHeader>
    <div className="grid gap-4 text-sm">
      <div className="grid grid-cols-2 gap-3">
       <div className="space-y-2"><div>研究方向</div><Choice label="研究方向" items={fields.map(v=>[v,v])} value={topic} change={setTopic}/></div>
       <div className="space-y-2"><div>收录上限</div><Choice label="收录上限" items={["1","3","5"].map(v=>[v,v+" 条"])} value={limit} change={setLimit}/></div>
      </div>
      <SpaceField space={space} setSpace={setSpace} catalog={catalog}/>
      <label className="flex items-center justify-between gap-4">先联网刷新已选的 {feeds.length} 个订阅源<Switch checked={sync} onCheckedChange={setSync} disabled={disabled.includes("feeds")}/></label>
      <p className="text-xs leading-5 text-neutral-500">{sync?"采集订阅 → ":"使用本机已有订阅 → "}筛选研究进展 → 提取摘要 → 写入知识库</p>
      {failure&&<p role="alert" className="text-red-700">{failure}</p>}
    </div>
    <DialogFooter><Button variant="outline" disabled={!!pending} onClick={()=>setModal(false)}>取消</Button><Button disabled={!space.trim()||!!pending} onClick={()=>act("collect",{space,topic,limit:+limit,feeds,refresh:sync})}>确认收录</Button></DialogFooter>
   </DialogContent></Dialog>
  </>}
 </div>
}
