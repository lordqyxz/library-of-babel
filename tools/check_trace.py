"""Offline desktop acceptance for automatic traces, using only synthetic temporary data."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import argparse
import json
import sys

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.replay_minimal import button, isolated, layout

TITLES = ["合成材料甲", "合成材料乙", "合成材料丙"]
TEXTS = ["合成原句甲。", "合成原句乙。", "合成原句丙。"]
LOCAL, CLOUD = "本机 · 合成模型", "OpenAI · 合成模型"


def run(browser, width, record_dir=None):
    calls = []
    backends = {LOCAL: SimpleNamespace(cloud=False), CLOUD: SimpleNamespace(cloud=True)}
    def analyze(backend, items, prior=None):
        calls.append((backend.cloud, [x['id'] for x in items], prior is not None))
        def ev(item):
            return {"id": item['id'], "revision": item['revision'], "page": 1,
                    "excerpt": item['pages'][0]['text']}
        if prior is None:
            return {"edges": [{"from": items[0]['id'], "to": items[1]['id'], "kind": "reports",
                               "reason": "合成关系理由", "evidence": [ev(items[0]), ev(items[1])]}],
                    "claims": [{"id": "c1", "statement": "合成旧判断", "test": "合成检验", "evidence": [ev(items[0])]},
                               {"id": "c2", "statement": "合成另一判断", "test": "检验", "evidence": [ev(items[1])]}],
                    "updates": [], "stats": {"discarded": {"edges": 0}}}
        return {"edges": [], "claims": [], "updates": [
            {"claimId": "c2", "impact": "insufficient", "statement": "不足", "reason": "合成条件不足", "evidence": [ev(items[0])]},
            {"claimId": "c1", "impact": "limit", "statement": "合成收窄判断", "reason": "合成收窄原因", "evidence": [ev(items[0])]}],
            "stats": {"discarded": {"updates": 0}}}
    with patch('lab.server.backends', return_value=backends), patch('lab.semantic_topics.backends', return_value=backends), patch('lab.trace_inference.analyze', side_effect=analyze):
        video = record_dir / f'trace-{width}.mp4' if record_dir else None
        with isolated(browser, width=width, video=video) as (page, base, workspace, _):
            items = [workspace.store.create(kind='file', title=title, tags=[], pages=[(1, text)], published=day)
                     for title, text, day in zip(TITLES, TEXTS, ['2020-01-01', '2021-01-01', '2022-01-01'])]
            workspace.store.link(items[0]['id'], items[2]['id'])
            before = workspace.store.links()
            page.goto(base + '#vault', wait_until='networkidle')
            button(page, '研究脉络').click()
            expect(page.get_by_role('heading', name='研究脉络')).to_be_visible()
            button(page, '自动梳理').click()
            dialog = page.get_by_role('dialog')
            expect(dialog).to_contain_text('最多 12 篇')
            expect(dialog.locator('select')).to_have_count(1)
            dialog.locator('select').select_option(CLOUD)
            start = button(dialog, '开始梳理')
            expect(start).to_be_disabled()
            assert not calls
            cloud_check = dialog.get_by_label('我确认发送所选资料至 OpenAI')
            cloud_check.check()
            expect(start).to_be_enabled()
            dialog.locator('select').select_option(LOCAL)
            dialog.locator('select').select_option(CLOUD)
            expect(start).to_be_disabled()
            cloud_check.check()
            dialog.get_by_label('基线截止日').fill('2020-01-01')
            expect(start).to_be_disabled()
            dialog.get_by_label('基线截止日').fill('2021-01-01')
            cloud_check.check()
            with page.expect_response(lambda r: '/api/knowledge/trace' in r.url and r.request.method == 'POST') as response:
                start.click()
            assert response.value.ok, response.value.text()
            summary = page.locator('.trace-inference-overview > summary')
            expect(summary).to_contain_text('1 条建议修订')
            summary.click()
            expect(page.locator('.trace-inference-results')).to_contain_text('合成收窄判断')
            expect(page.locator('.trace-inference-results')).to_contain_text('证据不足（1，不计为变化）')
            assert len(calls) == 2 and all(x[0] for x in calls)
            assert workspace.store.links() == before
            page.locator('.trace-model-links button').first.click()
            detail = page.locator('.trace-model-detail')
            expect(detail).to_contain_text('合成材料甲 报道 → 合成材料乙')
            expect(detail).to_contain_text(TEXTS[0])
            expect(detail).to_contain_text(TEXTS[1])
            expect(page.locator('.trace-more')).to_contain_text('手动关联')
            layout(page)
            del backends[CLOUD]
            page.reload(wait_until='networkidle')
            expect(page.locator('.trace-inference-results')).to_contain_text('合成收窄判断')
            assert len(calls) == 2
            workspace.store.update(items[0]['id'], title=TITLES[0], tags=[], space='默认空间', revision=1)
            page.reload(wait_until='networkidle')
            expect(page.locator('.trace-inference-results')).to_have_count(0)
            assert workspace.store.links() == before
            layout(page)
            print(json.dumps({'viewport': [width, width * 5 // 8], 'trace': 'passed'}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-dir', type=Path, help='保存两种桌面尺寸的去重压缩 MP4')
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        try:
            for width in (1440, 1280):
                run(browser, width, args.record_dir)
        finally:
            browser.close()
