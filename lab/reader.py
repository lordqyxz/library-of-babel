"""只读订阅库中的公开原文。调用方须先用记录 ID 从本机账本取出 article。"""

import re
from urllib.parse import urlsplit

_SITES = {
    "ieee_robotics": ("spectrum.ieee.org", r"/[a-z0-9]+(?:-[a-z0-9]+)+/?"),
    "robotics_news": ("roboticsandautomationnews.com", r"/\d{4}/\d{2}/\d{2}/[\w-]+/\d+/?"),
    "arxiv_ro": ("arxiv.org", r"/abs/\d{4}\.\d{4,5}(?:v\d+)?"),
    "deepmind": ("deepmind.google", r"/blog/[\w-]+/?"),
    "mit_ai": ("news.mit.edu", r"/(?:\d{4}/)?[\w-]+-\d{4}/?"),
    "openai": ("openai.com", r"/(?:index|business/customer-stories)/[\w-]+/?"),
    "nvidia_cn": ("blogs.nvidia.cn", r"/blog/[\w-]+/?"),
    "nvidia": ("blogs.nvidia.com", r"/blog/[\w-]+/?"),
    "qbitai": ("www.qbitai.com", r"/\d{4}/\d{2}/\d+\.html"),
    "ithome": ("www.ithome.com", r"/\d+/\d+/\d+\.htm"),
    "techcrunch": ("techcrunch.com", r"/\d{4}/\d{2}/\d{2}/[\w-]+/?"),
    "chinanews": ("www.chinanews.com.cn", r"/[a-z]+/\d{4}/\d{2}-\d{2}/\d+\.shtml"),
    "bbc": ("www.bbc.co.uk", r"/news/articles/[a-z0-9]+/?"),
}
_CAP = 12_000
_TIMEOUT = 12_000
_WALL = re.compile(
    r"verify (?:that )?you(?:'re| are) (?:a )?human|checking your browser|"
    r"(?:subscribe|sign in|log in) to (?:continue|keep reading|read (?:the|this))|"
    r"请完成.{0,8}验证|登录后(?:继续|阅读|查看)|付费阅读|订阅后(?:阅读|查看)|"
    r"^just a moment\b|^access denied\b",
    re.I,
)


def allowed(article: dict) -> bool:
    """只匹配订阅源对应的 HTTPS 报道路径，拒绝手工输入和其他域名。"""
    if not isinstance(article, dict) or not isinstance(article.get("feed"), str):
        return False
    site = _SITES.get(article["feed"])
    raw = article.get("url")
    if not site or not isinstance(raw, str) or len(raw) > 2048 or re.search(r"[^!-~]|\\", raw):
        return False
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    host, path = site
    return (
        parsed.scheme == "https" and parsed.netloc.lower() in {host, host + ":443"}
        and bool(re.fullmatch(path, parsed.path, re.ASCII)) and not parsed.fragment
        and (not parsed.query or (
            article["feed"] == "bbc"
            and all(re.fullmatch(r"at_(medium|campaign)=[a-zA-Z0-9_-]+", pair)
                    for pair in parsed.query.split("&"))
        ))
    )


def _clean(parts: list[str]) -> str:
    paragraphs = []
    for raw in parts:
        text = " ".join(raw.split())
        if _WALL.search(text):
            raise ValueError("页面需要登录、订阅或验证，已停止阅读。")
        if text and (not paragraphs or paragraphs[-1] != text):
            paragraphs.append(text)
    result = re.sub(r"^Abstract\s*:\s*", "", "\n\n".join(paragraphs), flags=re.I)
    if len(result) < 80:
        raise ValueError("未找到足够的公开正文，请直接查看原文。")
    return result[:_CAP].rstrip()


