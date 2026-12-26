"""Isolated real-browser acceptance for the workspace; no live services or user data."""
import json
import re
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server
from playwright.sync_api import sync_playwright, expect

OUT = ROOT / 'tmp' / 'workspace-check'
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'failure.png').unlink(missing_ok=True)
DAY = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
PUBDATE = format_datetime(datetime.now(timezone.utc))
TITLE = '机械臂抓取积木的真机实验'
RSS = f'''<rss><channel><item><title>{TITLE}</title><description>研究人员展示了真实机械臂抓取积木的过程。</description><link>https://www.qbitai.com/2026/10/112233.html</link><pubDate>{PUBDATE}</pubDate></item></channel></rss>'''.encode()


def main():
    checks = []
    with tempfile.TemporaryDirectory(prefix='shiye-accept-') as tmp, \
         patch('lab.server.today', return_value=DAY), \
         patch('lab.newsroom.today', return_value=DAY), \
         patch('lab.workspace.today', return_value=DAY), \
         patch('lab.feeds._download', return_value=RSS), \
         patch('lab.investigate.read_article', side_effect=AssertionError('external article blocked')), \
         patch('lab.chat.ChatBackend.complete', side_effect=AssertionError('generation blocked')):
        client = Mock(spec=Ollama, port=11434)
        client.models.return_value = (None, [])
        server = None
        thread = None
        def start():
            nonlocal server, thread
            server = Server(0, Library(client), folder=Path(tmp))
            assert server.server_port not in (8765, 8766)
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            return f'http://127.0.0.1:{server.server_port}'
        def stop():
            server.shutdown(); thread.join(timeout=3); server.server_close()
        base = start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel='msedge', headless=True)
                context = browser.new_context(viewport={'width': 1440, 'height': 900})
                context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base + '/') else route.abort())
                page = context.new_page()
                page.set_default_timeout(8000)
                def shot(name):
                    page.screenshot(path=str(OUT / (name + '.png')), full_page=True)
                def done(name):
                    checks.append(name); print('PASS', name, flush=True)
                def button(name):
                    return page.get_by_role('button', name=name, exact=True)
                try:
                    page.goto(base+'/?classic=1', wait_until='networkidle')
                    button('导入示例资料').click()
                    expect(page.get_by_text('3 条资料 · 最近更新')).to_be_visible()
                    done('three samples'); shot('01-samples')
                    button('新建笔记').click()
                    page.get_by_label('标题', exact=True).fill('验收手记')
                    page.get_by_label('笔记正文').fill('机械臂夹爪标定需要复核张力。')
                    button('保存笔记').click()
                    expect(page.get_by_text('机械臂夹爪标定需要复核张力。')).to_be_visible()
                    button('编辑').click()
                    page.get_by_label('笔记正文').fill('机械臂夹爪标定需要复核张力，修订后再次检查。')
                    button('保存修改').click()
                    button('历史版本').click()
                    page.get_by_label('选择版本').select_option(index=1)
                    expect(page.get_by_text('机械臂夹爪标定需要复核张力。', exact=True)).to_be_visible()
                    shot('02-history')
                    page.keyboard.press('Escape')
                    expect(page.get_by_label('选择版本')).to_be_hidden()
                    page.wait_for_timeout(500)
                    button('关联材料').click()
                    links = page.get_by_role('dialog', name='关联材料').locator('li button').nth(1)
                    links.click()
                    expect(page.get_by_text('已关联', exact=False).first).to_be_visible()
                    page.keyboard.press('Escape')
                    expect(page.get_by_label('搜索关联材料')).to_be_hidden()
                    page.wait_for_timeout(500)
                    done('note, edit, history, manual link')
                    button('归档').click(); button('确认归档').click()
                    button('已归档').click(); page.get_by_role('button', name='验收手记', exact=False).click(); button('恢复材料').click()
                    done('archive and restore')
                    button('关系图谱').click()
                    page.get_by_label('按标题搜索中心材料').fill('验收手记')
                    page.get_by_role('option', name='验收手记', exact=False).click()
                    expect(page.get_by_label('打开中心材料 验收手记')).to_be_visible()
                    expect(page.get_by_text('手动关联', exact=True).first).to_be_visible()
                    shot('03-map')
                    page.get_by_role('button', name=re.compile('^设为中心 ')).first.click()
                    page.get_by_label('返回上一份中心材料').click()
                    expect(page.get_by_label('打开中心材料 验收手记')).to_be_visible()
                    button('基于本组提问').click()
                    expect(page.get_by_text('验收手记', exact=True).first).to_be_visible()
                    page.get_by_label('输入问题').fill('机械臂夹爪标定需要复核什么？')
                    button('提交问题').click()
                    expect(page.get_by_label('问答结果')).to_be_visible()
                    expect(page.get_by_label('问答结果').get_by_text('BM25 关键词', exact=False).first).to_be_visible()
                    page.get_by_label('查看出处 [1]').click()
                    expect(button('打开当前版本')).to_be_visible()
                    shot('04-citation'); page.keyboard.press('Escape')
                    done('map to question and clickable BM25 citation')
                    button('知识库').click()
                    page.locator('input[type=file]').set_input_files({'name':'验收持久文件.md','mimeType':'text/markdown','buffer':('# 持久资料\n' + '机械臂实验记录。' * 80 + '独特末尾校准短语').encode()})
                    button('导入 1 份资料').click()
                    expect(page.get_by_role('button', name='验收持久文件.md', exact=False)).to_be_visible()
                    page.get_by_label('搜索知识库').fill('独特末尾校准短语')
                    expect(page.get_by_text('1 条资料 · 最近更新')).to_be_visible()
                    expect(page.get_by_role('button', name='验收持久文件.md', exact=False)).to_be_visible()
                    page.get_by_label('清除搜索').click()
                    done('long document full-text search')
                    stop(); base = start()
                    page.goto(base+'/?classic=1', wait_until='networkidle')
                    expect(page.get_by_role('button', name='验收持久文件.md', exact=False)).to_be_visible()
                    done('markdown persists after restart'); shot('05-restart')
                    # Populate the real subscription ledger from the mocked RSS, then use the GUI.
                    result = page.evaluate("""async () => { const r = await fetch('/api/sync', {method:'POST',headers:{'X-Lab':'1','Content-Type':'application/json'},body:JSON.stringify({ids:['qbitai']})}); return await r.json() }""")
                    assert result.get('added') == 1, result
                    page.reload(wait_until='networkidle'); button('新闻情报').click()
                    page.get_by_role('button', name='阅读 ' + TITLE).click()
                    button('存入知识库').click(); button('确认保存').click()
                    expect(page.get_by_role('heading', name=TITLE, exact=True)).to_be_visible()
                    catalog = page.evaluate("async () => (await fetch('/api/knowledge', {headers:{'X-Lab':'1'}})).json()")
                    assert any(item['title'] == TITLE and item['kind'] == 'news' for item in catalog['items'])
                    done('save news from detail'); shot('06-news')
                    page.keyboard.press('Escape')
                    button('管理').click()
                    button('研究任务').click(); expect(page.get_by_role('heading', name='最近运行')).to_be_visible(); shot('07-runs')
                    button('插件管理').click(); expect(page.get_by_text('这些工具由知识库和应用共享', exact=False)).to_be_visible(); shot('08-plugins')
                    done('task log and plugins')
                    page.set_viewport_size({'width':1280,'height':800})
                    page.reload(wait_until='networkidle')
                    expect(button('管理')).to_have_attribute('aria-expanded', 'true')
                    expect(button('插件管理')).to_have_attribute('aria-current', 'page')
                    dims = page.evaluate('({scroll:document.documentElement.scrollWidth, width:document.documentElement.clientWidth})')
                    assert dims['scroll'] <= dims['width'], dims
                    shot('09-desktop'); done('1280px desktop and active management route')
                except Exception:
                    shot('failure')
                    print('FAILED after:', ', '.join(checks), flush=True)
                    raise
                finally:
                    browser.close()
        finally:
            stop()
    print('All checks passed:', ', '.join(checks))

if __name__ == '__main__':
    main()








