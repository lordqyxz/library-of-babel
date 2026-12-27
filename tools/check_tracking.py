"""Offline desktop regression for tracked answers, using synthetic data only.

Run after integrating the tracking UI and rebuilding workspace_static. No real model,
network, user database, or existing experiment data is used.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import button, isolated, layout

TITLE = "合成资料：Atlas9 测试"
OLD = "Atlas9 部署进展如何？Atlas9 的小规模测试发现部署仍有障碍。"
NEW_TITLE = "合成新资料：Atlas9 复测"
NEW = "Atlas9 在受控条件下完成了较大规模复测。"
OTHER_TITLE = "合成未选择资料"
QUESTION = "Atlas9 的小规模测试发现了什么？"
BEFORE = "Atlas9 可能还不适合大规模部署。"
AFTER = "Atlas9 在受控条件下可能具备较大规模部署潜力。"


def mock_seed(_backend, _question, _baseline, documents):
    old = next(d for d in documents if d['phase'] == 'old' and OLD in d['text'])
    return [
        {
            'id': 'b1',
            'kind': 'inference',
            'text': BEFORE,
            'condition': '依据小规模测试',
            'test': '若可比较的复测支持扩大规模',
            'status': 'baseline',
            'reason': '旧测试存在障碍。',
            'evidence': [{'key': old['key'], 'quote': OLD}],
        }
    ]


def mock_compare(_backend, _question, beliefs, documents):
    new = next(d for d in documents if d['phase'] == 'new' and NEW in d['text'])
    assert all(OTHER_TITLE != d['title'] for d in documents), documents
    return [
        {
            **beliefs[0],
            'text': AFTER,
            'status': 'revised',
            'reason': '受控复测扩大了规模。',
            'evidence': [*beliefs[0]['evidence'], {'key': new['key'], 'quote': NEW}],
        }
    ]


def run(browser, width, height):
    with (
        isolated(browser, width=width) as (page, base, workspace, _),
        patch('lab.tracking_reasoning.seed', side_effect=mock_seed),
        patch('lab.tracking_reasoning.compare', side_effect=mock_compare),
        patch.object(workspace.semantic_topics, '_backend', return_value=('OpenAI · synthetic-test', object())),
    ):
        page.set_viewport_size({'width': width, 'height': height})

        # Only the UI receives this synthetic option; no external model can be called.
        def fake_library(route):
            response = route.fetch()
            data = response.json()
            data['generators'] = [*data.get('generators', []), 'OpenAI · synthetic-test']
            route.fulfill(response=response, json=data)

        page.route('**/api/library', fake_library)
        workspace.store.create(kind='note', title=TITLE, tags=[], pages=[(1, OLD)])
        page.goto(base + '#vault', wait_until='networkidle')
        button(page, '向这些资料提问').click()
        page.get_by_label('输入问题', exact=True).fill(QUESTION)
        with page.expect_response('**/api/knowledge/qa/ask') as answered:
            page.get_by_label('输入问题', exact=True).press('Enter')
        assert answered.value.ok, answered.value.text()
        thread = answered.value.json()['thread']
        turn = thread['turns'][-1]
        assert turn['status'] == 'answered' and any(c['evidence'] for c in turn['claims']), turn
        article = page.locator('article').filter(has=page.get_by_role('heading', name=QUESTION, exact=True))
        button(page, '设置').click()
        button(page.get_by_role('dialog'), '模型与检索').click()
        settings = page.get_by_role('dialog', name='模型与检索')
        settings.get_by_label('生成模型').click()
        page.get_by_role('option', name='OpenAI · synthetic-test').click()
        button(settings, '应用设置').click()

        calls = []
        page.on(
            'request',
            lambda req: (
                calls.append((req.url, req.post_data_json))
                if re.search(r'/api/knowledge/tracking/(start|review|pause)$', req.url)
                else None
            ),
        )
        button(article, '持续追踪').click()
        tracking = article.get_by_role('region', name='持续追踪')
        expect(button(tracking, '开始追踪')).to_be_visible()
        page.once('dialog', lambda dialog: dialog.dismiss())
        button(tracking, '开始追踪').click()
        assert not calls, calls
        page.once('dialog', lambda dialog: dialog.accept())
        with page.expect_response('**/api/knowledge/tracking/start') as started:
            button(tracking, '开始追踪').click()
        assert started.value.ok, started.value.text()
        assert started.value.json()['track']['version'] == 1
        assert calls[-1][1]['cloudConfirmed'] is True
        expect(tracking).to_contain_text('追踪中')
        expect(tracking).to_contain_text('原判断')
        layout(page)

        fresh = workspace.store.create(kind='note', title=NEW_TITLE, tags=[], pages=[(1, NEW)])
        workspace.store.create(kind='note', title=OTHER_TITLE, tags=[], pages=[(1, '此资料不应发给模型。')])
        page.goto(base + '#inbox', wait_until='networkidle')
        area = page.get_by_role('region', name='追踪中的问题')
        expect(area).to_contain_text(QUESTION)
        button(area, re.compile(re.escape(QUESTION))).click()
        article = page.locator('article').filter(has=page.get_by_role('heading', name=QUESTION, exact=True))
        tracking = article.get_by_role('region', name='持续追踪')
        expect(tracking).to_be_visible()
        expect(tracking).to_contain_text(NEW_TITLE)
        expect(tracking).to_contain_text(OTHER_TITLE)
        tracking.get_by_label(NEW_TITLE, exact=True).check()
        count = len(calls)
        page.once('dialog', lambda dialog: dialog.dismiss())
        button(tracking, '复核所选 1 份').click()
        assert len(calls) == count, calls
        page.once('dialog', lambda dialog: dialog.accept())
        with page.expect_response('**/api/knowledge/tracking/review') as reviewed:
            button(tracking, '复核所选 1 份').click()
        assert reviewed.value.ok, reviewed.value.text()
        assert reviewed.value.request.post_data_json['versions'] == {fresh['id']: 1}
        expect(tracking).to_contain_text(BEFORE)
        expect(tracking).to_contain_text(AFTER)
        tracking.get_by_text('条件与引用', exact=True).first.click()
        expect(tracking).to_contain_text('旧引文')
        expect(tracking).to_contain_text('新引文')
        button(tracking, re.compile(re.escape(NEW_TITLE) + r'.*v1')).click()
        expect(page.get_by_role('dialog', name=NEW_TITLE)).to_contain_text(NEW)
        page.keyboard.press('Escape')
        tracking.get_by_text('查看旧版（1）', exact=True).click()
        expect(tracking).to_contain_text(BEFORE)
        with page.expect_response('**/api/knowledge/tracking/pause') as paused:
            button(tracking, '暂停').click()
        assert paused.value.ok and paused.value.json()['track']['active'] is False
        page.reload(wait_until='networkidle')
        article = page.locator('article').filter(has=page.get_by_role('heading', name=QUESTION, exact=True))
        tracking = article.get_by_role('region', name='持续追踪')
        if not tracking.is_visible():
            button(article, re.compile('持续追踪')).click()
        expect(tracking).to_contain_text('已暂停')
        expect(tracking).to_contain_text(AFTER)
        with page.expect_response('**/api/knowledge/tracking/pause') as resumed:
            button(tracking, '恢复').click()
        assert resumed.value.ok and resumed.value.json()['track']['active'] is True
        expect(tracking).to_contain_text('追踪中')
        layout(page)
        button(page, '设置').click()
        settings = page.get_by_role('dialog', name='设置')
        settings.get_by_text('插件内核', exact=True).click()
        selector = settings.locator('select').first
        expect(selector).to_be_visible()
        pi_option = selector.locator('option[value="pi"]')
        if pi_option.is_disabled():
            expect(pi_option).to_be_disabled()
        else:
            with page.expect_response('**/api/runtime/kernel') as changed:
                selector.select_option('pi')
            assert changed.value.ok, changed.value.text()
            expect(selector).to_have_value('pi')
            page.reload(wait_until='networkidle')
            button(page, '设置').click()
            settings = page.get_by_role('dialog', name='设置')
            settings.get_by_text('插件内核', exact=True).click()
            expect(settings.locator('select').first).to_have_value('pi')
        print(
            json.dumps(
                {'viewport': [width, height], 'tracking': 'passed', 'kernel': 'passed'}, ensure_ascii=False
            ),
            flush=True,
        )


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        try:
            for width, height in ((1440, 900), (1280, 800)):
                run(browser, width, height)
        finally:
            browser.close()


if __name__ == '__main__':
    main()