# 网页自带脚本禁用。此固定表达式不执行页面提供的代码，只读取可见正文。
_EXTRACT = r"""
() => {
  const shown = el => el.getClientRects().length && !el.closest(
    'nav,aside,footer,header,form,figure,[hidden],[aria-hidden="true"],[role=navigation],'
    + '.related,.share,.comments,.ad,.advertisement,.visually-hidden,.sr-only'
  ) && getComputedStyle(el).visibility === 'visible' && getComputedStyle(el).opacity !== '0'
  const selectors = ['blockquote.abstract', '[itemprop=articleBody]', '.field--name-field-article-body',
    '.entry-content','.article-content','.article-body','.post-content','#paragraph','#paragraph-inner',
    '#content_area','.post_text','.article','article','main','[role=main]']
  const lead = [document.title, document.body.innerText.slice(0, 1500)].join('\n')
  for (const selector of selectors) {
    for (const root of document.querySelectorAll(selector)) {
      if (!shown(root)) continue
      const nodes = root.matches('blockquote.abstract') ? [root] :
        Array.from(root.querySelectorAll('p,h2,h3,li:not(:has(p))')).filter(shown)
      const lines = []
      let size = 0
      for (const node of nodes) {
        const text = node.innerText.trim()
        if (text) lines.push(text.slice(0, 12000))
        size += text.length
        if (size >= 12000) break
      }
      if (size >= 80) return { lead, lines }
    }
  }
  return { lead, lines: [] }
}
"""


def _render(context, article: dict) -> str:
    # 只请求一次官方 HTTPS 原文，不跟随跳转。渲染时拦截包括弹窗在内的全部网络。
    feed = article["feed"]
    url = "https://" + _SITES[feed][0] + urlsplit(article["url"]).path
    if not allowed({"feed": feed, "url": url}):
        raise ValueError("来源链接不在允许的范围内。")
    response = context.request.get(url, timeout=_TIMEOUT, max_redirects=0)
    try:
        if response.status != 200:
            raise ValueError(f"原文返回 HTTP {response.status}，未继续访问。")
        mime = response.headers.get("content-type", "")
        if mime.split(";")[0].strip().lower() != "text/html" or "attachment" in (
            response.headers.get("content-disposition", "").lower()
        ):
            raise ValueError("仅可阅读公开 HTML 页面。")
        html = response.body()
        if len(html) > 6 * 1024 * 1024:
            raise ValueError("原文页面过大，已停止阅读。")
    finally:
        response.dispose()

    page = context.new_page()
    page.set_default_timeout(_TIMEOUT)
    context.on("page", lambda popup: popup.close())
    page.on("download", lambda download: download.cancel())
    served = False

    def intercept(route):
        nonlocal served
        req = route.request
        if (not served and req.method == "GET" and req.resource_type == "document"
                and req.is_navigation_request() and req.url == url
                and allowed({"feed": feed, "url": req.url}) and req.frame == page.main_frame):
            served = True
            route.fulfill(status=200, body=html, content_type=mime, headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                           "base-uri 'none'; form-action 'none'; frame-src 'none'",
            })
        else:
            route.abort("blockedbyclient")

    context.route("**/*", intercept)
    page.goto(url, wait_until="domcontentloaded")
    if not served or page.url != url:
        raise ValueError("原文发生了跳转，已停止阅读。")
    data = page.evaluate(_EXTRACT)
    if _WALL.search(data["lead"]):
        raise ValueError("页面需要登录、订阅或验证，已停止阅读。")
    return _clean(data["lines"])


def read_article(article: dict) -> dict:
    """在临时无头浏览器中提取最多 12000 字正文，失败时只显示简明原因。"""
    if not allowed(article):
        raise ValueError("仅支持订阅库中官方站点的公开原文。")
    try:
        from playwright.sync_api import Error, TimeoutError as PlaywrightTimeout, sync_playwright
    except ImportError:
        raise ValueError("请先安装 Playwright 以使用原文阅读功能。") from None
    try:
        with sync_playwright() as engine:
            for channel in ("msedge", None):
                try:
                    browser = engine.chromium.launch(
                        channel=channel, headless=True, timeout=_TIMEOUT, chromium_sandbox=True,
                        args=["--disable-background-networking", "--disable-sync"],
                    )
                    break
                except Error:
                    if channel is None:
                        raise ValueError("无法启动无头浏览器，请检查 Edge 或 Chromium。") from None
            try:
                context = browser.new_context(
                    java_script_enabled=False, accept_downloads=False, service_workers="block",
                )
                try:
                    text = _render(context, article)
                finally:
                    context.close()
            finally:
                browser.close()
    except PlaywrightTimeout:
        raise ValueError("读取原文超时，请稍后重试。") from None
    except (Error, OSError):
        raise ValueError("未能打开原文，请检查网络或直接查看来源。") from None
    return {"title": article.get("title") or "", "url": article["url"], "text": text,
            "method": "Playwright", "chars": len(text)}
