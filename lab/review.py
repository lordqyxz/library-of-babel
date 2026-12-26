"""Conservative, offline clues for reviewing a prior observation against new text.

These functions only return quotations that occur verbatim in a supplied page.
They do not decide whether an observation is true or whether studies are comparable.
"""

import re
from difflib import SequenceMatcher


_SENTENCE_END = re.compile(r"[。！？!?\n]|\.(?=\s|$)")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|etc|vs|fig|dr|mr|mrs|prof|al)\.$", re.I)
_NUMBER = re.compile(r"(?<![^\W\u3400-\u9fff])(?<!\.)\d+(?:\.\d+)?\s*(?:%|％|[a-zA-Z°]+|[\u3400-\u9fff]{1,3})?", re.I)
_MEASUREMENT = re.compile(r"(?<![^\W\u3400-\u9fff])(?<!\.)\d+(?:\.\d+)?\s*(?:%|％|℃|°\s*[cf]|mm\b|cm\b|km\b|kg\b|hz\b|ms\b|"
                          r"毫米|厘米|米|千克|公斤|克|摄氏度|次|人|台|件|份|小时|分钟|秒)", re.I)
_RESULT = re.compile(r"结果|发现|显示|表明|观察到|测得|达到|成功率|准确率|误差|下降|增加|减少|增长|高于|低于|"
                     r"\b(?:finds?|found|observ(?:e|es|ed)|show(?:ed|s)?|results?|measur(?:e|es|ed)|accuracy|error|rate|"
                     r"increas(?:e|es|ed)|decreas(?:e|es|ed)|reduc(?:e|es|ed)|improv(?:e|es|ed)|outperform(?:s|ed)?|"
                     r"achiev(?:e|es|ed)|reveal(?:s|ed)?|suggest(?:s|ed)?|exhibit(?:s|ed)?|retain(?:s|ed)?|"
                     r"remain(?:s|ed)?|exceed(?:s|ed)?|surpass(?:es|ed)?|demonstrat(?:e|es|ed)|"
                     r"compar(?:e|es|ed)|fail(?:s|ed)?|robust|effective|less|more|higher|lower|was|were)\b", re.I)
_FINDING = re.compile(r"结果|发现|显示|表明|观察到|测得|达到|下降|增加|减少|增长|高于|低于|"
                      r"\b(?:finds?|found|observ(?:e|es|ed)|show(?:ed|s)?|measur(?:e|es|ed)|increas(?:e|es|ed)|"
                      r"decreas(?:e|es|ed)|reduc(?:e|es|ed)|improv(?:e|es|ed)|outperform(?:s|ed)?|"
                      r"achiev(?:e|es|ed)|reveal(?:s|ed)?|suggest(?:s|ed)?|exhibit(?:s|ed)?|retain(?:s|ed)?|"
                      r"remain(?:s|ed)?|exceed(?:s|ed)?|surpass(?:es|ed)?|demonstrat(?:e|es|ed)|fail(?:s|ed)?|"
                      r"generat(?:e|es|ed)|produc(?:e|es|ed)|predict(?:s|ed)?|gain(?:s|ed)?|los(?:e|es|t)|"
                      r"boost(?:s|ed|ing)?|declin(?:e|es|ed)|collaps(?:e|es|ed)|regression(?:s)?|improvement(?:s)?|negative|positive|"
                      r"support(?:s|ed)?|offer(?:s|ed)?|provid(?:e|es|ed)|includ(?:e|es|ed)|implement(?:s|ed)?|"
                      r"defin(?:e|es|ed)|obtain(?:s|ed)?|extend(?:s|ed)?|combin(?:e|es|ed)|integrat(?:e|es|ed)|"
                      r"enabl(?:e|es|ed)|greater|higher|lower|less|more|effective|robust)\b", re.I)
_BACKGROUND = re.compile(r"\b(?:we (?:introduce|present|propose|describe)|this (?:paper|study) (?:introduces|presents|proposes)|"
                         r"future work|in recent years|has attracted|is an important|aims to|we aim to|"
                         r"our goal|overview|demonstration video|prior work|a recent|(?:is|was) designed to|"
                         r"remains? (?:unclear|costly|challenging)|has been challenging|widespread adoption)\b|研究背景|未来工作|本文提出|我们提出", re.I)
