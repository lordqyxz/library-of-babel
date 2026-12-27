"""Read-only browser helpers for comparing an existing conversation and its sources."""

from urllib.parse import quote, urlsplit


def _guard(page, base):
    parsed = urlsplit(base)
    if (
        parsed.scheme != 'http'
        or parsed.hostname != '127.0.0.1'
        or parsed.path not in ('', '/')
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError('Expected a local HTTP base')
    origin = base.rstrip('/')
    return origin


def _open(page, base, thread_id):
    origin = _guard(page, base)
    page.goto(origin + '/#answer//' + quote(thread_id, safe=''), wait_until='networkidle')
    page.locator('article').first.wait_for()
    response = page.evaluate(
        """async id => {
      const response = await fetch('/api/knowledge/qa?id=' + encodeURIComponent(id), {headers:{'X-Lab':'1'}});
      if (!response.ok) throw Error('Conversation unavailable');
      return response.json();
    }""",
        thread_id,
    )
    return response.get('thread', response)


def _original(article):
    details = article.locator('details:has(> summary:text-is("查看原回答"))').first
    if not details.count():
        raise RuntimeError('Original answer not found')
    if details.get_attribute('open') is None:
        details.locator('summary').first.click()
    return details


def _audit(page, base, thread_id):
    thread = _open(page, base, thread_id)
    turns = thread['turns']
    articles = page.locator('article')
    if articles.count() != len(turns):
        raise RuntimeError('Conversation does not match displayed turns')
    rows = []
    for number, turn in enumerate(turns, 1):
        original = _original(articles.nth(number - 1))
        summaries = original.locator('summary').filter(has_text='查看引用片段')
        references = [(claim['text'], evidence) for claim in turn['claims'] for evidence in claim['evidence']]
        if summaries.count() != len(references):
            raise RuntimeError('Displayed references do not match original answer')
        for index, (claim, evidence) in enumerate(references, 1):
            summary = summaries.nth(index - 1)
            details = summary.locator('..')
            if details.get_attribute('open') is None:
                summary.click()
            block = details.locator('blockquote')
            displayed = block.locator('p').inner_text().strip().removeprefix('“').removesuffix('”')
            button = block.get_by_role('button')
            label = button.inner_text()
            # Keyboard activation also works when expanding the citation shifts the layout.
            button.press('Enter')
            dialog = page.get_by_role('dialog')
            dialog.wait_for(state='visible')
            dialog.locator('mark').first.wait_for(state='visible')
            text = dialog.inner_text()
            page_number = evidence.get('page')
            ok = (
                displayed == evidence['excerpt']
                and dialog.locator('mark').first.inner_text() == evidence['excerpt']
                and evidence['title'] in label
                and evidence['title'] in text
                and f"v{evidence['revision']}" in label
                and f"第 {evidence['revision']} 版" in text
                and (not page_number or (f'第 {page_number} 页' in label and f'第 {page_number} 页' in text))
            )
            rows.append(
                {
                    'turn': number,
                    'index': index,
                    'title': evidence['title'],
                    'revision': evidence['revision'],
                    'page': page_number,
                    'ok': ok,
                    'excerpt': evidence['excerpt'],
                    'claim': claim,
                }
            )
            dialog.get_by_role('button', name='Close').click()
            dialog.wait_for(state='detached')
            summary.press('Enter')
    return rows


def _catalog(page, base, thread_id):
    thread = _open(page, base, thread_id)
    turns = thread['turns']
    if len(turns) < 2:
        raise RuntimeError('Conversation has fewer than two turns')
    original = _original(page.locator('article').nth(1))
    second_answer = original.inner_text()
    origin = base.rstrip('/')
    page.goto(origin + '/#vault', wait_until='networkidle')
    result = {}
    for topic in ('物理 AI', '具身智能'):
        page.get_by_role('button', name=topic, exact=True).click()
        page.wait_for_timeout(400)
        # Checkboxes are the visible knowledge items in the current topic filter.
        result[topic] = page.locator('button[role="checkbox"][aria-label^="选择 "]').evaluate_all(
            "els => els.map(e => e.getAttribute('aria-label').slice(3))"
        )
    titles = {
        e['title']
        for turn in turns
        for claim in turn['claims']
        for e in claim['evidence']
        if e['id'] in thread.get('keys', [])
    }
    return {
        'secondAnswer': second_answer,
        'topics': {name: [title for title in visible if title in titles] for name, visible in result.items()},
        'sourceTitles': sorted(titles),
        'sourceIds': thread.get('keys', []),
    }


def _read_only(page, base, thread_id, action):
    origin = _guard(page, base)

    def route_request(route):
        request = route.request
        if request.method == 'GET' and (request.url == origin or request.url.startswith(origin + '/')):
            route.continue_()
        else:
            route.abort()

    page.route('**/*', route_request)
    try:
        return action(page, origin, thread_id)
    finally:
        page.unroute('**/*', route_request)


def audit(page, base, thread_id):
    return _read_only(page, base, thread_id, _audit)


def catalog(page, base, thread_id):
    return _read_only(page, base, thread_id, _catalog)
