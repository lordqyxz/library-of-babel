"""Offline browser acceptance of persistent research topics in an isolated store."""
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch
import sys
import tempfile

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
RSS=('<rss><channel>'+''.join(f'<item><title>{title}</title><description>{summary}</description><link>{url}</link><pubDate>{format_datetime(datetime.now(timezone.utc)-timedelta(minutes=offset))}</pubDate></item>' for (title,summary,url),offset in zip(ROWS,(30,0,60,90)))+'</channel></rss>').encode()


def main():
 calls=[]; completed=[]
 def download(feed):
  calls.append(feed)
  if feed=='qbitai': return RSS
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
     page.goto(base,wait_until='networkidle')
     page.get_by_role('navigation').get_by_role('button',name='研究专题',exact=True).click()
     expect(tab('物理 AI')).to_have_attribute('aria-selected','true')
     expect(page.get_by_text('当前没有待处理候选',exact=False)).to_be_visible()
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
     expect(page.get_by_role('status').filter(has_text='1 个来源更新失败')).to_be_visible()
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
     tab('物理 AI').click(); card(ROWS[1][0]).get_by_role('button',name='跳过',exact=True).click()
     expect(page.get_by_text('已跳过 1')).to_be_visible()
     stop();base=start()
     page.goto(base+'/#topics/physical',wait_until='networkidle')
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
     page.goto(base+'/#topics/physical',wait_until='networkidle')
     details=get('knowledge/topic?id=physical'); material=next(m for m in details['materials'] if m['item']['id']==new['id'])
     assert any(b['id']==old['id'] and '发布日期' in b['reason'] for b in material['baselines']),material
     page.locator('button[aria-pressed]').filter(has_text='专题材料').click()
     new_card=page.locator('article').filter(has=page.get_by_role('button',name=new['title'],exact=False))
     expect(new_card.get_by_role('button',name=old['title'],exact=True)).to_be_visible()
     expect(new_card.get_by_label('选择基线 '+old['title'])).to_be_checked()
     expect(new_card.get_by_text('发布日期',exact=False)).to_be_visible()
     shot('05-materials')
     new_card.get_by_label('选择基线 '+old['title']).uncheck()
     new_card.get_by_role('button',name='研究对照',exact=True).click()
     expect(page.get_by_label('选择对照材料 '+old['title'])).not_to_be_checked()
     btn('← 返回专题').click()
     expect(page.locator('button[aria-pressed]').filter(has_text='专题材料')).to_have_attribute('aria-pressed','true')
     new_card=page.locator('article').filter(has=page.get_by_role('button',name=new['title'],exact=False))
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
     btn('向专题材料提问').click()
     expect(page.get_by_label('输入问题')).to_be_visible();done('ask topic materials')
     page.set_viewport_size({'width':1280,'height':800})
     page.goto(base+'/#topics/physical',wait_until='networkidle')
     expect(card(ROWS[1][0])).to_be_visible()
     dims=page.evaluate('({scroll:document.documentElement.scrollWidth,width:document.documentElement.clientWidth})')
     assert dims['scroll']<=dims['width'],dims
     candidate=card(ROWS[1][0]);candidate.get_by_text('查看原始摘要').click()
     expect(candidate.get_by_role('link',name='打开原始来源')).to_be_visible()
     shot('07-desktop-candidates')
     page.locator('button[aria-pressed]').filter(has_text='专题材料').click()
     desktop_new=page.locator('article').filter(has=page.get_by_role('button',name=new['title'],exact=False))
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
    except Exception:
     shot('failure');print('FAILED after: '+', '.join(completed),flush=True);raise
    finally: browser.close()
  finally: stop()
  client.answer.assert_not_called();client.embed.assert_not_called()
 print('All checks passed: '+', '.join(completed))

if __name__=='__main__': main()