_OBSERVED = re.compile(r"\b(?:experiments?|evaluations?|empirical|observ(?:e|es|ed|ations?)|findings?|found|"
                       r"results?|demonstrat(?:e|es|ed|ing)|measure(?:d|ments?)|compared)\b|实测|实验|观察|结果", re.I)
_OUTCOME = re.compile(r"\b(?:observ(?:e|es|ed)|finds?|found|show(?:s|ed)?|reveal(?:s|ed)?|"
                      r"outperform(?:s|ed|ing)?|demonstrat(?:e|es|ed|ing)|improv(?:e|es|ed)|"
                      r"reduc(?:e|es|ed)|fail(?:s|ed)?|collaps(?:e|es|ed))\b|发现|表明|测得|观察到", re.I)
_HEDGE = re.compile(r"尚未|未知|待定|预计|计划|(?<![模虚])拟(?!合)|设想|有望|"
                    r"\b(?:may|might|could|planned|future work|in principle|hypothes[ie]s)\b", re.I)
_CONDITION = re.compile(r"(?:仅|只在|条件|当|在.{1,20}(?:中|下|时)|样本|试验|测试|实验|仿真|模拟|现场|实测|"
                        r"\b(?:only|under|during|when|using|among|sample|test|trial|simulation|simulated|real|field)\b)", re.I)
_LIMITATION = re.compile(r"限制|局限|受限|不足|失效|无法|未能|不适用|不稳定|难以|"
                         r"\b(?:limit(?:ation|ed|s)?|fails?|unable|cannot|unstable|"
                         r"difficult|not applicable)\b", re.I)
_MEASUREMENT_GAP = re.compile(r"误差|偏差|\b(?:error|bias)\b", re.I)
_NEGATED = re.compile(r"未能|无法|不能|没有(?:发现|达到|改善|降低|提高|支持|增加|减少|上升|下降|变化)|不(?:支持|适用|能|会)|"
                      r"\b(?:cannot|unable|failed|does not|did not|do not|no evidence of)\b", re.I)
_UNCERTAIN = re.compile(r"尚未|未知|未说明|未报告|未披露|待定|可能|也许|预计|计划|(?<![模虚])拟(?!合)|设想|有望|假设|"
                        r"\b(?:unknown|not reported|not stated|may|might|could|planned|proposed|hypothes[ie]s)\b", re.I)
_PROMOTIONAL = re.compile(r"颠覆|革命性|领先全球|前所未有|史无前例|值得期待|开启未来|"
                          r"\b(?:revolutionary|groundbreaking|world.leading|unprecedented)\b", re.I)
_ENVIRONMENTS = (
    (re.compile(r"仿真|模拟|\b(?:simulation|simulated|virtual)\b", re.I),
     re.compile(r"真机|实机|现场|实地|\b(?:real.world (?:tests?|trials?|experiments?|evaluations?|measurements?)|"
                r"(?:in|on) (?:the )?real world|physical tests?|field tests?)\b", re.I)),
)
_WORDS = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*|[\u3400-\u9fff]+", re.I)
_NAME = re.compile(r"\b(?:[A-Z][a-z]+[A-Z][A-Za-z0-9-]*|[A-Z]{4,}[A-Za-z0-9-]*)\b")
_IDENTITY = re.compile(r"(?<![a-z0-9])(?=[a-z][a-z0-9._-]*\d)[a-z0-9]+(?:[-_.][a-z0-9]+)*(?![a-z0-9])", re.I)
_NAMED_ROLE = re.compile(r"\b(?:method|algorithm|model|benchmark|dataset|metric|approach)\s+(?:called\s+|named\s+)?"
                         r"([A-Z][A-Za-z0-9_-]{1,30})\b|\b([A-Z][A-Za-z0-9_-]{1,30})\s+"
                         r"(?:method|algorithm|model|benchmark|dataset|metric|approach)\b")
