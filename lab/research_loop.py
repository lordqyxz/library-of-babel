"""Two-turn active research. The caller owns permission checks and the final transaction."""

import json

from . import agent_loop, kernel, research_reasoning, research_search, research_sources


def _search(queries, originals, studies, limited, thread):
    # Keep source validation shared with ActiveResearch, which calls investigate().
    from .active_research import _prepare_candidates

    found, warnings = research_search.discover(queries)
    if not found:
        raise ValueError('公开文献检索未取得可用的摘要，请稍后重试。原回答未改变。')
    known = {s['url'].casefold() for study in studies for s in study['sources'] if s['url']}
    candidates = [r for r in _prepare_candidates(found) if r['url'].casefold() not in known]
    old, candidates, notices = research_sources.prepare(originals, candidates)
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
    return old, new, warnings


def _pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def investigate(backend, question, baseline, old, studies, limited, thread):
    """Plan one search, then evaluate its evidence. Only public candidates enter the tool result."""
    engine = kernel.current_kernel()
    originals, warnings = old, []

    def decide(history):
        if not history:
            queries = research_reasoning.plan(backend, question, baseline, old)
            return {'action': 'search', 'argument': _pack(queries)}
        discovered = json.loads(history[0]['observation'])
        result = research_reasoning.synthesize(backend, question, baseline, originals, discovered)
        return {'action': 'finish', 'argument': _pack(result)}

    def execute(action, argument):
        nonlocal originals, warnings
        if action != 'search':
            raise ValueError('研究操作未获授权。')
        originals, new, warnings = _search(json.loads(argument), old, studies, limited, thread)
        return _pack(new)

    with kernel.direct_model_calls():
        run = agent_loop.run(engine, question, ['search'], decide, execute, max_turns=2)
    (step,) = run['history']
    return (
        json.loads(run['text']),
        originals,
        json.loads(step['observation']),
        json.loads(step['argument']),
        warnings,
    )
