"""Offline Edge regression of model review using synthetic documents and a fake model."""
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.chat import ChatError
from tools.replay_minimal import isolated, layout
from tools.stream_ui import open_research


def button(scope, name):
    return scope.get_by_role('button', name=name, exact=True)


def memories(workspace):
    return workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})['memories']


def run(browser, width, height):
    with isolated(browser, width=width) as (page, base, workspace, _):
        page.set_viewport_size({'width': width, 'height': height})
        for index in range(10):
            date = f'2024-01-{index + 1:02d}' if index < 4 else f'2024-06-{index - 3:02d}'
            workspace.store.create(kind='note', title=f'盆栽观察 {index + 1}', tags=['具身智能'],
                                   pages=[(1, f'盆栽育苗记录了第 {index + 1} 次环境观察。')], published=date)
        calls, requests = [], []
        mode = {'result': 'limit'}

        def fake_model(system, user):
            payload = json.loads(user)
            calls.append(payload)
            if mode['result'] == 'error':
                raise ChatError('生成模型请求失败（HTTP 401），请检查模型和服务配置。')
            if mode['result'] == 'invalid' and len(calls) == 1:
                return '{"invalid": true}'
            if mode['result'] == 'invalid_review' and 'prior' in payload and len(calls) == 5:
                return '{"invalid": true}'
            if 'prior' not in payload:
                response = {'statement': '旧记录包含环境观察。',
                            'references': [{'source': 1, 'sentence': 1}]}
            elif mode['result'] == 'insufficient':
                response = {'impact': 'insufficient', 'statement': payload['prior']['statement'],
                            'reason': '新材料依据不足，保留原判断。', 'references': []}
            elif mode['result'] == 'addition':
                response = {'impact': 'insufficient', 'statement': payload['prior']['statement'],
                            'reason': '新材料关联不足，保留原判断。',
                            'references': [{'source': 1, 'sentence': 1}],
                            'addition': '新记录补充了观察环境。'}
            else:
                response = {'impact': 'limit', 'statement': '新记录需要核查观察条件。',
                            'reason': '新材料提示需要核查观察条件。',
                            'references': [{'source': 1, 'sentence': 1}]}
            return json.dumps(response, ensure_ascii=False)

        def record(request):
            if request.url.endswith('/api/knowledge/topic/semantic'):
                requests.append(request.post_data_json)

        page.on('request', record)
        with patch('lab.chat.ChatBackend.complete', side_effect=fake_model), \
             patch('lab.model_options.HTTPSConnection') as https:
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({'data': [{'id': 'gpt-4.1'}, {'id': 'gpt-5.1'},
                                                             {'id': 'gpt-4o-audio-preview'}]}).encode()
            open_research(page, base)
            expect(page.get_by_role('heading', name='主动复核')).to_be_visible()
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            expect(dialog.get_by_text('尚未选择生成模型。')).to_be_visible()
            button(dialog, '前往模型与检索').click()
            settings = page.get_by_role('dialog')
            expect(settings.get_by_role('heading', name='模型与检索')).to_be_visible()
            settings.locator('summary').filter(has_text='配置云端 API').click()
            settings.get_by_label('模型名').fill('gpt-4.1')
            settings.get_by_label('OpenAI API 密钥').fill('synthetic-test-only-key')
            button(settings, '载入本次服务').click()
            expect(settings.get_by_text(re.compile('已载入 OpenAI'))).to_be_visible()
            https.assert_not_called()
            button(settings, '查看可用模型').click()
            expect(settings.get_by_text('当前模型 gpt-4.1 可用。')).to_be_visible()
            settings.get_by_label('可用模型').select_option('gpt-5.1')
            button(settings, '切换模型').click()
            expect(settings.get_by_text('模型已切换，请点击「应用设置」使用。')).to_be_visible()
            https.assert_called_once_with('api.openai.com', 443, timeout=15)
            assert workspace.library.providers.snapshot()['openai'].model == 'gpt-5.1'
            button(settings, '应用设置').click()
            expect(settings).to_have_count(0)
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            expect(dialog.get_by_text(re.compile('旧认识（4/4）'))).to_be_visible()
            expect(dialog.get_by_text(re.compile('新材料（6/6）'))).to_be_visible()
            expect(dialog.get_by_text(re.compile('最多 8 次模型调用'))).to_be_visible()
            assert not calls and not requests, '确认前出现模型调用'
            layout(page)
            button(dialog, '开始复核').click()
            expect(dialog.get_by_text(re.compile('已完成 4 条旧认识的复核'))).to_be_visible(timeout=30000)
            assert len(requests) == len(calls) == 8
            assert [r['mode'] for r in requests] == ['baseline'] * 4 + ['review'] * 4
            assert all(r['cloudConfirmed'] is True and r['generator'] == 'OpenAI · gpt-5.1'
                       for r in requests)
            assert all(len(r['materials']) == 6 for r in requests[4:])
            assert all(len(c['sources']) == 6 for c in calls[4:])
            dialog.locator('summary').filter(has_text='核查两侧依据').first.click()
            button(dialog, '复核并新建判断').first.click()
            draft = page.get_by_role('dialog')
            expect(draft.get_by_label('研究判断')).to_have_value('新记录需要核查观察条件。')
            checked = draft.get_by_role('checkbox', checked=True)
            expect(checked).to_have_count(2)
            expect(draft.get_by_label('选择证据 盆栽观察 1', exact=True)).to_be_checked()
            expect(draft.get_by_label('选择证据 盆栽观察 5', exact=True)).to_be_checked()
            button(draft, '检查并确认').click()
            assert not memories(workspace)
            button(draft, '返回编辑').click()
            button(draft, '取消').click()
            assert not memories(workspace), '取消草稿后不应写入'
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            button(dialog, '复核并新建判断').first.click()
            draft = page.get_by_role('dialog')
            button(draft, '检查并确认').click()
            button(draft, '确认保存').click()
            try:
                expect(draft).to_have_count(0)
            except AssertionError:
                print('保存后对话框:', draft.inner_text(), flush=True)
                raise
            assert len(memories(workspace)) == 1
            calls.clear()
            requests.clear()
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            expect(dialog.get_by_label('旧认识来源')).to_have_value('memories')
            button(dialog, '开始复核').click()
            expect(dialog.get_by_text(re.compile('已完成 1 条旧认识的复核'))).to_be_visible(timeout=30000)
            assert len(requests) == 2 and len(calls) == 1
            assert [r['mode'] for r in requests] == ['baseline', 'review']
            button(dialog, '复核并更新判断').click()
            draft = page.get_by_role('dialog')
            expect(draft.get_by_role('checkbox', checked=True)).to_have_count(3)
            for title in ('盆栽观察 1', '盆栽观察 5', '盆栽观察 6'):
                expect(draft.get_by_label('选择证据 ' + title, exact=True)).to_be_checked()
            button(draft, '取消').click()
            assert memories(workspace)[0]['revision'] == 1
            mode['result'] = 'insufficient'
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            button(dialog, '重新复核').click()
            expect(dialog.get_by_text('依据不足 · 保留原认识').first).to_be_visible(timeout=30000)
            expect(button(dialog, '复核并更新判断')).to_have_count(0)
            expect(button(dialog, '另存补充认识')).to_have_count(0)
            assert memories(workspace)[0]['revision'] == 1
            original = memories(workspace)[0]
            mode['result'] = 'addition'
            button(dialog, '重新复核').click()
            expect(dialog.get_by_text('新记录补充了观察环境。')).to_be_visible(timeout=30000)
            button(dialog, '另存补充认识').click()
            draft = page.get_by_role('dialog')
            expect(draft.get_by_role('heading', name='新建判断')).to_be_visible()
            expect(draft.get_by_label('研究判断')).to_have_value('新记录补充了观察环境。')
            expect(draft.get_by_label('选择证据 盆栽观察 6', exact=True)).to_be_checked()
            button(draft, '检查并确认').click()
            assert len(memories(workspace)) == 1
            button(draft, '返回编辑').click()
            button(draft, '取消').click()
            assert len(memories(workspace)) == 1
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            button(dialog, '另存补充认识').click()
            draft = page.get_by_role('dialog')
            button(draft, '检查并确认').click()
            button(draft, '确认保存').click()
            expect(draft).to_have_count(0)
            after_addition = memories(workspace)
            assert len(after_addition) == 2
            unchanged = next(m for m in after_addition if m['id'] == original['id'])
            assert unchanged['revision'] == original['revision']
            assert unchanged['history'] == original['history']
            assert any(m['id'] != original['id'] and
                       m['history'][0]['statement'] == '新记录补充了观察环境。' for m in after_addition)
            mode['result'] = 'invalid'
            calls.clear()
            requests.clear()
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            if dialog.locator('summary').filter(has_text='查看或调整复核范围').count():
                dialog.locator('summary').filter(has_text='查看或调整复核范围').click()
            dialog.get_by_label('旧认识来源').select_option('materials')
            expect(dialog.get_by_text(re.compile('旧认识（4/4）'))).to_be_visible()
            button(dialog, '开始复核').click()
            expect(dialog.get_by_text(re.compile('已完成 3 条旧认识的复核.*1 条未通过校验'))).to_be_visible(timeout=30000)
            expect(dialog.get_by_text('未通过校验，以下结果未采用：')).to_be_visible()
            expect(dialog.locator('li').filter(has_text='盆栽观察 1')).to_be_visible()
            assert len(calls) == len(requests) == 7
            assert [r['mode'] for r in requests] == ['baseline'] * 4 + ['review'] * 3
            mode['result'] = 'invalid_review'
            calls.clear()
            requests.clear()
            button(dialog, '重新复核').click()
            expect(dialog.get_by_text(re.compile('已完成 3 条旧认识的复核.*1 条未通过校验'))).to_be_visible(timeout=30000)
            expect(dialog.locator('li').filter(has_text='盆栽观察 1')).to_be_visible()
            assert len(calls) == len(requests) == 8
            assert [r['mode'] for r in requests] == ['baseline'] * 4 + ['review'] * 4
            mode['result'] = 'error'
            calls.clear()
            requests.clear()
            button(dialog, '重新复核').click()
            expect(dialog.get_by_role('alert')).to_contain_text('HTTP 401', timeout=30000)
            assert len(calls) == 1 and len(requests) == 1, '错误后仍发出额外请求'
            layout(page)
            print(json.dumps({'viewport': [width, height], 'scenario': 'passed'}, ensure_ascii=False), flush=True)


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        try:
            for size in ((1440, 900), (1280, 800)):
                run(browser, *size)
        finally:
            browser.close()


if __name__ == '__main__':
    main()
