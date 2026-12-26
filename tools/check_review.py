"""Offline desktop regression for active review; uses only synthetic notes and a temporary database."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import isolated, layout


OLD = "温室番茄在模拟条件下测得叶片温度为 24℃。"
NEW = "温室番茄在实地条件下测得叶片温度为 26℃。"


def compact(workspace):
    return workspace.get('/api/knowledge/topic', {'id': ['embodied'], 'compact': ['1']})


def button(scope, name):
    return scope.get_by_role('button', name=name, exact=True)


def run(browser, width, height):
    with isolated(browser, width=width) as (page, base, workspace, _):
        page.set_viewport_size({'width': width, 'height': height})
        old = workspace.store.create(kind='note', title='温室测量：模拟观察', tags=['具身智能'],
                                     pages=[(1, OLD)], published='2024-01-01')
        new = workspace.store.create(kind='note', title='温室测量：现场观察', tags=['具身智能'],
                                     pages=[(1, NEW)], published='2024-06-01')
        initial = compact(workspace)
        proposal = next(p for p in initial['proposals'] if p['evidence']['id'] == old['id'])
        assert any(e['id'] == new['id'] for e in proposal['pending']), '真实复核接口未生成合成材料对照'
        assert not initial['memories']
        page.goto(base + '#space/embodied', wait_until='networkidle')
        expect(page.get_by_role('heading', name='主动复核', exact=True)).to_be_visible()
        section = page.locator('section').filter(has=page.get_by_role('heading', name='主动复核', exact=True))
        card = section.locator('article').first
        expect(card).to_contain_text(OLD)
        card.locator('summary').filter(has_text='核查两侧依据').click()
        expect(card).to_contain_text(OLD)
        expect(card).to_contain_text(NEW)
        layout(page)
        button(card, '复核并新建判断').click()
        dialog = page.get_by_role('dialog')
        expect(dialog).to_be_visible()
        layout(page)
        button(dialog, '检查并确认').click()
        expect(button(dialog, '确认保存')).to_be_visible()
        assert not compact(workspace)['memories']
        button(dialog, '返回编辑').click()
        button(dialog, '取消').click()
        expect(dialog).to_have_count(0)
        assert not compact(workspace)['memories'], '取消后意外写入判断'
        button(card, '复核并新建判断').click()
        button(dialog, '检查并确认').click()
        button(dialog, '确认保存').click()
        expect(dialog).to_have_count(0)
        expect(page.get_by_text(OLD, exact=True).first).to_be_visible()
        after = compact(workspace)
        assert len(after['memories']) == 1
        memory = after['memories'][0]
        assert memory['revision'] == 1 and len(memory['history']) == 1
        assert {e['id'] for e in memory['history'][0]['evidence']} == {old['id'], new['id']}
        assert not memory['pending']
        assert old['id'] not in {p['evidence']['id'] for p in after['proposals']}
        assert new['id'] not in {p['evidence']['id'] for p in after['proposals']}
        history = page.locator('summary').filter(has_text=re.compile(r'依据与历史|历史版本')).first
        expect(history).to_be_visible()
        history.click()
        expect(page.get_by_text(OLD, exact=True).last).to_be_visible()
        button(page, '更新判断').click()
        page.get_by_label('修改理由', exact=True).fill('复核记录')
        page.get_by_label('复核结果', exact=True).select_option('insufficient')
        button(dialog, '检查并确认').click()
        assert compact(workspace)['memories'][0]['revision'] == 1
        button(dialog, '确认保存').click()
        expect(dialog).to_have_count(0)
        revised = compact(workspace)['memories'][0]
        assert revised['revision'] == 2 and len(revised['history']) == 2
        assert revised['history'][1]['statement'] == OLD
        page.locator('summary').filter(has_text='依据与历史 · 2 版').click()
        expect(page.get_by_text('第 1 版', exact=False).first).to_be_visible()
        aside = page.locator('aside')
        expect(button(aside, '知识库')).to_be_visible()
        expect(button(aside, '待阅读')).to_be_visible()
        tools = button(aside, '研究工具')
        expect(tools).to_have_attribute('aria-expanded', 'false')
        expect(button(aside, '概念沿革')).to_have_count(0)
        expect(button(aside, '知识图谱')).to_have_count(0)
        expect(button(aside, '研究对照')).to_have_count(0)
        tools.focus()
        page.keyboard.press('Enter')
        expect(tools).to_have_attribute('aria-expanded', 'true')
        for name, route in [('概念沿革', '#concepts'), ('知识图谱', '#graph'), ('研究对照', '#compare')]:
            button(aside, name).click()
            expect(page).to_have_url(re.compile(re.escape(route)))
            layout(page)
            button(aside, '具身智能').click()
            expect(page).to_have_url(re.compile(r'#space/embodied'))
            expect(page.get_by_role('heading', name='主动复核', exact=True)).to_be_visible()
        layout(page)
        print(json.dumps({'viewport': [width, height], 'review': 'passed', 'cancel': 'passed',
                          'save_and_history': 'passed', 'navigation': 'passed'}, ensure_ascii=False), flush=True)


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