_METRIC = re.compile(r"\b(?:accuracy|precision|recall|sensitivity|specificity|latency|throughput|"
                     r"cost|energy|success rate|error rate|failure rate)\b|准确率|精确率|召回率|成功率|失败率|延迟|吞吐量|能耗", re.I)
_TITLE_GENERIC = {"framework", "large", "scale", "source", "open", "generalist", "robot", "robots",
                  "robotic", "robotics", "learning", "learn", "simulation", "simulator", "platform",
                  "unified", "high", "performance", "based", "approach", "method", "methods", "model",
                  "models", "system", "systems", "using", "towards", "training", "train", "benchmark",
                  "evaluation", "evaluating", "general", "task", "tasks", "data", "research", "new"}
_STOP = {"the", "and", "for", "with", "from", "that", "this", "their", "using", "used", "under", "were", "was", "are", "has", "have", "its", "into", "than", "also", "after", "before", "between", "study", "paper", "research", "results", "result", "method", "model", "system", "data", "test", "tests", "tested", "experiment", "experiments", "approach", "analysis", "showed", "shows", "found", "measured", "accuracy", "rate", "error", "performance", "sample", "samples", "simulation", "simulated", "real", "world", "physical", "field"}
_ZH_GENERIC = re.compile(r"(?:研究|实验|结果|数据|方法|模型|系统|测试|试验|分析|表现|性能|成功率|准确率|误差|"
                         r"材料|发现|显示|表明|指出|其中|通过|使用|进行|达到|在此|条件|样本|仿真|模拟|真机|"
                         r"实际|观察|测得|一个|一种|不同|相同|提高|降低|增加|减少|可以|能够|具有|发现了|的|了|与|和|在|为|是|中|下)")


def _sentences(item):
    if not isinstance(item, dict) or not isinstance(item.get("pages"), list):
        return []
    result = []
    for page in item["pages"][:100]:
        if not isinstance(page, dict) or type(page.get("page")) is not int or not isinstance(page.get("text"), str):
            continue
        # Scan delimiters once; never emit the cut-off end of an oversized page.
        original = page["text"]
        source = original[:150000]
        start = 0
        for found in _SENTENCE_END.finditer(source):
            if found.group() == "." and _ABBREVIATION.search(source[max(start, found.end() - 12):found.end()]):
                continue
            text = source[start:found.end()].strip()
            start = found.end()
            if 8 <= len(text) <= 400:
                result.append((page["page"], text))
                if len(result) >= 600:
                    return result
        if len(source) == len(original):
            text = source[start:].strip()
            if 8 <= len(text) <= 400:
                result.append((page["page"], text))
                if len(result) >= 600:
                    return result
    return result


def extract_claim(item):
    """Choose one complete, qualified observational sentence, or abstain."""
    choices = []
    for position, (page, text) in enumerate(_sentences(item)):
        if (_PROMOTIONAL.search(text) or _HEDGE.search(text) or re.match(r"\s*(?:\d+[).]|[-•])\s", text)
                or len(re.findall(r"(?:^|[\s;])\d+\)", text)) >= 2):
            continue
        if not _FINDING.search(text):
            continue
        score = (5 + 2 * bool(_NUMBER.search(text)) + 3 * bool(_CONDITION.search(text))
                 + 2 * bool(_LIMITATION.search(text)) + 3 * bool(_OBSERVED.search(text))
                 + 2 * bool(_OUTCOME.search(text))
                 - 5 * bool(_BACKGROUND.search(text)))
        if score <= 1:
            continue
        choices.append((score, -position, page, text))
    if not choices:
        return None
    _, _, page, text = max(choices)
    return {"statement": text, "excerpt": text, "page": page,
            "reason": "原文陈述了可核查的观察或比较；适用范围及条件以原文为准。"}


def _terms(text):
    terms = set()
    for match in _WORDS.finditer(text.casefold()):
        token = match.group()
        if token.isascii():
            if token in _STOP or _IDENTITY.fullmatch(token):
                continue
            token = _stem(token)
            if len(token) >= 4 and token not in _STOP:
                terms.add(token)
    return terms


