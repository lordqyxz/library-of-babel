"""Offline browser acceptance of persistent research topics in an isolated store."""
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch
import sys
import tempfile
import re

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server
from playwright.sync_api import sync_playwright, expect

OUT=ROOT/'tmp'/'topics-check'
OUT.mkdir(parents=True,exist_ok=True)
(OUT/'failure.png').unlink(missing_ok=True)
PUBDATE=format_datetime(datetime.now(timezone.utc))
ROWS=[
 ('共同：sim-to-real 机械臂抓取积木','sim-to-real 机械臂抓取积木在真机测试成功率81%。','https://www.qbitai.com/accept/common.html'),
 ('物理独有：物理 AI 世界模型','物理 AI 世界模型研究模拟环境。','https://www.qbitai.com/accept/physical.html'),
 ('具身独有：机械臂触觉感知','机械臂触觉感知实验展示抓取过程。','https://www.qbitai.com/accept/embodied.html'),
 ('无关：遥远恒星观测','天文学家分析遥远恒星光谱。','https://www.qbitai.com/accept/other.html'),
]
PREPRINT_ROWS=[
 ('World Action Models for Robot Control','World action models support robot learning in simulated environments.','https://arxiv.org/abs/2612.00001'),
 ('Reportedly World Action Models for Robot Learning','Robot learning may benefit from a world action model.','https://arxiv.org/abs/2612.00002'),
 ('World Action Models for Robot Boundary Six','World action models support robot simulation.','https://arxiv.org/abs/2612.00003'),
 ('World Action Models for Robot Boundary Seven','World action models support robot simulation.','https://arxiv.org/abs/2612.00004'),
 ('World Action Models for Robot Without Abstract','','https://arxiv.org/abs/2612.00005'),
]
ARXIV_NOW=datetime.now(timezone.utc)
ARXIV_RSS=('<rss><channel>'+''.join(f'<item><title>{title}</title><description>{summary}</description><link>{url}</link><pubDate>{format_datetime(ARXIV_NOW-offset)}</pubDate></item>' for (title,summary,url),offset in zip(PREPRINT_ROWS,(timedelta(minutes=5),timedelta(minutes=45),timedelta(days=6),timedelta(days=7),timedelta(minutes=15))))+'</channel></rss>').encode()
RSS=('<rss><channel>'+''.join(f'<item><title>{title}</title><description>{summary}</description><link>{url}</link><pubDate>{format_datetime(datetime.now(timezone.utc)-timedelta(minutes=offset))}</pubDate></item>' for (title,summary,url),offset in zip(ROWS,(30,0,60,90)))+'</channel></rss>').encode()


