"""Extract one evidence-backed prior claim for a new research comparison."""

import re

from . import paper_integrity

COMPOSE = """previousAnswer 是上版回答，可能与用户在 question 里的猜想相反。只选上版回答里一个能由本轮原文检验的判断，用一条 section="change" 明确写出要保留、收窄或修订的具体说法和理由。直接点明主张，避免只说“旧判断应保留”。优先指出本轮哪个实验条件或反例影响了判断。只引用 1 至 4 条本轮实际读到的原文。若测量口径不同，说明为何不能直接比较。没有相关依据就留空，不能把旧答或提问作为证据。"""

REVIEW = """仅对 change 候选使用 previousAnswer 对照旧答含义。该行须明确说出被保留或修正的具体判断，理由须有本轮引文支持。拒绝指代不明、凭措辞变化、旧主张或同源材料推断新趋势。新材料没有提及、只查到摘要、本次检索未命中，均不能单独推翻先前证据。无充分依据不通过。"""

_FLAGGED = {"retracted", "notice", "mismatch"}
_PRIVATE = re.compile(r"(?i)https?://\S+|[\w.+-]+@[\w.-]+|\bsk-[\w-]+|(?<!\d)\d{8,}(?!\d)")
# A source ID belongs to one version. Chinese prose often has no whitespace
# around it, while identifiers inside e.g. "ROS2" are not citation markers.
SOURCE_ID = re.compile(r"(?<![A-Za-z0-9_])[SK][0-9]+(?![A-Za-z0-9_])")


def work_key(url):
    """Compare publications, but keep each version and its quotations intact."""
    kind, value = paper_integrity._identifier(url)
    if kind == "arxiv":
        value = re.sub(r"v[0-9]+$", "", value)
    return (kind, value) if kind else None


def comparison_overlap(previous, current):
    """Only the citations of the change claim count, not other newly opened papers."""

    def sources_by_id(version):
        if not isinstance(version, dict) or not isinstance(version.get("sources"), list):
            return None
        result = {}
        for source in version["sources"]:
            key = source.get("id") if isinstance(source, dict) else None
            if not isinstance(key, str) or not key or key in result:
                return None
            # A flagged record may be shown in the paper warnings without being cited.
            if not source.get("quotes"):
                result[key] = None
            else:
                result[key] = work_key(source.get("url"))
        return result

    sections = current.get("sections") if isinstance(current, dict) else None
    changes = sections.get("change") if isinstance(sections, dict) else None
    if not isinstance(changes, list) or not changes:
        return None
    before, now = sources_by_id(previous), sources_by_id(current)
    if not before or not now:
        return None
    refs = set()
    for row in changes:
        ids = row.get("refs") if isinstance(row, dict) else None
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in now for i in ids):
            return None
        refs.update(ids)
    known = set(before.values()) - {None}
    matches = sum(now[ref] in known for ref in refs)
    if matches:
        return "all" if matches == len(refs) else "some"
    return None


def present(current, previous):
    """Derive the display hint for legacy and new results without rewriting either record."""
    overlap = comparison_overlap(previous, current)
    if overlap:
        return {**current, "comparisonOverlap": overlap}
    # An inconclusive pass must not silently replace the last defensible
    # answer. A checked change, on the other hand, may supersede it.
    sections = current.get("sections", {})
    if previous and sections.get("answer") == [] and not sections.get("change"):
        prior = baseline(previous)
        version = prior["version"] if prior else previous.get("availableBaseline")
        if version:
            return {**current, "availableBaseline": version}
    return current


def requested_previous(history, data):
    """Sending an older answer requires explicit confirmation of that exact version."""
    if "compareVersion" not in data:
        return history[-1] if history else None
    version = data["compareVersion"]
    if (
        type(version) is int
        and 1 <= version < len(history)
        and history[-1].get("availableBaseline") == version
    ):
        previous = history[version - 1]
        if previous.get("version") == version and baseline(previous):
            return previous
    raise ValueError("对照版本已变化，请重新查看研究记录。")


def present_history(items):
    result = []
    for index, item in enumerate(items):
        version = item.get("comparedVersion", index)
        previous = result[version - 1] if type(version) is int and 0 < version <= index else None
        result.append(present(item, previous))
    return result


def baseline(previous):
    """Return only the prior version and claim, or None when its provenance is uncertain."""
    if (
        not isinstance(previous, dict)
        or type(previous.get("version")) is not int
        or previous["version"] < 1
    ):
        return None
    sections, sources = previous.get("sections"), previous.get("sources")
    if not isinstance(sections, dict) or not isinstance(sources, list):
        return None
    # Older versions didn't label a direct answer. A definition or a detail
    # from the results section is not necessarily an answer to the question.
    rows = sections.get("answer")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    text, refs, citations = row.get("text"), row.get("refs"), row.get("citations")
    if (
        not isinstance(text, str)
        or not 1 <= len(text.strip()) <= 180
        or _PRIVATE.search(text)
        or SOURCE_ID.search(text)
        or not isinstance(refs, list)
        or not 1 <= len(refs) <= 4
        or any(not isinstance(ref, str) or not ref for ref in refs)
        or len(set(refs)) != len(refs)
        or not isinstance(citations, list)
        or not 1 <= len(citations) <= 4
    ):
        return None
    indexed = {}
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str) or source["id"] in indexed:
            return None
        indexed[source["id"]] = source
        title = source.get("title")
        if isinstance(title, str) and title.strip() and title.casefold() in text.casefold():
            return None
    cited = set()
    for citation in citations:
        if not isinstance(citation, dict):
            return None
        key, excerpt, page = citation.get("id"), citation.get("excerpt"), citation.get("page")
        if (
            not isinstance(key, str)
            or key not in refs
            or not isinstance(excerpt, str)
            or not excerpt.strip()
        ):
            return None
        if page is not None and (type(page) is not int or page < 1):
            return None
        source = indexed.get(key)
        if not source or not isinstance(source.get("integrity"), dict):
            return None
        status = source["integrity"].get("status")
        if not isinstance(status, str) or not status or status in _FLAGGED:
            return None
        quotes = source.get("quotes")
        if not isinstance(quotes, list) or not any(
            isinstance(q, dict)
            and q.get("page") == page
            and q.get("excerpt") == excerpt
            and q.get("anchor") == citation.get("anchor")
            for q in quotes
        ):
            return None
        if excerpt in text:
            return None
        cited.add(key)
    if cited != set(refs):
        return None
    return {"version": previous["version"], "text": text.strip()}
