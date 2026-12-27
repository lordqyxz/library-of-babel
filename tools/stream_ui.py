"""Shared offline navigation helpers for the two-page desktop interface."""
from playwright.sync_api import expect


def open_research(page, base, name="具身智能"):
    page.goto(base + "#inbox", wait_until="networkidle")
    page.get_by_role("navigation").get_by_role("button", name=name, exact=True).click()
    page.get_by_role("main").get_by_role("button", name="研究判断", exact=True).click()
    expect(page.get_by_role("heading", name="主动复核", exact=True)).to_be_visible()
