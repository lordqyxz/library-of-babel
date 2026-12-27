"""Exercise credential settings offline with fresh services and a shared in-memory store."""
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.library import Library
from tools.replay_minimal import button, isolated, layout


class MemoryStore:
    def __init__(self):
        self.entries = {}
        self.fail_write = False
        self.fail_read = False

    def read(self, provider):
        if self.fail_read and provider == "openai":
            raise OSError("unreadable")
        return self.entries.get(provider)

    def write(self, provider, model, key):
        if self.fail_write:
            raise OSError("unavailable")
        self.entries[provider] = model, key

    def delete(self, provider):
        self.entries.pop(provider, None)


@contextmanager
def settings(browser, width, store, classic=False):
    def library(client):
        return Library(client, credential_store=store)

    with patch("tools.replay_minimal.Library", library), isolated(browser, width=width) as (page, base, _, _):
        page.goto(base + ("?classic=1#models" if classic else ""), wait_until="networkidle")
        dialog = page.get_by_role("dialog")
        if not classic:
            button(page, "设置").click()
            button(dialog, "模型与检索").click()
            dialog.locator("summary").filter(has_text="配置云端 API").click()
        expect(dialog.get_by_label("生成模型")).to_contain_text("关闭")
        expect(dialog.locator('input[type="password"]')).to_have_value("")
        yield page, dialog
        assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth")
        assert "synthetic-test-only" not in page.evaluate(
            "JSON.stringify([localStorage,sessionStorage,document.body.innerHTML])"
        )
        layout(page)


def run(browser, width):
    store = MemoryStore()
    with patch("lab.model_options.HTTPSConnection") as https:
        response = https.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"data":[{"id":"gpt-4.1"},{"id":"gpt-5.1"}]}'
        with settings(browser, width, store) as (page, dialog):
            remember = dialog.get_by_role("checkbox", name="在此电脑上记住密钥")
            expect(remember).to_be_checked()
            key = dialog.get_by_label("OpenAI API 密钥")
            model = dialog.get_by_label("模型名")
            model.fill("gpt-4.1")
            store.fail_write = True
            key.fill("synthetic-test-only-one")
            button(dialog, "保存并载入").click()
            expect(dialog.get_by_role("alert")).to_contain_text("保存失败")
            expect(key).to_have_value("")
            assert not store.entries
            store.fail_write = False
            key.fill("synthetic-test-only-original")
            key.press("Enter")
            expect(dialog.get_by_text("已保存并载入 OpenAI", exact=False)).to_be_visible()
            expect(key).to_have_value("")
            https.assert_not_called()
            button(dialog, "查看可用模型").click()
            options = dialog.get_by_label("可用模型")
            options.select_option("gpt-5.1")
            expect(button(dialog, "切换模型")).to_be_enabled()
            # Replace only the key. The old list and pending choice must disappear before a new query.
            key.fill("synthetic-test-only-one")
            button(dialog, "替换已保存的密钥").click()
            expect(dialog.get_by_text("已保存并载入 OpenAI", exact=False)).to_be_visible()
            expect(model).to_have_value("gpt-4.1")
            expect(options).to_have_count(0)
            expect(button(dialog, "切换模型")).to_have_count(0)
            https.assert_called_once()
            response.read.return_value = b'{"data":[{"id":"gpt-4.1"},{"id":"gpt-6.1-terra"}]}'
            button(dialog, "查看可用模型").click()
            expect(options).to_have_value("")
            expect(options.locator('option[value="gpt-5.1"]')).to_have_count(0)
            expect(button(dialog, "切换模型")).to_be_disabled()
            options.select_option("gpt-6.1-terra")
            button(dialog, "切换模型").click()
            expect(model).to_have_value("gpt-6.1-terra")
            assert store.entries["openai"][0] == "gpt-6.1-terra"

            remember.press("Space")
            expect(remember).not_to_be_checked()
            expect(dialog.get_by_text("不会覆盖已保存的密钥。", exact=False)).to_be_visible()
            model.fill("gpt-4.1-mini")
            key.fill("synthetic-test-only-temp")
            button(dialog, "载入本次服务").click()
            expect(dialog.get_by_text("仅本次使用，已保存的配置仍保留", exact=False)).to_be_visible()
            assert store.entries["openai"] == ("gpt-6.1-terra", "synthetic-test-only-one")
            button(dialog, "清除临时密钥").click()
            expect(model).to_have_value("gpt-6.1-terra")
            expect(dialog.get_by_text("密钥已保存，重启服务后自动载入", exact=False)).to_be_visible()
            dialog.get_by_label("服务商").click()
            page.get_by_role("option", name="DeepSeek").click()
            expect(model).to_have_value("deepseek-flash")
            remember.check()
            dialog.get_by_label("DeepSeek API 密钥").fill("synthetic-test-only-other")
            button(dialog, "保存并载入").click()
            expect(dialog.get_by_text("已保存并载入 DeepSeek", exact=False)).to_be_visible()
            assert set(store.entries) == {"deepseek", "openai"}

        # A new browser context and service share only the memory store.
        with settings(browser, width, store, classic=True) as (page, dialog):
            expect(dialog.get_by_label("模型名")).to_have_value("gpt-6.1-terra")
            expect(dialog.get_by_text("OpenAI · gpt-6.1-terra · 密钥已保存", exact=False)).to_be_visible()
            page.once("dialog", lambda prompt: prompt.dismiss())
            button(dialog, "删除已保存的密钥").click()
            assert "openai" in store.entries
            page.once("dialog", lambda prompt: prompt.accept())
            button(dialog, "删除已保存的密钥").click()
            expect(dialog.get_by_text("已删除 OpenAI", exact=False)).to_be_visible()
            assert set(store.entries) == {"deepseek"}

        with settings(browser, width, store) as (page, dialog):
            expect(dialog.get_by_text("DeepSeek · deepseek-flash · 密钥已保存", exact=False)).to_be_visible()
            dialog.get_by_label("服务商").click()
            page.get_by_role("option", name="OpenAI").click()
            expect(button(dialog, "删除已保存的密钥")).to_have_count(0)

        store = MemoryStore()
        store.fail_read = True
        with settings(browser, width, store) as (_, dialog):
            expect(dialog.get_by_role("alert")).to_contain_text("无法读取已保存的 OpenAI 密钥")
            dialog.get_by_label("模型名").fill("gpt-6.1-terra")
            dialog.get_by_label("OpenAI API 密钥").fill("synthetic-test-only-new")
            button(dialog, "替换已保存的密钥").click()
            expect(dialog.get_by_text("已保存并载入 OpenAI", exact=False)).to_be_visible()
            expect(dialog.get_by_role("alert")).to_have_count(0)

        with settings(browser, width, None) as (_, dialog):
            expect(dialog.get_by_text("此处无法使用 Windows 凭据管理器。", exact=False)).to_be_visible()
            expect(dialog.get_by_role("checkbox", name="在此电脑上记住密钥")).to_have_count(0)
            expect(button(dialog, "载入本次服务")).to_be_visible()
        assert https.call_count == 2
        print(f"Saved settings passed at {width} x {width * 5 // 8}.")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            for width in (1440, 1280):
                run(browser, width)
        finally:
            browser.close()