def _stem(token):
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 7:
        token = re.sub(r"(?:ations|ation|ments|ment|ingly|ing|ed|es|s)$", "", token)
    elif len(token) > 5:
        token = re.sub(r"(?:ing|ed|s)$", "", token)
    return token


def _shared(old, new):
    ids = _identities(old) & _identities(new)
    words = _terms(old) & _terms(new)
    old_zh = " ".join(_ZH_GENERIC.sub(" ", word) for word in re.findall(r"[\u3400-\u9fff]+", old))
    new_zh = " ".join(_ZH_GENERIC.sub(" ", word) for word in re.findall(r"[\u3400-\u9fff]+", new))
    common = set()
    for block in SequenceMatcher(None, old_zh[:600], new_zh[:600]).get_matching_blocks():
        phrase = old_zh[block.a:block.a + block.size].strip()
        for piece in phrase.split():
            if len(piece) >= 2:
                common.add(piece)
    return ids, words, common


def _identities(text):
    result = set()
    for found in _IDENTITY.finditer(text):
        raw = found.group()
        if not (any(c.isupper() for c in raw) or re.search(r"[-_]\d", raw)):
            continue
        value = raw.casefold()
        result.add(value)
        base = re.sub(r"[-_.]?v\d+(?:\.\d+)*$", "", value)
        if len(base) >= 3:
            result.add(base)
        base = re.sub(r"[-_.]?\d+$", "", value)
        if len(base) >= 6:
            result.add(base)
    return result


def _named(text):
    return {name.casefold() for match in _NAMED_ROLE.finditer(text)
            if (name := (match.group(1) or match.group(2))) not in {"The", "This", "Our", "A", "An"}}


def _pairs(text):
    tokens = [t for t in re.findall(r"[a-z][a-z0-9-]*", text.casefold()) if t not in _STOP and len(t) >= 4]
    tokens = [_stem(t) for t in tokens]
    return set(zip(tokens, tokens[1:]))


def _different_conditions(old, new):
    for first, second in _ENVIRONMENTS:
        # Both conditions in either sentence do not establish an opposition.
        if ((first.search(old) and not second.search(old) and second.search(new) and not first.search(new)) or
            (second.search(old) and not first.search(old) and first.search(new) and not second.search(new))):
            old_word = first.search(old) or second.search(old)
            new_word = first.search(new) or second.search(new)
            return old_word.group(), new_word.group()
    return None