def main():
 calls=[]; completed=[]
 def download(feed):
  calls.append(feed)
  if feed=='qbitai': return RSS
  if feed=='arxiv_ro': return ARXIV_RSS
  if feed=='ithome': raise OSError('simulated feed failure')
  raise AssertionError('Unexpected external feed: '+feed)
 with tempfile.TemporaryDirectory(prefix='shiye-topics-') as tmp, \
      patch('lab.feeds._download',side_effect=download), \
      patch('lab.investigate.read_article',side_effect=AssertionError('network forbidden')), \
      patch('lab.chat.ChatBackend.complete',side_effect=AssertionError('generation forbidden')), \
      patch('lab.server.backends',return_value={}):
  client=Mock(spec=Ollama,port=11434); client.models.return_value=(None,[])
  server=thread=None
  def start():
   nonlocal server,thread
   server=Server(0,Library(client),folder=Path(tmp))
   assert server.server_port not in (8765,8766)
   thread=Thread(target=server.serve_forever,args=(0.01,),daemon=True);thread.start()
   return f'http://127.0.0.1:{server.server_port}'
  def stop():
   server.shutdown();thread.join(timeout=3);server.server_close()
  base=start()
  try:
   with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    context=browser.new_context(viewport={'width':1440,'height':900})
    context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(base+'/') else route.abort())
    page=context.new_page();page.set_default_timeout(8000)
    def btn(name): return page.get_by_role('button',name=name,exact=True)
    def tab(name): return page.get_by_role('tab',name=name,exact=True)
    def shot(name): page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
    def done(name): completed.append(name);print('PASS '+name,flush=True)
    def get(path):
     return page.evaluate("async path => {const r=await fetch('/api/'+path,{headers:{'X-Lab':'1'}}); if(!r.ok)throw Error(await r.text());return r.json()}",path)
    def post(path,data):
     return page.evaluate("async ([path,data]) => {const r=await fetch('/api/'+path,{method:'POST',headers:{'X-Lab':'1','Content-Type':'application/json'},body:JSON.stringify(data)}); if(!r.ok)throw Error(await r.text());return r.json()}",[path,data])
    def card(title): return page.locator('article').filter(has=page.get_by_role('heading',name=title,exact=True))
    def configure(question,words):
     btn('编辑专题').click()
     dialog=page.get_by_role('dialog',name='编辑专题')
     dialog.get_by_label('关注问题').fill(question); dialog.get_by_label('关键词').fill(words)
     for checkbox in dialog.get_by_role('checkbox').all():
      name=checkbox.locator('..').inner_text().strip()
      if name in ('量子位','IT之家'): checkbox.check()
      else: checkbox.uncheck()
     with page.expect_response(lambda r:'/api/knowledge/topic/settings' in r.url) as ri: btn('保存设置').click()
     assert ri.value.ok,ri.value.text()
     expect(dialog).to_be_hidden()
    try:
     page.goto(base+'/?classic=1',wait_until='networkidle')
     manage=btn('管理');expect(manage).to_have_attribute('aria-expanded','false')
     manage.focus();page.keyboard.press('Enter');expect(manage).to_have_attribute('aria-expanded','true')
     for label in ('研究任务','插件管理','模型与检索'): expect(btn(label)).to_be_visible()
     expect(page.get_by_role('button',name=re.compile(r'^订阅来源'))).to_be_visible()
     manage.click();expect(manage).to_have_attribute('aria-expanded','false')
     page.goto(base+'/?classic=1#runs',wait_until='networkidle')
     expect(manage).to_have_attribute('aria-expanded','true')
     manage.click();expect(manage).to_have_attribute('aria-expanded','false')
     page.get_by_role('navigation').get_by_role('button',name='研究专题',exact=True).click()
     expect(tab('全部课题')).to_have_attribute('aria-selected','true')
     expect(page.get_by_text('当前没有待处理候选',exact=False)).to_be_visible()
     assert page.evaluate('location.hash')=='#topics'
     assert page.get_by_text('查看跟踪问题',exact=True).locator('..').get_attribute('open') is None
     page.get_by_text('查看跟踪问题',exact=True).click()
     expect(page.locator('details').filter(has_text='查看跟踪问题').locator('p')).to_have_count(2)
     shot('00-default-topics')
     tab('物理 AI').click()
     expect(tab('物理 AI')).to_have_attribute('aria-selected','true')
     assert not get('knowledge/topic?id=physical')['candidates']
     shot('01-empty');done('empty state')
     question='sim-to-real 机械臂抓取积木的实验条件如何变化？'
     configure(question,'物理 AI\nsim-to-real')
     topic=get('knowledge/topic?id=physical')['topic']
     assert set(topic['feeds'])=={'qbitai','ithome'} and topic['question']==question and topic['keywords']==['物理 AI','sim-to-real']
     calls.clear()
     with page.expect_response(lambda r:'/api/knowledge/topic/refresh' in r.url) as ri: btn('更新候选').click()
     result=ri.value.json(); assert ri.value.ok and {e['id'] for e in result['errors']}=={'ithome'},result
     assert set(calls)=={'qbitai','ithome'} and len(calls)==2,calls
     assert result['addedCandidates']==2
     expect(page.get_by_role('status').filter(has_text='1 个来源未完整更新')).to_be_visible()
     expect(card(ROWS[0][0])).to_be_visible();expect(card(ROWS[1][0])).to_be_visible()
     assert card(ROWS[2][0]).count()==0 and card(ROWS[3][0]).count()==0
     common=card(ROWS[0][0]);expect(common.get_by_text(ROWS[0][1]).first).to_be_visible()
     expect(common.get_by_text('匹配：sim-to-real')).to_be_visible()
     assert common.get_by_role('link',name=ROWS[0][0]).get_attribute('href')==ROWS[0][2]
     shot('02-physical'); done('settings, selected sources, partial failure and evidence')
     page.get_by_label('候选排序').select_option(label='最新发布')
     expect(page.get_by_label('候选排序')).to_have_value('latest')
     expect(page.locator('article').nth(0).get_by_role('heading',name=ROWS[1][0],exact=True)).to_be_visible()
     expect(page.locator('article').nth(1).get_by_role('heading',name=ROWS[0][0],exact=True)).to_be_visible()
     page.reload(wait_until='networkidle')
     expect(card(ROWS[0][0])).to_be_visible()
     expect(page.get_by_label('候选排序')).to_have_value('latest')
     expect(page.locator('article').nth(0).get_by_role('heading',name=ROWS[1][0],exact=True)).to_be_visible()
     expect(page.locator('article').nth(1).get_by_role('heading',name=ROWS[0][0],exact=True)).to_be_visible()
     done('latest ordering and reload persistence')
     tab('具身智能').click(); configure('机械臂如何抓取积木？','机械臂\nsim-to-real')
     titles={r['title'] for r in get('knowledge/topic?id=embodied')['candidates']}
     assert titles=={ROWS[0][0],ROWS[2][0]},titles
     expect(card(ROWS[2][0])).to_be_visible(); assert card(ROWS[1][0]).count()==0
     shot('03-embodied');done('distinct and overlapping topic candidates')
     tab('全部课题').click()
     combined=card(ROWS[0][0]);expect(combined).to_have_count(1)
     physical=combined.get_by_role('group',name='课题操作 物理 AI')
     embodied=combined.get_by_role('group',name='课题操作 具身智能')
     expect(physical.get_by_role('button',name='跳过',exact=True)).to_be_visible()
     expect(embodied.get_by_role('button',name='收录',exact=True)).to_be_visible()
     with page.expect_response(lambda r:'/api/knowledge/topic/action' in r.url) as ri: physical.get_by_role('button',name='跳过',exact=True).click()
     assert ri.value.ok,ri.value.text()
     expect(physical.get_by_role('button',name='撤销跳过',exact=True)).to_be_visible()
     physical_data=get('knowledge/topic?id=physical');embodied_data=get('knowledge/topic?id=embodied')
     assert any(c['title']==ROWS[0][0] for c in physical_data['dismissed'])
     assert any(c['title']==ROWS[0][0] for c in embodied_data['candidates'])
     with page.expect_response(lambda r:'/api/knowledge/topic/action' in r.url) as ri: physical.get_by_role('button',name='撤销跳过',exact=True).click()
     assert ri.value.ok,ri.value.text()
     expect(physical.get_by_role('button',name='跳过',exact=True)).to_be_visible()
     done('combined deduplication and explicit topic actions')
     tab('物理 AI').click(); card(ROWS[1][0]).get_by_role('button',name='跳过',exact=True).click()
     expect(page.get_by_text('已跳过 1')).to_be_visible()
     stop();base=start()
     page.goto(base+'/?classic=1#topics/physical',wait_until='networkidle')
     expect(page.get_by_text('已跳过 1')).to_be_visible()
     page.get_by_text('已跳过 1').click()
     expect(card(ROWS[1][0])).to_be_visible();shot('04-persisted-dismissal')
     card(ROWS[1][0]).get_by_role('button',name='撤销跳过',exact=True).click()
     expect(card(ROWS[1][0]).get_by_role('button',name='跳过',exact=True)).to_be_visible()
     assert get('knowledge/topic?id=physical')['topic']['question']==question
     done('dismiss, restart, restore and persisted settings')
     with page.expect_response(lambda r:'/api/knowledge/topic/action' in r.url) as ri:
      card(ROWS[0][0]).get_by_role('button',name='收录',exact=True).click()
     save=ri.value.json(); assert ri.value.ok and save['item']['title']==ROWS[0][0]
     saved=save['item']['id']; assert not any(x['title']==ROWS[0][0] for x in get('knowledge/topic?id=physical')['candidates'])
     tab('具身智能').click()
     assert not any(x['title']==ROWS[0][0] for x in get('knowledge/topic?id=embodied')['candidates'])
     all_items=get('knowledge')['items'];assert sum(i['id']==saved for i in all_items)==1
     post('knowledge/archive',{'id':saved,'archived':True})
     page.reload(wait_until='networkidle')
     for key in ('physical','embodied'):
      assert not any(x['title']==ROWS[0][0] for x in get('knowledge/topic?id='+key)['candidates'])
     done('explicit save, cross-topic dedup and archive exclusion')
     # Published dates make chronological intent independent of timing and machine clock.
     store=server.workspace.store
     old=store.create(kind='note',title='教学基线 sim-to-real 机械臂抓取积木：不同接触条件下的长期真机抓取操作实验与重复性研究资料',pages=[(1,'sim-to-real 机械臂抓取积木真机成功率为72%。')],tags=[],published='2024-01-01')
     new=store.create(kind='note',title='教学新材料 sim-to-real 机械臂抓取积木：不同接触条件下的长期真机抓取操作实验与重复性研究资料',pages=[(1,'sim-to-real 机械臂抓取积木真机成功率为81%。')],tags=[],published='2025-01-01')
     page.goto(base+'/?classic=1#topics/physical',wait_until='networkidle')
     details=get('knowledge/topic?id=physical'); material=next(m for m in details['materials'] if m['item']['id']==new['id'])
     assert any(b['id']==old['id'] and '发布日期' in b['reason'] for b in material['baselines']),material
     page.locator('button[aria-pressed]').filter(has_text='专题材料').click()
     new_card=page.locator('article > button').filter(has_text=new['title']).locator('xpath=..')
     expect(new_card.get_by_role('button',name=old['title'],exact=True)).to_be_visible()
     expect(new_card.get_by_label('选择基线 '+old['title'])).to_be_checked()
     expect(new_card.get_by_text('发布日期',exact=False)).to_be_visible()
     shot('05-materials')
     new_card.get_by_label('选择基线 '+old['title']).uncheck()
     new_card.get_by_role('button',name='研究对照',exact=True).click()
     expect(page.get_by_label('选择对照材料 '+old['title'])).not_to_be_checked()
     btn('← 返回专题').click()
     expect(page.locator('button[aria-pressed]').filter(has_text='专题材料')).to_have_attribute('aria-pressed','true')
     new_card=page.locator('article > button').filter(has_text=new['title']).locator('xpath=..')
     new_card.get_by_label('选择基线 '+old['title']).check()
     new_card.get_by_role('button',name='研究对照',exact=True).click()
     expect(page.get_by_label('设为新材料 '+new['title'])).to_be_checked()
     expect(page.get_by_label('选择对照材料 '+old['title'])).to_be_checked()
     expect(page.get_by_label('关注的问题')).to_have_value(question)
     btn('开始本机对照').click()
     expect(page.get_by_role('status').filter(has_text='对照结果')).to_be_visible()
     page.get_by_text('新材料 · 查看片段').click();page.get_by_text('基线 · 查看片段').click()
     expect(page.get_by_text(new['pages'][0]['text'],exact=True)).to_be_visible()
     expect(page.get_by_text(old['pages'][0]['text'],exact=True)).to_be_visible()
     shot('06-compare');done('recommended baseline, focus order and topic question')
     btn('← 返回专题').click()
     expect(tab('物理 AI')).to_have_attribute('aria-selected','true')
     expect(page.locator('button[aria-pressed]').filter(has_text='专题材料')).to_have_attribute('aria-pressed','true')
     expect(page.locator('button[aria-pressed]').filter(has_text='专题材料')).to_be_visible()
     assert page.evaluate('location.hash')=='#topics/physical/materials'
     expect(page.get_by_role('button',name=new['title'],exact=False)).to_be_visible()
     done('return to selected topic and materials tab')
     tab('全部课题').click()
     expect(page.locator('button[aria-pressed]').filter(has_text='专题材料')).to_have_attribute('aria-pressed','true')
     page.locator('button[aria-pressed]').filter(has_text='研究记忆').click()
     btn('新建判断').click();memory_dialog=page.get_by_role('dialog',name='新建判断')
     expect(memory_dialog.get_by_label('记忆所属课题')).to_have_value('')
     memory_dialog.get_by_label('记忆所属课题').select_option('physical')
     memory_dialog.get_by_label('研究判断').fill('同任务抓取成功率需要按环境核对')
     memory_dialog.get_by_label('选择证据 '+new['title']).check()
     memory_dialog.get_by_label('证据页码 '+new['title']).fill('1')
     memory_dialog.get_by_label('证据摘录 '+new['title']).fill(new['pages'][0]['text'])
     memory_dialog.get_by_label('选择证据 '+new['title']).locator('..').get_by_role('button',name='预览').click()
     expect(memory_dialog.get_by_text(new['pages'][0]['text'],exact=True)).to_be_visible()
     memory_dialog.get_by_role('button',name='检查并确认').click()
     assert not get('knowledge/topic?id=physical')['memories']
     with page.expect_response(lambda r:'/api/knowledge/topic/memory' in r.url) as ri: memory_dialog.get_by_role('button',name='确认保存').click()
     assert ri.value.ok,ri.value.text()
     expect(page.get_by_role('heading',name='同任务抓取成功率需要按环境核对')).to_be_visible()
     physical_mem=get('knowledge/topic?id=physical')['memories'];assert len(physical_mem)==1 and physical_mem[0]['revision']==1
     assert not get('knowledge/topic?id=embodied')['memories']
     later=store.create(kind='note',title='教学后续 sim-to-real 机械臂抓取积木 真机实验',pages=[(1,'sim-to-real 机械臂抓取积木真机成功率为85%。')],tags=[],published='2025-02-01')
     page.reload(wait_until='networkidle')
     expect(page.get_by_role('heading',name='同任务抓取成功率需要按环境核对')).to_be_visible()
     physical_mem=get('knowledge/topic?id=physical')['memories']
     memory_card=page.locator('article').filter(has=page.get_by_role('heading',name='同任务抓取成功率需要按环境核对'))
     memory_card.get_by_text('当前证据 1').click();expect(memory_card.get_by_text(new['pages'][0]['text'],exact=True).first).to_be_visible()
     assert any(e['id']==later['id'] for e in physical_mem[0]['pending'])
     memory_card.get_by_text(re.compile('^待复核材料 ')).click();expect(memory_card.get_by_text(later['pages'][0]['text'],exact=True)).to_be_visible()
     memory_card.get_by_role('button',name='更新判断').click();memory_dialog=page.get_by_role('dialog',name='更新判断')
     memory_dialog.get_by_label('复核结果').select_option('limit')
     memory_dialog.get_by_label('修改理由').fill('测试环境与统计口径仍需核对')
     memory_dialog.get_by_label('选择证据 '+old['title']).check()
     memory_dialog.get_by_role('button',name='检查并确认').click()
     assert get('knowledge/topic?id=physical')['memories'][0]['revision']==1
     with page.expect_response(lambda r:'/api/knowledge/topic/memory' in r.url) as ri: memory_dialog.get_by_role('button',name='确认保存').click()
     assert ri.value.ok,ri.value.text()
     revised=get('knowledge/topic?id=physical')['memories'][0]
     assert revised['revision']==2 and revised['history'][0]['impact']=='limit' and revised['history'][0]['statement']==revised['history'][1]['statement']
     memory_card=page.locator('article').filter(has=page.get_by_role('heading',name='同任务抓取成功率需要按环境核对'))
     memory_card.get_by_text('历史版本 2').click();expect(memory_card.get_by_text('原因：测试环境与统计口径仍需核对',exact=True)).to_be_visible()
     tab('物理 AI').click();expect(page.locator('button[aria-pressed]').filter(has_text='研究记忆')).to_have_attribute('aria-pressed','true')
     page.locator('button[aria-pressed]').filter(has_text='专题材料').click()
     done('evidence-backed topic memory and revision history')
     btn('向专题材料提问').click()
     expect(page.get_by_label('输入问题')).to_be_visible();done('ask topic materials')
     # Mock the rankings only; the cited items and version lookup remain in the isolated store.
     mock_case={'name':'different'}
     sources={
      '0':{'id':new['id'],'name':new['title']+' · v1','sample':False,'page':1,'number':1,'text':new['title']+'\n'+new['pages'][0]['text'],'revision':1,'kind':'note'},
      '1':{'id':old['id'],'name':old['title']+' · v1','sample':False,'page':1,'number':1,'text':old['pages'][0]['text'],'revision':1,'kind':'note'},
     }
     def mock_query(route):
      case=mock_case['name']
      vector=[] if case=='no-vector' else [{'index':0 if case=='same' else 1,'score':0.7}]
      payload={'query':'测试排名','method':'vector' if case=='vector-method' else 'hybrid','total':2,'limit':3,'elapsed':1,'answer':'测试摘录','mode':'insufficient' if case=='insufficient' else 'generated' if case in ('status-insufficient','status-without-reason') else 'extract','evidenceStatus':'insufficient' if case in ('status-insufficient','status-without-reason') else 'sufficient','evidenceReason':'证据不足的测试原因' if case=='status-insufficient' else '', 'generator':'','scores':{'bm25':[{'index':0,'score':1}],'vector':vector,'hybrid':[] if case=='no-hybrid' else [{'index':0,'score':0.03}]},'sources':({'0':sources['0']} if case=='missing-source' else {'1':sources['1']} if case=='missing-hybrid' else sources),'warnings':[]}
      route.fulfill(json=payload)
     page.route('**/api/query',mock_query)
     def ask_mock(case, label='输入问题'):
      mock_case['name']=case
      page.get_by_label(label).fill('测试排名 '+case)
      btn('提交问题').click()
      expect(page.get_by_role('region',name='问答结果')).to_be_visible()
     hint=page.get_by_role('button',name=re.compile('^向量检索的首位片段不同'))
     ask_mock('different')
     expect(page.get_by_text(new['pages'][0]['text'],exact=True)).to_be_visible()
     first_citation=page.get_by_role('button',name='查看出处 [1]')
     first_citation.focus();page.keyboard.press('Enter')
     first_preview=page.get_by_role('dialog',name='笔记')
     expect(first_preview.get_by_text(new['title']+'\n'+new['pages'][0]['text'],exact=True)).to_be_visible()
     first_preview.get_by_role('button',name='Close').click();expect(first_preview).to_be_hidden()
     # The title disappears as soon as the preview clears. Wait for the closing overlay too.
     expect(page.locator('[data-slot="dialog-overlay"]')).to_have_count(0)
     expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
     expect(hint).to_be_visible();hint.click()
     preview=page.get_by_role('dialog',name='笔记')
     expect(preview.get_by_text(old['pages'][0]['text'],exact=True)).to_be_visible()
     expect(preview.get_by_text('与当前版本一致',exact=False)).to_be_visible()
     preview.get_by_role('button',name='Close').click();expect(preview).to_be_hidden()
     for case in ('same','no-vector','no-hybrid','insufficient','status-insufficient','status-without-reason','missing-source','missing-hybrid','vector-method'):
      ask_mock(case);expect(hint).to_have_count(0)
      if case in ('status-insufficient','status-without-reason'):
       expect(page.get_by_text('证据不足的测试原因' if case=='status-insufficient' else '暂无足够证据。')).to_be_visible()
       expect(page.get_by_text('测试摘录',exact=True)).to_have_count(0)
     page.get_by_role('navigation').get_by_role('button',name='临时资料',exact=True).click()
     expect(page.get_by_label('向所选资料提问')).to_be_visible()
     ask_mock('different','向所选资料提问');expect(hint).to_have_count(0)
     page.unroute('**/api/query',mock_query)
     done('hybrid disagreement, cited preview and exclusion conditions')
     page.set_viewport_size({'width':1280,'height':800})
     page.goto(base+'/?classic=1#topics/physical',wait_until='networkidle')
     expect(card(ROWS[1][0])).to_be_visible()
     dims=page.evaluate('({scroll:document.documentElement.scrollWidth,width:document.documentElement.clientWidth})')
     assert dims['scroll']<=dims['width'],dims
     candidate=card(ROWS[1][0]);candidate.get_by_text('查看原始摘要').click()
     expect(candidate.get_by_role('link',name='打开原始来源')).to_be_visible()
     shot('07-desktop-candidates')
     page.locator('button[aria-pressed]').filter(has_text='专题材料').click()
     desktop_new=page.locator('article > button').filter(has_text=new['title']).locator('xpath=..')
     expect(desktop_new.get_by_role('button',name=old['title'],exact=True)).to_be_visible()
     expect(desktop_new.get_by_label('选择基线 '+old['title'])).to_be_checked()
     expect(desktop_new.get_by_role('button',name='研究对照')).to_be_visible()
     shot('08-desktop-materials')
     desktop_new.get_by_role('button',name='研究对照').click()
     expect(page.get_by_label('设为新材料 '+new['title'])).to_be_checked()
     btn('← 返回专题').click()
     expect(tab('物理 AI')).to_have_attribute('aria-selected','true')
     expect(page.locator('button[aria-pressed]').filter(has_text='专题材料')).to_have_attribute('aria-pressed','true')
     assert page.evaluate('location.hash')=='#topics/physical/materials'
     btn('编辑专题').click();dialog=page.get_by_role('dialog',name='编辑专题')
     expect(dialog.get_by_label('关键词')).to_be_visible();expect(dialog.get_by_role('button',name='保存设置')).to_be_visible()
     page.wait_for_timeout(500);shot('09-desktop-settings')
     dialog.get_by_role('button',name='取消').click();expect(dialog).to_be_hidden()
     done('1280px desktop topic and navigation')
     # Two synthetic arXiv articles exercise source classification without network access.
     page.locator('button[aria-pressed]').filter(has_text='待筛选').click()
     btn('编辑专题').click(); dialog=page.get_by_role('dialog',name='编辑专题')
     dialog.get_by_label('关键词').fill('物理 AI\nsim-to-real\nworld model')
     for checkbox in dialog.get_by_role('checkbox').all():
      name=checkbox.locator('..').inner_text().strip()
      if name in ('量子位','arXiv · cs.RO'): checkbox.check()
      else: checkbox.uncheck()
     with page.expect_response(lambda r:'/api/knowledge/topic/settings' in r.url) as ri: btn('保存设置').click()
     assert ri.value.ok,ri.value.text()
     calls.clear()
     with page.expect_response(lambda r:'/api/knowledge/topic/refresh' in r.url) as ri: btn('更新候选').click()
     assert ri.value.ok,ri.value.text()
     assert set(calls)=={'qbitai','arxiv_ro'},calls
     with patch('lab.feeds._qbitai_more',side_effect=lambda first,rows:(rows,'订阅仅部分更新，第 2 页：无法连接订阅源。')):
      with page.expect_response(lambda r:'/api/knowledge/topic/refresh' in r.url) as ri: btn('更新候选').click()
      assert ri.value.ok,ri.value.text()
     notice=page.get_by_role('status').filter(has_text='1 个来源未完整更新')
     expect(notice).to_contain_text('订阅仅部分更新')
     assert '来源更新失败' not in notice.inner_text()
     before=get('knowledge/topic?id=physical')
     assert sum(c.get('feed')=='arxiv_ro' for c in before['candidates'])==5
     groups=page.get_by_role('group',name='候选类型')
     def kind(name): return groups.get_by_role('button',name=re.compile('^'+re.escape(name)+r' \d+$'))
     expect(kind('预印本')).to_contain_text('5')
     kind('预印本').click()
     expect(card(PREPRINT_ROWS[0][0])).to_be_visible()
     expect(card(PREPRINT_ROWS[1][0])).to_be_visible()
     expect(card(ROWS[1][0])).to_have_count(0)
     expect(card(PREPRINT_ROWS[0][0]).get_by_text('预印本',exact=True)).to_be_visible()
     expect(groups.get_by_text('预印本的同行评审状态未知')).to_be_visible()
     expect(card(PREPRINT_ROWS[0][0]).get_by_text('匹配：world model（对应 world action model）',exact=False)).to_be_visible()
     expect(card(PREPRINT_ROWS[1][0]).get_by_text('标题含展示、预告或传闻',exact=False)).to_be_visible()
     no_abstract=card(PREPRINT_ROWS[4][0])
     expect(no_abstract.get_by_text('订阅未附摘要，收录仅保留标题和出处。')).to_be_visible()
     expect(no_abstract.get_by_text('查看原始摘要')).to_have_count(0)
     source_link=no_abstract.get_by_role('link',name='打开原始来源')
     expect(source_link).to_be_visible();assert source_link.get_attribute('href')==PREPRINT_ROWS[4][2]
     assert source_link.get_attribute('target')=='_blank' and 'noopener' in source_link.get_attribute('rel')
     expect(page.get_by_label('候选时间')).to_have_value('30')
     page.get_by_label('候选时间').select_option(label='近 7 天')
     expect(kind('预印本')).to_contain_text('4')
     expect(card(PREPRINT_ROWS[2][0])).to_be_visible()
     expect(card(PREPRINT_ROWS[3][0])).to_have_count(0)
     for ordering in ('研究优先','最新发布'):
      page.get_by_label('候选排序').select_option(label=ordering)
      expect(card(PREPRINT_ROWS[0][0])).to_be_visible()
      expect(card(ROWS[1][0])).to_have_count(0)
     kind('新闻与博客').click()
     expect(card(ROWS[1][0])).to_be_visible()
     expect(card(PREPRINT_ROWS[0][0])).to_have_count(0)
     after=get('knowledge/topic?id=physical')
     assert {c['id'] for c in before['candidates']}=={c['id'] for c in after['candidates']}
     assert {c['id'] for c in before['dismissed']}=={c['id'] for c in after['dismissed']}
     kind('预印本').click()
     with page.expect_response(lambda r:'/api/knowledge/topic/action' in r.url) as ri:
      card(PREPRINT_ROWS[0][0]).get_by_role('button',name='跳过',exact=True).click()
     assert ri.value.ok,ri.value.text()
     skipped=page.locator('details').filter(has_text=PREPRINT_ROWS[0][0])
     expect(skipped.locator('summary').first).to_be_visible()
     if skipped.get_attribute('open') is None: skipped.locator('summary').first.click()
     with page.expect_response(lambda r:'/api/knowledge/topic/action' in r.url) as ri:
      card(PREPRINT_ROWS[0][0]).get_by_role('button',name='撤销跳过',exact=True).click()
     assert ri.value.ok,ri.value.text()
     expect(card(PREPRINT_ROWS[0][0])).to_be_visible()
     kind('全部').click()
     expect(card(ROWS[1][0])).to_be_visible()
     expect(card(PREPRINT_ROWS[0][0])).to_be_visible()
     expect(card(PREPRINT_ROWS[3][0])).to_have_count(0)
     page.get_by_label('候选时间').select_option(label='近 30 天')
     expect(card(PREPRINT_ROWS[3][0])).to_be_visible()
     for width,height in ((1280,800),(1440,900)):
      page.set_viewport_size({'width':width,'height':height})
      dims=page.evaluate('({scroll:document.documentElement.scrollWidth,width:document.documentElement.clientWidth})')
      assert dims['scroll']<=dims['width'],dims
     page.get_by_label('候选时间').select_option(label='近 7 天')
     kind('预印本').click()
     with page.expect_response(lambda r:'/api/knowledge/topic?id=embodied' in r.url) as ri: tab('具身智能').click()
     assert ri.value.ok,ri.value.text()
     groups=page.get_by_role('group',name='候选类型')
     expect(groups.get_by_role('button',name=re.compile(r'^预印本 \d+$'))).to_have_attribute('aria-pressed','true')
     expect(page.get_by_label('候选时间')).to_have_value('7')
     expect(page.get_by_text('此类型暂无待筛选候选',exact=False)).to_be_visible()
     btn('显示全部').click()
     expect(page.get_by_label('候选时间')).to_have_value('30')
     expect(groups.get_by_role('button',name=re.compile(r'^全部 \d+$'))).to_have_attribute('aria-pressed','true')
     with page.expect_response(lambda r:'/api/knowledge/topic?id=physical' in r.url) as ri: tab('物理 AI').click()
     assert ri.value.ok,ri.value.text()
     expect(card(ROWS[1][0])).to_be_visible()
     page.wait_for_load_state('networkidle')
     # A legacy candidate without feed must never be marked as a preprint.
     def legacy(route):
      response=route.fetch(); payload=response.json()
      payload['topic'].pop('asOf',None)
      for entry in payload['candidates']:
       if entry['title']==ROWS[1][0]:
        entry.pop('feed',None);entry['reasons'].append('默认研究语境：机器人运动或策略与仿真')
       if entry['title']==PREPRINT_ROWS[1][0]: entry['reasons'].append('标题含商业推广或榜单，需核实')
       if entry['title']==PREPRINT_ROWS[4][0]: entry['url']='javascript:alert(1)'
      for entry in payload['materials']:
       if entry['item']['id']==new['id']: entry['reasons'].append('默认研究语境：机器人技能学习')
      route.fulfill(response=response,json=payload)
     page.route('**/api/knowledge/topic?id=physical',legacy)
     page.reload(wait_until='networkidle')
     expect(card(ROWS[1][0]).get_by_text('来源类型未知')).to_be_visible()
     expect(card(ROWS[1][0]).get_by_text('研究语境：机器人运动或策略与仿真')).to_be_visible()
     expect(card(PREPRINT_ROWS[1][0]).get_by_text('标题含商业推广或榜单，需核实')).to_be_visible()
     invalid=card(PREPRINT_ROWS[4][0])
     expect(invalid.get_by_role('link',name='打开原始来源')).to_have_count(0)
     expect(invalid.get_by_text('查看原始摘要')).to_have_count(0)
     article_box=invalid.bounding_box();button_box=invalid.get_by_role('button',name='收录',exact=True).bounding_box()
     assert abs((article_box['x']+article_box['width'])-(button_box['x']+button_box['width']))<2
     page.get_by_label('候选时间').select_option(label='近 7 天')
     expect(card(PREPRINT_ROWS[2][0])).to_be_visible()
     expect(card(PREPRINT_ROWS[3][0])).to_have_count(0)
     page.get_by_label('候选时间').select_option(label='近 30 天')
     page.locator('button[aria-pressed]').filter(has_text='专题材料').click()
     contextual=page.locator('article > button').filter(has_text=new['title']).locator('xpath=..')
     expect(contextual.get_by_text('研究语境：机器人技能学习',exact=False)).to_be_visible()
     page.locator('button[aria-pressed]').filter(has_text='待筛选').click()
     groups=page.get_by_role('group',name='候选类型')
     groups.get_by_role('button',name=re.compile(r'^预印本 \d+$')).click()
     expect(card(ROWS[1][0])).to_have_count(0)
     page.unroute('**/api/knowledge/topic?id=physical',legacy)
     page.wait_for_load_state('networkidle')
     done('source categories, time boundaries, alias, warning and filter actions')
     # Deliberately interleave two mocked topic rankings, including a shared article and equal-rank ties.
     def ranked(route):
      response=route.fetch();payload=response.json()
      key='embodied' if 'id=embodied' in route.request.url else 'physical'
      day=payload['topic']['asOf']
      def row(id,title):
       return {'id':id,'title':title,'url':'https://example.com/'+id,'source':'测试来源','feed':'qbitai','published':day+'T12:00:00+08:00','summary':'隔离排序资料','reasons':[]}
      shared=row('rank-z','共享首位')
      payload['candidates']=[shared,row('rank-p','物理第二')] if key=='physical' else [row('rank-a','具身首位'),shared]
      payload['dismissed']=[];route.fulfill(response=response,json=payload)
     page.route('**/api/knowledge/topic?id=*',ranked)
     page.goto(base+'/?classic=1#topics/all',wait_until='networkidle')
     page.get_by_label('候选排序').select_option(label='研究优先')
     page.get_by_role('group',name='候选类型').get_by_role('button',name=re.compile(r'^全部 \d+$')).click()
     expect(page.locator('article > h3')).to_have_count(3)
     headings=page.locator('article > h3').all_text_contents()
     assert headings==['具身首位','共享首位','物理第二'],headings
     assert card('共享首位').count()==1
     btn('课题操作').click()
     for label in ('编辑物理 AI','更新物理 AI','编辑具身智能','更新具身智能'):
      expect(page.get_by_role('menuitem',name=label,exact=True)).to_be_visible()
     page.get_by_role('menuitem',name='编辑物理 AI',exact=True).click()
     expect(page.get_by_role('dialog',name='编辑专题')).to_be_visible()
     page.get_by_role('dialog',name='编辑专题').get_by_role('button',name='取消').click()
     page.get_by_label('候选时间').select_option(label='近 7 天')
     page.get_by_role('group',name='候选类型').get_by_role('button',name=re.compile(r'^新闻与博客 \d+$')).click()
     tab('物理 AI').click()
     expect(page.get_by_label('候选时间')).to_have_value('7')
     expect(page.get_by_role('group',name='候选类型').get_by_role('button',name=re.compile(r'^新闻与博客 \d+$'))).to_have_attribute('aria-pressed','true')
     tab('具身智能').click()
     expect(page.get_by_label('候选时间')).to_have_value('7')
     expect(page.get_by_role('group',name='候选类型').get_by_role('button',name=re.compile(r'^新闻与博客 \d+$'))).to_have_attribute('aria-pressed','true')
     page.go_back()
     expect(tab('物理 AI')).to_have_attribute('aria-selected','true')
     expect(page.get_by_label('候选时间')).to_have_value('7')
     expect(page.get_by_role('group',name='候选类型').get_by_role('button',name=re.compile(r'^新闻与博客 \d+$'))).to_have_attribute('aria-pressed','true')
     page.unroute('**/api/knowledge/topic?id=*',ranked)
     done('interleaved topic ranking, scope menu and retained filters')
    except Exception:
     shot('failure');print('FAILED after: '+', '.join(completed),flush=True);raise
    finally: browser.close()
  finally: stop()
  client.answer.assert_not_called();client.embed.assert_not_called()
 print('All checks passed: '+', '.join(completed))

if __name__=='__main__': main()
