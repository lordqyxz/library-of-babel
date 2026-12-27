"""Offline desktop checks for full-text review with synthetic files and mocked model responses."""
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import isolated, layout
from tools.stream_ui import open_research


def button(scope, name):
    return scope.get_by_role('button', name=name, exact=True)


def run(browser, width, height):
    with isolated(browser, width=width) as (page, base, workspace, _):
        page.set_viewport_size({'width': width, 'height': height})
        old_text = '温室番茄叶面温度随风速升高而降低。'
        new_text = '高湿温室番茄叶面温度随风速升高变化较小。'
        old = workspace.store.create(kind='file', title='合成温室旧论文', tags=['具身智能'],
                                     pages=[(1, old_text)], published='')
        new = workspace.store.create(kind='file', title='合成温室新论文', tags=['具身智能'],
                                     pages=[(1, new_text)], published='2025-01-01')
        updates, calls, prompts = [], [], []
        scenario = {'impact': 'limit'}

        def record(req):
            if req.url.endswith('/api/knowledge/update'):
                updates.append(req.post_data_json)
        page.on('request', record)

        def fake_model(system, user):
            payload = json.loads(user)
            prompts.append(payload)
            if 'prior' in payload and scenario['impact'] == 'insufficient':
                result = {'impact': 'insufficient', 'reason': '现场证据不足。', 'references': []}
            elif 'prior' in payload:
                result = {'impact': 'limit', 'statement': '在高湿温室番茄条件下，相比低风速，高风速对叶面温度的降低可能较小。',
                          'reason': '高湿温室番茄记录显示叶面温度变化较小。',
                          'references': [{'source': 1, 'sentence': 1}]}
            else:
                result = {'statement': '在温室番茄条件下，相比低风速，高风速可能使叶面温度降低。',
                          'observation': '温室番茄叶面温度随风速升高而降低。',
                          'falsifier': '若复测温室番茄叶面温度时未出现下降，预测不成立。',
                          'references': [{'source': 1, 'sentence': 1}]}
            return json.dumps(result, ensure_ascii=False)

        def record_semantic(req):
            if req.url.endswith('/api/knowledge/topic/semantic'):
                calls.append(req.post_data_json)
        page.on('request', record_semantic)
        with patch('lab.chat.ChatBackend.complete', side_effect=fake_model):
            page.goto(base + '#vault', wait_until='networkidle')
            page.get_by_role('button', name=re.compile('合成温室旧论文')).first.click()
            sheet = page.get_by_role('dialog')
            button(sheet, '编辑').click()
            expect(sheet.get_by_label('发表日期')).to_have_value('')
            sheet.get_by_label('发表日期').fill('2024-01-01')
            button(sheet, '保存修改').click()
            expect(sheet.get_by_text('发布于 2024-01-01')).to_be_visible()
            assert updates[-1]['published'] == '2024-01-01'
            button(sheet, '编辑').click()
            sheet.get_by_label('标题').fill('合成温室旧论文修订')
            button(sheet, '保存修改').click()
            expect(sheet.get_by_text('合成温室旧论文修订')).to_be_visible()
            assert 'published' not in updates[-1]
            button(sheet, '编辑').click()
            sheet.get_by_label('发表日期').fill('')
            button(sheet, '保存修改').click()
            expect(sheet.get_by_text('发布于 2024-01-01')).to_have_count(0)
            assert updates[-1]['published'] == ''
            button(sheet, '编辑').click()
            sheet.get_by_label('发表日期').fill('2024-01-01')
            button(sheet, '保存修改').click()
            expect(sheet.get_by_text('发布于 2024-01-01')).to_be_visible()
            button(sheet, '关闭面板').click()

            open_research(page, base)
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            button(dialog, '前往模型与检索').click()
            settings = page.get_by_role('dialog')
            settings.locator('summary').filter(has_text='配置云端 API').click()
            settings.get_by_label('模型名').fill('synthetic-model')
            settings.get_by_label('OpenAI API 密钥').fill('synthetic-test-only-key')
            button(settings, '载入本次服务').click()
            expect(settings.get_by_text(re.compile('已载入 OpenAI'))).to_be_visible()
            button(settings, '应用设置').click()
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            study = dialog.get_by_label('从全文检验预测')
            expect(study).not_to_be_checked()
            expect(dialog.get_by_text(re.compile('前 4000 字内可用原句'))).to_be_visible()
            study.check()
            expect(dialog.get_by_text(re.compile('逐页在本机选择.*12000'))).to_be_visible()
            assert not calls, '开始前出现请求'
            layout(page)
            button(dialog, '开始复核').click()
            expect(dialog.get_by_text(re.compile('已完成 1 条旧认识的复核'))).to_be_visible()
            assert [c['mode'] for c in calls] == ['baseline', 'review']
            assert all(c.get('study') is True for c in calls)
            expect(dialog.get_by_text('原文观察：')).to_be_visible()
            expect(dialog.get_by_text('待验证判断：')).to_be_visible()
            expect(dialog.get_by_text('可能推翻的条件：')).to_be_visible()
            expect(dialog.get_by_text('在高湿温室番茄条件下，相比低风速，高风速对叶面温度的降低可能较小。')).to_be_visible()
            dialog.locator('summary').filter(has_text='核查两侧依据').click()
            expect(dialog.get_by_text(old_text, exact=True)).to_be_visible()
            expect(dialog.get_by_text(new_text, exact=True)).to_be_visible()
            button(dialog, '复核并新建判断').click()
            draft = page.get_by_role('dialog')
            expect(draft.get_by_label('研究判断')).to_have_value('在高湿温室番茄条件下，相比低风速，高风速对叶面温度的降低可能较小。')
            expect(draft.get_by_role('checkbox', checked=True)).to_have_count(2)
            button(draft, '检查并确认').click()
            assert not workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})['memories']
            button(draft, '返回编辑').click()
            button(draft, '取消').click()
            assert not workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})['memories']
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            scenario['impact'] = 'insufficient'
            button(dialog, '重新复核').click()
            expect(dialog.get_by_text('依据不足 · 待验证')).to_be_visible()
            button(dialog, '保留为待验证判断').click()
            draft = page.get_by_role('dialog')
            expect(draft.get_by_label('研究判断')).to_have_value(re.compile('^待验证：'))
            expect(draft.get_by_label('修改理由')).to_have_value(re.compile('原文观察'))
            expect(draft.get_by_label('研究判断')).to_have_value(re.compile('检验条件：若复测.*预测不成立。'))
            pending = draft.get_by_label('研究判断').input_value()
            draft.get_by_label('修改理由').fill('仅供个人查看的手动备注')
            expect(draft.get_by_role('checkbox', checked=True)).to_have_count(1)
            button(draft, '检查并确认').click()
            button(draft, '确认保存').click()
            expect(draft).to_have_count(0)
            saved, = workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})['memories']
            assert saved['history'][0]['statement'] == pending
            assert len(saved['history'][0]['evidence']) == 1
            button(page, '模型复核').click()
            dialog = page.get_by_role('dialog')
            scenario['impact'] = 'limit'
            expect(dialog.get_by_label('旧认识来源')).to_have_value('memories')
            dialog.get_by_label('从全文检验预测').check()
            previous_count = len(prompts)
            button(dialog, '开始复核').click()
            edit = dialog.get_by_role('button', name=re.compile('复核并.*判断'))
            expect(edit).to_be_visible()
            assert len(prompts) == previous_count + 1
            assert prompts[-1]['prior']['statement'] == pending
            assert '仅供个人查看的手动备注' not in json.dumps(prompts[-1], ensure_ascii=False)
            edit.click()
            draft = page.get_by_role('dialog')
            button(draft, '检查并确认').click()
            button(draft, '确认保存').click()
            expect(draft).to_have_count(0)
            revised, = workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})['memories']
            assert revised['id'] == saved['id'] and revised['revision'] == 2
            assert revised['history'][1]['statement'] == pending
            assert len(revised['history'][0]['evidence']) == 2
            layout(page)
            print(json.dumps({'viewport': [width, height], 'paper_review': 'passed', 'published_date': 'passed'}, ensure_ascii=False), flush=True)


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