def _document_anchor(old, context, titles, title, sentences):
    """Relate whole documents before selecting a quotable result sentence."""
    combined = (title + " " + " ".join(text for _, text in sentences))[:50000]
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_-]*", combined)
    compact = [re.sub(r"[-_]", "", token.casefold()) for token in tokens[:10000]]
    title_head = titles.split(":", 1)[0].strip()
    if (re.fullmatch(r"[A-Z][A-Za-z0-9-]+(?:\s+[A-Z][A-Za-z0-9-]+){1,2}", title_head)
            and not any(word.casefold() in _TITLE_GENERIC for word in title_head.split())
            and re.search(r"(?<![A-Za-z0-9])" + re.escape(title_head) + r"(?![A-Za-z0-9])", combined, re.I)):
        return title_head
    old_ids = _identities(titles + " " + old)
    new_ids = _identities(combined)
    common_ids = old_ids & new_ids
    task_words = _terms(old + " " + context) & _terms(combined)
    chinese_clues = _shared(old[:1200], combined[:900])[2]
    if common_ids and (titles or task_words or chinese_clues):
        for found in _IDENTITY.finditer(titles + " " + old):
            if _identities(found.group()) & common_ids:
                return found.group()
    candidates = [m.group() for m in _NAME.finditer(titles + " " + old)
                  if m.group().casefold() not in _TITLE_GENERIC]
    initial = re.match(r"\s*([A-Z][a-z]{3,})\s*:", titles)
    if initial:
        candidates.append(initial.group(1))
    title_tokens = [re.sub(r"[-_]", "", t.casefold()) for t in re.findall(r"[A-Za-z][A-Za-z0-9_-]*", title)]
    candidates.extend(m.group() for m in _NAME.finditer(context) if m.group().casefold() not in _TITLE_GENERIC
                      if re.sub(r"[-_]", "", m.group().casefold()) in title_tokens)
    for name in candidates[:128]:
        needle = re.sub(r"[-_]", "", name.casefold())
        short_named = (len(needle) == 4 and initial and name == initial.group(1)
                       and bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", combined))
                       and len((_terms(old + " " + context) & _terms(combined)) - _TITLE_GENERIC) >= 2)
        if (len(needle) >= 5 or short_named) and any(needle == token or (len(needle) >= 7 and needle in token) for token in compact):
            return name
    # A literal specific phrase needs independent corroboration; generic title words do not count.
    common_terms = (_terms(old + " " + context) & _terms(combined)) - _TITLE_GENERIC
    for match in re.finditer(r"\b[A-Za-z]{4,}\s+[A-Za-z]{4,}\s+[A-Za-z]{4,}\b", titles):
        phrase = match.group()
        words = phrase.casefold().split()
        if (any(word in _TITLE_GENERIC or word in _STOP for word in words)
                or not re.search(r"(?<![A-Za-z])" + re.escape(phrase) + r"(?![A-Za-z])", combined, re.I)):
            continue
        if len(common_terms - {_stem(word) for word in words}) >= 2:
            return phrase
    # A title name embedded in a compound name must be independently corroborated.
    for match in re.finditer(r"\b[A-Z][a-z]{5,}\b", titles):
        name = match.group()
        if name.casefold() in _TITLE_GENERIC:
            continue
        if (any(name.casefold() in token.casefold() and len(token) > len(name)
                and re.search(r"[a-z][A-Z]", token) for token in tokens[:10000])
                and len(common_terms - {_stem(name.casefold())}) >= 2):
            return name
    return ""


