"""Select bounded, exact original passages from every page of a document."""
import math
import re
from collections import Counter

from .ranking import _terms

MAX_TOTAL = 12000
MAX_PASSAGE = 800
_REFERENCES = re.compile(r'(?im)^\s*(?:references|bibliography|参考文献|引用文献)\s*$')
_APPENDIX = re.compile(r'(?im)^\s*(?:appendix(?:\s+[a-z0-9]+)?|附录(?:\s*[a-z0-9一二三四五六七八九]+)?)\s*$')
_RESULT = re.compile(r'\b(?:results?|observed|measured|evaluat\w*|experiments?|findings?|achiev\w*|performance)\b|结果|实验|测量|观察|评估|表现', re.I)
_COMPARE = re.compile(r'\b(?:compar\w*|baseline\w*|versus|outperform\w*|improv\w*|increase\w*|decrease\w*)\b|对比|比较|基线|相比|提升|下降', re.I)
_LIMIT = re.compile(r'\b(?:limitations?|caveats?|fail\w*|uncertaint\w*|error\w*|risk\w*|however|restrict\w*)\b|限制|局限|不足|误差|失败|然而|风险', re.I)
_NUMBER = re.compile(r'\d+(?:\.\d+)?\s*(?:%|±|[a-zA-Z]+|[\u3400-\u9fff]+)?')


def _normalized(text):
    # Only scoring is normalized: all returned text stays an exact page substring.
    return re.sub(r'\s+', ' ', re.sub(r'(?<=\w)-\s*\n\s*(?=\w)', '', text)).casefold()


def select(item, query=''):
    """Return diverse excerpts in source order; no generated or normalized quotations."""
    if not isinstance(item, dict) or not isinstance(item.get('pages'), list):
        raise ValueError('资料页格式无效。')
    if not isinstance(query, str) or len(query) > 4000:
        raise ValueError('选段查询格式无效。')
    pages = item['pages']
    if any(not isinstance(p, dict) or type(p.get('page')) is not int or p['page'] < 1
           or not isinstance(p.get('text'), str) for p in pages):
        raise ValueError('资料页格式无效。')
    if len({p['page'] for p in pages}) != len(pages):
        raise ValueError('资料页码重复。')
    terms = set(_terms(_normalized(query)))
    chunks = []
    in_references = False
    for page_index, page in enumerate(pages):
        text = page['text']
        if in_references:
            appendix = _APPENDIX.search(text)
            if not appendix:
                continue
            text = text[appendix.start():]
            in_references = False
        # A standalone bibliography heading ends this page's substantive body.
        match = _REFERENCES.search(text)
        body = text[:match.start()] if match else text
        if match:
            in_references = True
        for start in range(0, len(body), MAX_PASSAGE):
            excerpt = body[start:start + MAX_PASSAGE]
            if not excerpt.strip():
                continue
            normalized = _normalized(excerpt)
            score = (3 * bool(_RESULT.search(normalized)) + 3 * bool(_COMPARE.search(normalized))
                     + 3 * bool(_LIMIT.search(normalized)) + min(2, len(_NUMBER.findall(normalized)) * .3))
            if terms:
                counts = Counter(_terms(normalized))
                score += 5 * sum(math.log1p(counts[t]) for t in terms if t in counts) / math.sqrt(len(terms))
            if page_index == 0 and len(pages) > 1:
                score -= 2
            chunks.append({'page': page['page'], 'excerpt': excerpt, 'score': score,
                           'position': len(chunks), 'page_index': page_index})
    if not chunks:
        return []
    # Seed evenly spaced regions, so long introductions cannot displace later pages.
    chosen = set()
    bins = min(4, len(chunks))
    for n in range(bins):
        start, end = len(chunks) * n // bins, len(chunks) * (n + 1) // bins
        chosen.add(max(range(start, end), key=lambda i: (chunks[i]['score'], -i)))
    last_page = chunks[-1]['page_index']
    chosen.add(max((i for i, chunk in enumerate(chunks) if chunk['page_index'] == last_page),
                   key=lambda i: (chunks[i]['score'], -i)))
    remaining = sorted(range(len(chunks)), key=lambda i: (-chunks[i]['score'], i))
    length = sum(len(chunks[i]['excerpt']) for i in chosen)
    for index in remaining:
        if index not in chosen and length + len(chunks[index]['excerpt']) <= MAX_TOTAL:
            chosen.add(index)
            length += len(chunks[index]['excerpt'])
    return [{'page': chunks[i]['page'], 'excerpt': chunks[i]['excerpt']} for i in sorted(chosen)]
