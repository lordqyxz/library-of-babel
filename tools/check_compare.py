"""Isolated, offline real-browser acceptance of the research comparison UI."""
from pathlib import Path
import re
import sys
import tempfile
from threading import Thread
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server
from playwright.sync_api import sync_playwright, expect

OUT = ROOT/'tmp'/'compare-check'
OUT.mkdir(parents=True, exist_ok=True)
(OUT/'failure.png').unlink(missing_ok=True)


def main():
    with tempfile.TemporaryDirectory(prefix='shiye-compare-ui-') as folder, \
         patch('lab.feeds._download', side_effect=AssertionError('network forbidden')), \
         patch('lab.investigate.read_article', side_effect=AssertionError('network forbidden')), \
         patch('lab.chat.ChatBackend.complete', side_effect=AssertionError('generation forbidden')), \
         patch('lab.server.backends', return_value={}):
        client=Mock(spec=Ollama, port=11434)
        client.models.return_value=(None,[])
        server=Server(0, Library(client), folder=Path(folder))
        assert server.server_port not in (8765,8766)
        thread=Thread(target=server.serve_forever,args=(0.01,),daemon=True)
        thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        store=server.workspace.store
        steps=[]
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='msedge',headless=True)
                context=browser.new_context(viewport={'width':1440,'height':900},accept_downloads=True)
                context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(base+'/') else route.abort())
                page=context.new_page(); page.set_default_timeout(8000)
                def btn(name): return page.get_by_role('button',name=name,exact=True)
                def shot(name): page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
                def done(name): steps.append(name); print('PASS '+name,flush=True)
                def open_compare():
                    page.get_by_role('navigation').get_by_role('button',name='研究对照',exact=True).click()
                    expect(page.get_by_role('heading',name='研究对照',exact=True)).to_be_visible()
                def check_title(name): page.get_by_label('选择对照材料 '+name).check()
                try:
                    page.goto(base+'/?classic=1',wait_until='networkidle')
                    open_compare()
                    assert store.list_items()==[]
                    expect(page.get_by_text('也可以添加自己的材料，再进行研究对照。')).to_be_visible()
                    expect(btn('试用教学示例')).to_be_visible()
                    btn('试用教学示例').click()
                    expect(page.get_by_role('status').filter(has_text='教学模拟 · 对照结果')).to_be_visible()
                    assert store.list_items()==[] and btn('保存为研究笔记').count()==0
                    shot('00-empty-demo')
                    btn('退出教学示例').click()
                    done('empty-library teaching demo')
                    baseline=store.create(kind='note', title='教学样例：抓取基线', pages=[(1,'机械臂在真机抓取积木测试100次，成功率为72%。')],tags=[])
                    newest=store.create(kind='note', title='教学样例：抓取新结果', pages=[(1,'机械臂在真机抓取积木测试100次，成功率为81%。')],tags=[])
                    source_text={x['id']:x['pages'][0]['text'] for x in (baseline,newest)}
                    page.reload(wait_until='networkidle')
                    expect(page.get_by_text('已选 0 / 4',exact=False)).to_be_visible()
                    check_title(baseline['title']); check_title(newest['title'])
                    page.get_by_label('设为新材料 '+newest['title']).check()
                    page.get_by_label('关注的问题').fill('真机抓取积木成功率是多少？')
                    demo_before=store.list_items()
                    with page.expect_response(lambda r:'/api/knowledge/compare-demo' in r.url) as demo_response:
                        btn('试用教学示例').click()
                    assert demo_response.value.ok
                    expect(page.get_by_role('status').filter(has_text='教学模拟 · 对照结果')).to_be_visible()
                    assert btn('保存为研究笔记').count()==0
                    with page.expect_download() as demo_download: btn('导出 Markdown').click()
                    assert '教学模拟' in Path(demo_download.value.path()).read_text(encoding='utf-8-sig')
                    assert store.list_items()==demo_before
                    shot('00-demo')
                    btn('退出教学示例').click()
                    expect(page.get_by_label('选择对照材料 '+baseline['title'])).to_be_checked()
                    expect(page.get_by_label('设为新材料 '+newest['title'])).to_be_checked()
                    expect(page.get_by_label('关注的问题')).to_have_value('真机抓取积木成功率是多少？')
                    done('teaching demo preserves selection and does not save')
                    expect(btn('本次使用模型解读')).to_be_disabled()
                    with page.expect_response(lambda r:'/api/knowledge/compare' in r.url) as response_info:
                        btn('开始本机对照').click()
                    response=response_info.value
                    assert response.ok, response.text()
                    payload=response.request.post_data_json
                    assert payload['generator']=='' and payload['focus']==newest['id'] and payload['baselines']==[baseline['id']]
                    result=response.json()
                    assert result['mode']=='local' and len(result['pairs'])==1
                    evidence=result['pairs'][0]['evidence']
                    assert len(evidence)==2 and {e['id'] for e in evidence}==set(source_text)
                    assert all(e['revision']==1 and e['page']==1 and e['text'] in source_text[e['id']] for e in evidence)
                    expect(page.get_by_role('status').filter(has_text='对照结果')).to_be_visible()
                    page.get_by_text('新材料 · 查看片段').click(); page.get_by_text('基线 · 查看片段').click()
                    expect(page.get_by_text(source_text[newest['id']],exact=True)).to_be_visible()
                    expect(page.get_by_text(source_text[baseline['id']],exact=True)).to_be_visible()
                    shot('01-local-result'); done('application entry, local result and two-sided evidence')
                    with page.expect_download() as download_info: btn('导出 Markdown').click()
                    download=download_info.value
                    data=Path(download.path()).read_text(encoding='utf-8-sig')
                    assert newest['title'] in data and baseline['title'] in data and all(t in data for t in source_text.values()) and 'v1' in data
                    done('markdown export with citations')
                    before=store.list_items()
                    btn('保存为研究笔记').click()
                    expect(page.get_by_label('笔记内容')).to_contain_text('')
                    assert len(store.list_items())==len(before)
                    draft=page.get_by_label('笔记内容').input_value()
                    assert all(t in draft for t in source_text.values())
                    page.get_by_label('笔记标题').fill('教学样例：独立对照笔记')
                    shot('02-save-draft'); btn('确认保存笔记').click()
                    expect(page.get_by_text('研究笔记已保存到知识库')).to_be_visible()
                    expect(page.get_by_text('研究笔记已保存到知识库')).to_be_hidden(timeout=8000)
                    saved=store.list_items()
                    assert len(saved)==len(before)+1
                    assert all(store.get(x['id'])['pages'][0]['text']==source_text[x['id']] and store.get(x['id'])['revision']==1 for x in (baseline,newest))
                    assert any(i['title']=='教学样例：独立对照笔记' for i in saved)
                    done('confirmed independent note, unchanged sources')
                    # Mutate after the browser has loaded the catalog, to test stale snapshots.
                    store.update(newest['id'],title=newest['title'],tags=[],space='默认空间',revision=1,text=source_text[newest['id']]+' 修订。')
                    with page.expect_response(lambda r:'/api/knowledge/compare' in r.url) as stale_response:
                        btn('开始本机对照').click()
                    assert stale_response.value.status == 400
                    expect(page.get_by_role('alert')).to_contain_text('更新')
                    shot('03-stale-version'); done('stale version rejected')
                    # Select two in the library and enter comparison using that selection.
                    page.get_by_role('navigation').get_by_role('button',name='知识库',exact=True).click()
                    page.get_by_label('选择 '+baseline['title']).check(); page.get_by_label('选择 '+newest['title']).check()
                    page.locator('main').get_by_role('button',name='研究对照',exact=True).click()
                    expect(page.get_by_text('已选 2 / 4',exact=False)).to_be_visible()
                    expect(page.get_by_text('请选择哪一份是新材料',exact=False)).to_be_visible()
                    done('selected materials entry')
                    # Detail entry must preselect and set focus.
                    page.get_by_role('navigation').get_by_role('button',name='知识库',exact=True).click()
                    page.locator('main button').filter(has=page.get_by_text(newest['title'],exact=True)).click()
                    btn('以此作为新材料').click()
                    expect(page.get_by_label('设为新材料 '+newest['title'])).to_be_checked()
                    expect(page.get_by_text('已选 1 / 4',exact=False)).to_be_visible()
                    check_title(baseline['title'])
                    shot('04-detail-entry'); done('detail entry sets focus')
                    page.set_viewport_size({'width':1280,'height':800})
                    dims=page.evaluate('({scroll:document.documentElement.scrollWidth,width:document.documentElement.clientWidth})')
                    assert dims['scroll']<=dims['width'],dims
                    shot('05-desktop')
                    btn('试用教学示例').click()
                    expect(page.get_by_role('status').filter(has_text='教学模拟 · 对照结果')).to_be_visible()
                    demo=page.evaluate('({scroll:document.documentElement.scrollWidth,width:document.documentElement.clientWidth})')
                    assert demo['scroll']<=demo['width'],demo
                    shot('06-desktop-demo')
                    btn('退出教学示例').click()
                    expect(page.get_by_label('设为新材料 '+newest['title'])).to_be_checked()
                    done('1280px comparison and demo width')
                except Exception:
                    shot('failure'); print('FAILED after: '+', '.join(steps),flush=True); raise
                finally:
                    browser.close()
        finally:
            server.shutdown(); thread.join(timeout=3); server.server_close()
    client.answer.assert_not_called()
    client.embed.assert_not_called()
    print('All checks passed: '+', '.join(steps))

if __name__=='__main__': main()