def assess(statement, evidence, item):
    """Find a relevant original sentence and describe its conservative review signal."""
    if not isinstance(statement, str) or not statement.strip() or not isinstance(evidence, list):
        return None
    prior = [statement[:1000]] + [e.get("excerpt", "")[:1000] for e in evidence[:20]
                                  if isinstance(e, dict) and isinstance(e.get("excerpt"), str)]
    old = " ".join(prior)[:3000]
    titles = " ".join(e.get("title", "")[:400] for e in evidence[:20]
                      if isinstance(e, dict) and isinstance(e.get("title"), str))[:1200]
    context = " ".join(e.get("context", "")[:4000] for e in evidence[:20]
                       if isinstance(e, dict) and isinstance(e.get("context"), str))[:8000]
    new_title = item.get("title", "")[:400] if isinstance(item, dict) and isinstance(item.get("title"), str) else ""
    old_context = (old + " " + titles + " " + context)[:12000]
    sentences = _sentences(item)
    document_anchor = _document_anchor(old, context, titles, new_title, sentences)
    if document_anchor:
        candidates = []
        prior_metrics = set(_METRIC.findall((old + " " + context).casefold()))
        for position, (page, text) in enumerate(sentences):
            if not _FINDING.search(text) or _PROMOTIONAL.search(text) or _HEDGE.search(text):
                continue
            direct = _shared((old + " " + titles)[:1200], text)
            if not any(direct) and not re.match(
                    r"(?:our|we|the (?:result|study|experiments?|model|method|approach|assessment|analysis|evaluation|findings)|these|this|those|it|they|"
                    r"experimental|results?|however|in |under |while |with |for |using |across |when |such|as |overall|specifically)\b|"
                    r"(?:其|该|这|上述|我们|结果|实验)", text, re.I):
                continue
            sentence_metrics = set(_METRIC.findall(text.casefold()))
            if prior_metrics and sentence_metrics and prior_metrics.isdisjoint(sentence_metrics):
                continue
            if len(re.findall(r"(?:^|[\s;])\d+\)", text)) >= 2:
                continue
            background_only = bool(_BACKGROUND.search(text) and not _NUMBER.search(text))
            score = (5 + 3 * bool(_CONDITION.search(text)) + 2 * bool(_NUMBER.search(text))
                     + 2 * bool(_LIMITATION.search(text)) + 3 * bool(_OBSERVED.search(text))
                     + 5 * (document_anchor.casefold() in text.casefold()) - 8 * background_only)
            if score > 1:
                candidates.append((score, -position, page, text))
        if candidates:
            _, _, page, text = max(candidates)
            condition = _different_conditions(old, text)
            if condition:
                signal, reason = "limit", f"旧文提及「{condition[0]}」，新文提及「{condition[1]}」，请核对条件。"
            elif _LIMITATION.search(text):
                signal, reason = "limit", f"新原文提及「{_LIMITATION.search(text).group()}」，请核对其限制范围。"
            elif _MEASUREMENT_GAP.search(text):
                signal, reason = "insufficient", f"新原文提及「{_MEASUREMENT_GAP.search(text).group()}」，请核对其影响。"
            elif text.strip() == statement.strip():
                signal, reason = "support", "新材料重复同一表述；请核查来源独立性与条件。"
            else:
                found = _FINDING.search(text)
                anchor_pos = text.casefold().find(document_anchor.casefold())
                focus = anchor_pos if anchor_pos >= 0 else found.start()
                start = max(text.rfind(mark, 0, focus) for mark in (",", "，", ";", "；")) + 1
                stop = min((pos for mark in (",", "，", ";", "；", "。")
                            if (pos := text.find(mark, focus)) >= 0), default=len(text))
                clause = text[start:stop].strip()
                if not _FINDING.search(clause) and not _NUMBER.search(clause):
                    focus = found.start()
                    start = max(text.rfind(mark, 0, focus) for mark in (",", "，", ";", "；")) + 1
                    stop = min((pos for mark in (",", "，", ";", "；", "。")
                                if (pos := text.find(mark, focus)) >= 0), default=len(text))
                    clause = text[start:stop].strip()
                if re.search(r"\balthough\b", text, re.I):
                    tail = re.split(r"[,;]", text)[-1].strip()
                    if _FINDING.search(tail):
                        clause = tail
                if len(clause) > 100:
                    clause = clause[:100].rstrip() + "…"
                signal, reason = "insufficient", f"新原文写到「{clause}」；请核对方法、指标口径及条件。"
            same_form = document_anchor.casefold() in (new_title + " " + " ".join(s for _, s in sentences)).casefold()
            label = "共同线索" if same_form else "相关系列"
            priority = 70 if (_identities(document_anchor) or _NAME.fullmatch(document_anchor)
                              or len(document_anchor.split()) == 2) else 62
            return {"excerpt": text, "page": page, "match": f"{label}「{document_anchor}」；{reason}",
                    "signal": signal, "priority": priority}
    old_ids, old_named, old_metrics = _identities(old_context), _named(old_context), set(_METRIC.findall(old_context.casefold()))
    old_pairs = _pairs(old_context)
    title_ids = old_ids & _identities(new_title)
    choices = []
    previous_page, previous = None, ""
    for position, (page, text) in enumerate(sentences):
        context = (previous + " " + text) if page == previous_page else text
        previous_page, previous = page, text
        ids, words, phrases = _shared(old_context[:1200], context[:900])
        ids |= old_ids & _identities(context)
        if titles and not (ids or len(phrases) >= 2 or any(len(phrase) >= 6 for phrase in phrases)):
            continue
        current_named = _named(new_title + " " + context)
        metrics = set(_METRIC.findall(text.casefold()))
        if (old_named and current_named and old_named.isdisjoint(current_named)) or (old_metrics and metrics and old_metrics.isdisjoint(metrics)):
            continue
        direct_ids, direct_words, direct_phrases = _shared(old_context[:1200], text)
        direct_ids |= old_ids & _identities(text)
        if (context != text and not (direct_ids or direct_words or direct_phrases or (old_metrics & metrics))
                and not re.match(r"(?:it|its|they|their|these|this|those|such)\b|(?:其|该|这|上述)", text, re.I)):
            continue
        pairs = old_pairs & _pairs(context)
        aligned_task = bool(pairs and len(words) >= 2) or len(words) >= 3 or len(phrases) >= 2 or any(len(phrase) >= 6 for phrase in phrases)
        title_match = bool(title_ids and (words or phrases) and _FINDING.search(text))
        if not aligned_task and not (ids and (words or phrases)) and not title_match:
            continue
        if not _RESULT.search(text) and not _LIMITATION.search(text) and not _UNCERTAIN.search(text):
            continue
        support = sorted(phrases, key=lambda value: (-len(value), value))[:1] or [" ".join(pair) for pair in sorted(pairs)[:1]] or sorted(ids | title_ids)[:1] or sorted(words)[:1]
        strength = 4 * bool(ids or title_ids) + min(len(words), 4) + 2 * min(len(phrases), 3)
        strong_anchor = bool(ids or title_ids or (len(pairs) >= 2 and len(words) >= 3) or len(phrases) >= 2)
        choices.append((strength + 3 * bool(_FINDING.search(text)), bool(_RESULT.search(text)), -position, page, text, support, strong_anchor))
    if not choices:
        return None
    _, _, _, page, text, support, strong_anchor = max(choices)
    condition = _different_conditions(old, text)
    if _UNCERTAIN.search(text):
        signal, priority, reason = "insufficient", 45, "有关联的原文仍含未确认或未披露条件，需先核对具体证据。"
    elif condition:
        signal, priority, reason = "limit", 75, f"旧文提及「{condition[0]}」，新文提及「{condition[1]}」；条件不同，请勿直接比较结论。"
    elif _LIMITATION.search(text) and not _LIMITATION.search(old):
        signal, priority, reason = "limit", 72, f"新原文提及「{_LIMITATION.search(text).group()}」；请核对其是否影响原判断及适用条件。"
    elif _MEASUREMENT_GAP.search(text) and not _MEASUREMENT_GAP.search(old):
        signal, priority, reason = "insufficient", 65, f"新原文提及「{_MEASUREMENT_GAP.search(text).group()}」；请核对它是否影响原判断。"
    elif bool(_NEGATED.search(text)) != bool(_NEGATED.search(statement)) and _RESULT.search(text):
        signal, priority, reason = "conflict", 70, "相关原文的肯定与否定表述不同，请核对是否针对同一对象和条件。"
    elif statement.strip() == text.strip():
        signal, priority, reason = "support", 65, "新材料出现相同原文表述；仍需核查来源是否独立及条件是否一致。"
    elif _MEASUREMENT.search(old) and _MEASUREMENT.search(text) and _RESULT.search(text):
        old_numbers = {m.group().strip() for m in _MEASUREMENT.finditer(old)}
        new_numbers = {m.group().strip() for m in _MEASUREMENT.finditer(text)}
        if old_numbers != new_numbers:
            values = (f"旧文「{next(iter(old_numbers))}」，新文「{next(iter(new_numbers))}」；"
                      if len(old_numbers) == len(new_numbers) == 1 else "相关结果中的数值不同；")
            signal, priority, reason = "insufficient", 65, values + "请先核对对象、指标和测量口径，不能直接计算变化。"
        else:
            signal, priority, reason = "insufficient", 45, "原文有相近结果线索；请核对对象与条件，暂不能判断是否支持。"
    elif strong_anchor and (finding := _FINDING.search(text)):
        signal, priority, reason = "insufficient", 62, f"新原文出现「{finding.group()}」的结果表述；请核对对象、方法及条件后判断其影响。"
    else:
        signal, priority, reason = "insufficient", 45, "原文涉及相近的具体对象或任务；请核对条件和结果，暂不能判断其影响。"
    if support:
        reason = f"共同线索「{support[0]}」；" + reason
    return {"excerpt": text, "page": page, "match": reason, "signal": signal, "priority": priority}
