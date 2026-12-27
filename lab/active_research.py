"""The optional researcher proposes an assessment. Only the knowledge store commits it."""
from threading import Lock
from urllib.parse import urlsplit

from . import research_reasoning, research_search, research_sources
from .knowledge import _url


def _excerpt(item, quote=None):
    page = item['pages'][0]
    if quote:
        page = next(p for p in item['pages'] if p['page'] == quote['page'])
    start = max(0, page['text'].find(quote['excerpt']) - 1400) if quote else 0
    start = min(start, max(0, len(page['text']) - 4000))
    text = page['text'][start:start + 4000]
    url = item['url']
    if not url:
        # A public, stand-alone bibliographic link may identify an imported file.
        for line in page['text'].splitlines()[:8]:
            if line.strip().startswith('https://'):
                try:
                    uri = urlsplit(_url(line.strip()))
                    if uri.hostname and '.' in uri.hostname and not uri.query:
                        url = uri.geturl()
                        break
                except ValueError:
                    continue
    return dict(id=item['id'], revision=item['revision'], title=item['title'], published=item['published'],
                text=text, url=url, page=page['page'])


def _originals(store, thread, turn, previous):
    docs = {}
    selected = {item['id']: item for item in store.get_many(thread['keys'])}
    evidence = [e for c in turn['claims'] for e in c['evidence']]
    for ev in evidence:
        if ev['id'] not in docs:
            docs[ev['id']] = _excerpt(selected[ev['id']], ev)
    for item in selected.values():
        if len(docs) >= 5:
            break
        if item['id'] not in docs:
            docs[item['id']] = _excerpt(item)
    limited = len(docs) > 5 or len(selected) > 5
    docs = dict(list(docs.items())[:5])
    if previous:
        # Reconsider the source material even when the previous overall verdict
        # was uncertain. Never use that uncertain verdict as the next baseline.
        for source in previous['sources']:
            if source['id'] in docs:
                continue
            doc = store.get(source['id'])
            if doc['archived'] or doc['revision'] != source['revision']:
                raise ValueError('前次研究引用已变化，请用现行资料重新提问。')
            refs = previous['evidence'] + [r for c in previous['changes'] for r in c['evidence']]
            quote = next(r['quote'] for r in refs if r['key'] == source['key'])
            docs[doc['id']] = dict(_excerpt(doc, dict(page=source['page'], excerpt=quote)),
                                   authors=source['authors'], institutions=source['institutions'])
    return [dict(d, key=f'O{i}') for i, d in enumerate(list(docs.values())[:10], 1)], limited or len(docs) > 10


def _prepare_candidates(found):
    results = []
    for row in found[:16]:
        try:
            url = _url(row['url'])
            uri = urlsplit(url)
            if (uri.scheme != 'https' or uri.hostname not in {'doi.org', 'openalex.org', 'europepmc.org'}
                    or len(url) > 2000):
                continue
            title = ' '.join(row['title'].split())[:400]
            if not title or not isinstance(row['text'], str) or not 80 <= len(row['text']) <= 50000:
                continue
            # A provider may supply text, never a database ID or a retrieval target.
            doc = {k: row[k] for k in ('text', 'published', 'authors', 'institutions', 'provider')}
            results.append(dict(doc, title=title, url=url))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return results


class ActiveResearch:
    def __init__(self, workspace):
        self.ws = workspace
        self._busy = Lock()

    def run(self, data):
        if data.get('cloudConfirmed') is not True:
            raise ValueError('主动研究需要授权发送检索词、公开论文编号和本轮研究所需资料。')
        if not self._busy.acquire(blocking=False):
            raise ValueError('上一项主动研究仍在进行，请稍后再试。')
        try:
            return self._run(data)
        finally:
            self._busy.release()

    def _run(self, data):
        ws = self.ws
        thread_id, turn_id, version = data.get('threadId'), data.get('turnId'), data.get('expectedVersion')
        if not isinstance(thread_id, str) or not isinstance(turn_id, str) or type(version) is not int:
            raise ValueError('请从现有问题开始研究。')
        thread = ws.qa.get({'id': [thread_id]})['thread']
        turn = next((t for t in thread['turns'] if t['id'] == turn_id), None)
        if not turn:
            raise ValueError('找不到指定问题。')
        if thread['stale']:
            raise ValueError('原问题所选资料已变更，请先用现行版本复核。')
        studies = ws.research_memory.history(thread_id, turn_id)
        if len(studies) != version:
            raise ValueError('研究版本已变化，请刷新对话。')
        model, backend = ws.semantic_topics._backend(data)
        previous = next((s for s in reversed(studies) if s['status'] != 'uncertain'), None)
        if previous and previous['stale']:
            raise ValueError('上次研究的资料已变更，请根据当前版本重新提问。')
        baseline = ([previous['summary']] + [c['text'] for c in previous['changes']] if previous
                    else [c['text'] for c in turn['claims']])
        old, limited = _originals(ws.store, thread, turn, studies[-1] if studies else None)
        question = turn['query']
        queries = research_reasoning.plan(backend, question, baseline, old)
        found, warnings = research_search.discover(queries)
        if not found:
            raise ValueError('公开文献检索未取得可用的摘要，请稍后重试。原回答未改变。')
        known = {s['url'].casefold() for study in studies for s in study['sources'] if s['url']}
        candidates = [r for r in _prepare_candidates(found) if r['url'].casefold() not in known]
        old, candidates, notices = research_sources.prepare(old, candidates)
        warnings.extend(notices)
        if limited:
            warnings.append('比较使用最多五份原始材料和前次研究引文的相关片段，合计不超过十份。')
        if studies:
            original_groups = {d['group'] for d in old if d['id'] in thread['versions']}
            for d in old:
                if d['id'] not in thread['versions'] and d['group'] in original_groups:
                    warnings.append('复查署名时发现来源重叠，不作为独立验证：' + d['title'])
        if not candidates:
            raise ValueError('去重后没有可用的新资料，保留上次结果。')
        new = [dict(row, key=f'N{i}') for i, row in enumerate(candidates, 1)]
        result = research_reasoning.synthesize(backend, question, baseline, old, new)
        added = ws.research_memory.save(thread, turn, version, result, old, new, queries=queries,
                                        searched=len(candidates), warnings=warnings, model=model)
        response = ws.research_memory.attach(ws.qa.get({'id': [thread_id]}))
        return dict(response, _summary=f'查阅 {len(candidates)} 份摘要，新增 {added} 份引用资料')
