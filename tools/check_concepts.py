"""Isolated desktop acceptance for concept timelines; no real services or user data."""
from pathlib import Path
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

OUT = ROOT / 'tmp' / 'concepts-check'
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'failure.png').unlink(missing_ok=True)


def main():
    completed = []
    with tempfile.TemporaryDirectory(prefix='shiye-concepts-') as folder, \
         patch('lab.feeds._download', side_effect=AssertionError('network forbidden')), \
         patch('lab.investigate.read_article', side_effect=AssertionError('network forbidden')), \
         patch('lab.chat.ChatBackend.complete', side_effect=AssertionError('generation forbidden')), \
         patch('lab.server.backends', return_value={}):
        engine = Mock(spec=Ollama, port=11434)
        engine.models.return_value = (None, [])
        engine.answer.side_effect = AssertionError('generation forbidden')
        engine.embed.side_effect = AssertionError('embedding forbidden')
        server = Server(0, Library(engine), folder=Path(folder))
        assert server.server_port not in (8765, 8766)
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel='msedge', headless=True)
                context = browser.new_context(viewport={'width':1440,'height':900})
                context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base + '/') else route.abort())
                page = context.new_page()
                page.set_default_timeout(8000)
                def btn(name): return page.get_by_role('button', name=name, exact=True)
                def shot(name): page.screenshot(path=str(OUT / (name + '.png')), full_page=True)
                def done(name): completed.append(name); print('PASS ' + name, flush=True)
                def card(title): return page.locator('article').filter(has=page.get_by_role('heading', name=title, exact=True))
                try:
                    page.goto(base + '/?classic=1#concepts', wait_until='networkidle')
                    expect(btn('查看仿真到现实迁移示例')).to_be_visible()
                    before = server.workspace.catalog()
                    btn('查看仿真到现实迁移示例').click()
                    expect(page.get_by_text('选编示例 · 只读 · 不写入知识库')).to_be_visible()
                    assert server.workspace.catalog() == before
                    assert page.locator('main').get_by_role('button', name='保存沿革', exact=True).count() == 0
                    assert page.locator('main').get_by_role('button', name='研究对照', exact=True).count() == 0
                    assert page.get_by_role('button', name='打开知识条目').count() == 0
                    expect(page.locator('article').first).to_be_visible()
                    page.get_by_text('查看选编摘要与来源').first.click()
                    expect(page.get_by_role('link', name='打开来源').first).to_be_visible()
                    shot('01-demo')
                    btn('退出示例').click()
                    done('empty-library read-only demo')
                    store = server.workspace.store
                    early = store.create(kind='note', title='实验甲：早期记录', tags=[], pages=[(1,'教学概念 sim-to-real 使用仿真与夹爪校准。')], published='2023-01-01T09:30:00+08:00', source='教学来源', url='https://example.org/early')
                    late = store.create(kind='note', title='实验乙：后期记录', tags=[], pages=[(1,'教学概念 sim-to-real 使用触觉反馈与动态控制。')], published='2023-01-01T15:45:00+08:00', source='教学来源', url='https://example.org/late')
                    unknown = store.create(kind='note', title='实验丙：待确认', tags=[], pages=[(1,'教学概念 sim-to-real 用于安全夹爪。')])
                    store.create(kind='note', title='无关资料', tags=[], pages=[(1,'合成气象记录。')])
                    page.reload(wait_until='networkidle')
                    name_box=page.get_by_label('概念名称').bounding_box();alias_box=page.get_by_label('概念别名').bounding_box()
                    assert abs(name_box['y']-alias_box['y'])<2 and abs(name_box['height']-alias_box['height'])<2
                    page.get_by_label('概念名称').fill('教学概念')
                    page.get_by_label('概念别名').fill('sim-to-real')
                    btn('梳理概念').click()
                    expect(card(early['title'])).to_be_visible()
                    expect(card(late['title'])).to_be_visible()
                    expect(page.get_by_role('heading', name='日期待确认', exact=False)).to_be_visible()
                    expect(card(unknown['title'])).to_be_visible()
                    assert card('无关资料').count() == 0
                    first = page.locator('article').nth(0)
                    expect(first.get_by_role('heading', name=early['title'])).to_be_visible()
                    card(early['title']).get_by_text('查看摘录与来源').click()
                    expect(card(early['title']).get_by_text('第 1 页', exact=False).first).to_be_visible()
                    assert card(early['title']).get_by_role('link', name='打开来源').get_attribute('href') == 'https://example.org/early'
                    card(early['title']).get_by_role('button', name='打开知识条目').click()
                    expect(page.get_by_role('button', name='关闭面板')).to_be_visible()
                    page.get_by_role('button', name='关闭面板').click()
                    expect(page.get_by_role('button', name='关闭面板')).to_be_hidden()
                    shot('02-trace')
                    done('dated and undated nodes, source and item')
                    card(unknown['title']).get_by_text('补充日期与阶段解读').click()
                    page.get_by_label('材料日期 ' + unknown['title']).fill('2024-04-03')
                    page.get_by_label('阶段解读 ' + unknown['title']).fill('这条材料需要核对夹爪安全。从采集转到学习阶段。')
                    btn('更新梳理').click()
                    expect(card(unknown['title']).get_by_text('2024-04-03')).to_be_visible()
                    expect(page.get_by_text('有未保存的补充', exact=False)).to_be_visible()
                    overview = page.locator('details').filter(has=page.get_by_text('沿革概览', exact=False))
                    overview.locator('summary').click()
                    expect(overview.get_by_text('同日无确切时间时不推断先后', exact=False)).to_be_visible()
                    expect(overview.get_by_text('09:30:00 北京时间')).to_be_visible()
                    expect(overview.get_by_text('15:45:00 北京时间')).to_be_visible()
                    expect(card(early['title']).get_by_text('09:30:00', exact=False)).to_be_visible()
                    expect(card(late['title']).get_by_text('15:45:00', exact=False)).to_be_visible()
                    expect(overview.get_by_text('这条材料需要核对夹爪安全。从采集转到学习阶段。', exact=False)).to_be_visible()
                    overview.get_by_role('button', name='2024-04-03', exact=False).click()
                    assert card(unknown['title']).evaluate('(el) => document.activeElement === el')
                    shot('05-overview')
                    btn('保存沿革').click()
                    expect(page.get_by_text('概念沿革已保存')).to_be_visible()
                    expect(card(unknown['title']).get_by_text('2024-04-03')).to_be_visible()
                    expect(card(unknown['title']).get_by_text('这条材料需要核对夹爪安全。从采集转到学习阶段。').first).to_be_visible()
                    concept = server.workspace.concepts.list()['concepts'][0]
                    stored = server.workspace.concepts.run({'id':concept['id']})
                    assert any(n['id']==unknown['id'] and n['revision']==1 and n['date']=='2024-04-03' for n in stored['notes'])
                    shot('03-saved')
                    card(unknown['title']).get_by_text('补充日期与阶段解读').click()
                    page.get_by_label('阶段解读 ' + unknown['title']).fill('尚未保存的暂记')
                    btn('新建沿革').click()
                    expect(page.get_by_role('dialog', name='放弃未保存的内容？')).to_be_visible()
                    btn('继续编辑').click()
                    expect(page.get_by_role('dialog', name='放弃未保存的内容？')).to_be_hidden()
                    page.wait_for_timeout(500)
                    expect(page.get_by_label('阶段解读 ' + unknown['title'])).to_have_value('尚未保存的暂记')
                    btn('新建沿革').click()
                    btn('放弃并继续').click()
                    page.get_by_role('button', name='教学概念', exact=False).click()
                    expect(card(unknown['title']).get_by_text('这条材料需要核对夹爪安全。从采集转到学习阶段。').first).to_be_visible()
                    done('manual date, interpretation, save and reopen')
                    store.update(unknown['id'], title=unknown['title'], tags=[], space='默认空间', revision=1, text='教学概念 sim-to-real 的修订记录。')
                    btn('新建沿革').click()
                    page.get_by_role('button', name='教学概念', exact=False).click()
                    expect(card(unknown['title'])).to_be_visible()
                    expect(card(unknown['title']).get_by_text('日期待确认')).to_be_visible()
                    assert card(unknown['title']).get_by_text('这条材料需要核对夹爪安全。从采集转到学习阶段。').count() == 0
                    expect(page.get_by_text('未应用到当前版本', exact=False)).to_be_visible()
                    page.get_by_text('回看过期版本解读', exact=False).click()
                    expect(page.get_by_text('这条材料需要核对夹爪安全。从采集转到学习阶段。')).to_be_visible()
                    shot('06-stale-history')
                    done('stale interpretation not transferred')
                    page.get_by_label('选择对照材料 ' + early['title']).check()
                    page.get_by_label('选择对照材料 ' + late['title']).check()
                    page.get_by_label('选择新材料').select_option(label=late['title'])
                    card(unknown['title']).get_by_text('补充日期与阶段解读').click()
                    page.get_by_label('阶段解读 ' + unknown['title']).fill('待确认的沿革说明')
                    page.locator('main').get_by_role('button', name='研究对照', exact=True).click()
                    expect(page.get_by_role('dialog', name='放弃未保存的内容？')).to_be_visible()
                    btn('继续编辑').click()
                    expect(page.get_by_role('dialog', name='放弃未保存的内容？')).to_be_hidden()
                    expect(page.get_by_label('阶段解读 ' + unknown['title'])).to_have_value('待确认的沿革说明')
                    expect(page.get_by_label('选择对照材料 ' + early['title'])).to_be_checked()
                    expect(page.get_by_label('选择对照材料 ' + late['title'])).to_be_checked()
                    expect(page.get_by_label('选择新材料')).to_have_value(late['id'])
                    page.locator('main').get_by_role('button', name='研究对照', exact=True).press('Enter')
                    expect(page.get_by_role('dialog', name='放弃未保存的内容？')).to_be_visible()
                    btn('放弃并继续').click()
                    expect(page.get_by_label('设为新材料 ' + late['title'])).to_be_checked()
                    expect(page.get_by_label('选择对照材料 ' + early['title'])).to_be_checked()
                    expect(page.get_by_label('关注的问题')).to_have_value('教学概念如何变化？')
                    shot('04-compare')
                    done('compare selected earlier and later material')
                except Exception:
                    shot('failure')
                    print('FAILED after: ' + ', '.join(completed), flush=True)
                    raise
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()
        engine.answer.assert_not_called()
        engine.embed.assert_not_called()
    print('All checks passed: ' + ', '.join(completed))

if __name__ == '__main__':
    main()
