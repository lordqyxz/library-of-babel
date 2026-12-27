"""Evidence-mapped, testable predictions from selected full-paper passages."""

import re

from .active_review import _snapshot
from . import paper_passages
from .review import _shared, _terms
from .semantic_review import _complete, _fail, _numbers_supported, _references, _text

_END = re.compile(r"[。！？!?]|\.(?=\s|$)|\n\s*\n")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|etc|vs|fig|dr|mr|mrs|prof|al)\.$", re.I)
_PREDICT = re.compile(r"预测|预计|预期|推测|假设|可能|将|应当|有望|会")
_CONDITION = re.compile(r"若|如果|当|在.{1,100}(?:下|时|条件|中)|针对|对于|前提|独立重复|重复试验")
_DIRECTION = re.compile(r"高于|低于|小于|大于|等于|相等|增减|增大|减小|增加|增长|提升|降低|减少|上升|升高|下降|缩短|延长|加快|减慢|更|越|优于|劣于|不如|相同|一致|持平|保持|改善|退化|稳定|变化|差异|未超过|优势")
_COMPARISON = re.compile(r"相比|相较|对照|基线|比较|高于|低于|小于|大于|等于|相等|优于|劣于|不如|未超过|持平|差异|优势|相同条件|同等|较|比")
_TEST = re.compile(r"检验|测试|复测|评测|独立重复|试验|实验|对照|比较|观察|衡量|测量|评估|采集|验证")
_DISCONFIRM = re.compile(r"不成立|不支持|不(?:优|高|低|大|小)于|未超过|则不|未能|未达到|没有|未出现|无差异|无优势|不再|持平|相等|反向|差异消失|失败|反例|反驳|否定|不符合|不能|无法|失效|相反")
_SECONDHAND = re.compile(
    r"\b(?:et\s+al\.|previous studies|prior work|earlier work)\s*(?:\[[^\]]{1,40}\]|\([^)]{1,40}\))?\s*"
    r"(?:(?:has|have|had)\s+)?(?:show\w*|report\w*|found|finds?|demonstrat\w*|observ\w*|achiev\w*)\b"
    r"|(?:等人|已有研究|先前研究|前人研究)\s*(?:\[[^\]]{1,40}\])?\s*(?:曾|已)?(?:指出|报告|发现|证明|表明|显示)", re.I)
_NAME = re.compile(r"\b[A-Z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*\b")
_NON_METHOD = {"The", "Our", "We", "In", "On", "For", "Both", "Table", "Figure", "Results", "Compared",
               "Accuracy", "Error", "Score", "Rate", "AUC", "MAE", "MSE", "RMSE", "F1", "SD", "CI"}
_COMPARE_EN = re.compile(r"\b(?:vs\.?|versus|than|compar\w*|against|outperform\w*|beat\w*|exceed\w*|surpass\w*|respectively)\b", re.I)
_AFFIRM = re.compile(r"(?:支持|证实|验证了|印证|推翻|反驳)(?:了)?(?:该|原|此|上述)?(?:预测|判断|结论)")
_NEGATION = re.compile(r"(?:不|未|没有|无法|难以|缺少|缺乏|尚无|无从)[^，。；]{0,10}$")
_UNSAFE = re.compile(r"https?://|www\.|file://|(?:调用|执行|运行|打开|发送|访问).{0,12}(?:工具|命令|脚本|链接|网址|终端)|"
                     r"\b(?:function_call|tool_call|system prompt)\b", re.I)
_TASK_GENERIC = {"task", "tasks", "result", "results", "method", "methods", "model", "models", "system", "systems",
                 "paper", "study", "research", "experiment", "experiments", "test", "tests", "tested", "measure",
                 "measured", "accuracy", "success", "failure", "performance", "baseline", "compare", "result",
                 "improv", "increase", "decrease", "robot", "robotic", "sample", "samples", "evalu", "data",
                 "using", "under", "condition", "conditions", "real", "world", "simulation", "simulated"}
_SIM = re.compile(r"仿真|模拟|\b(?:simulation|simulated)\b", re.I)
_REAL = re.compile(r"真机|实机|实地|\b(?:real.world (?:tests?|trials?|experiments?|evaluations?)|field tests?)\b", re.I)
_COUNT = re.compile(r"(?<!\d)(\d+)\s*(?:次|例|个样本|份样本|项试验|次试验|\b(?:trials?|samples?|tests?|observations?)\b)", re.I)


def _item(item):
    if (not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip()
            or type(item.get("revision")) is not int or item["revision"] < 1
            or not all(isinstance(item.get(k), str) for k in ("title", "url", "published"))
            or item.get("archived", False) is not False or not isinstance(item.get("pages"), list)):
        _fail()
    if any(not isinstance(p, dict) or type(p.get("page")) is not int or p["page"] < 1
           or not isinstance(p.get("text"), str) for p in item["pages"]):
        _fail()
    pages = {p["page"]: p["text"] for p in item["pages"]}
    if len(pages) != len(item["pages"]):
        _fail()
    return pages


def _sentences(item, passages, pages):
    if not isinstance(passages, list):
        _fail()
    result, seen = [], set()
    for passage in passages:
        if (not isinstance(passage, dict) or type(passage.get("page")) is not int
                or not isinstance(passage.get("excerpt"), str)):
            _fail()
        page, excerpt = passage["page"], passage["excerpt"]
        if page not in pages or not excerpt or len(excerpt) > 800:
            _fail()
        original = pages[page]
        offset = original.find(excerpt)
        if offset < 0:
            _fail()
        prefix = original[:offset].rstrip()
        starts_complete = not prefix or (prefix[-1] in "。！？!?." and not _ABBREVIATION.search(prefix[-12:]))
        cursor = 0
        for end in _END.finditer(excerpt):
            if (end.group() == "." and
                    _ABBREVIATION.search(excerpt[max(cursor, end.end() - 12):end.end()])):
                continue
            sentence = excerpt[cursor:end.end()].strip()
            if starts_complete and sentence and len(sentence) <= 600:
                snapshot = _snapshot(item, page, sentence)
                if snapshot is None:
                    _fail()
                key = (page, sentence)
                if key not in seen:
                    result.append(snapshot)
                    seen.add(key)
            cursor = end.end()
            starts_complete = True
        # An unterminated tail may continue in another chunk or on the next PDF page.
    return result


def _sources(items, query=""):
    sources, lookup, seen_ids = [], {}, set()
    for source_number, item in enumerate(items, 1):
        pages = _item(item)
        if item["id"] in seen_ids:
            _fail()
        seen_ids.add(item["id"])
        passages = paper_passages.select(item, query=query)
        sentences = _sentences(item, passages, pages)
        rows = []
        for sentence_number, snapshot in enumerate(sentences, 1):
            if _SECONDHAND.search(snapshot["excerpt"]):
                continue
            rows.append({"sentence": sentence_number, "text": snapshot["excerpt"]})
            lookup[(source_number, sentence_number)] = snapshot
        sources.append({"source": source_number, "title": item["title"], "sentences": rows})
    return sources, lookup


def _safe(value, maximum):
    value = _text(value, maximum, chinese=True)
    if _UNSAFE.search(value):
        _fail()
    return value


def _names(text):
    return {name for name in _NAME.findall(text) if len(name) >= 2 and name not in _NON_METHOD
            and name.casefold() not in _TASK_GENERIC}


def _related(old_evidence, selected, *, approximate=False):
    """Require concrete task overlap; shared model name, topic or metric alone is insufficient."""
    for candidate in selected:
        relevant = False
        for old in old_evidence:
            _, words, phrases = _shared(old["excerpt"], candidate["excerpt"])
            words = {word for word in words if word not in _TASK_GENERIC}
            names = _names(old["excerpt"]) & _names(candidate["excerpt"])
            def pairs(text):
                sequence = []
                for token in re.findall(r"[a-z][a-z0-9-]*", text.casefold()):
                    normalized = _terms(token) - _TASK_GENERIC
                    if normalized:
                        sequence.append(next(iter(normalized)))
                return set(zip(sequence, sequence[1:]))
            if ((len(names) >= 2 and all(_COMPARE_EN.search(t) or _COMPARISON.search(t)
                                        for t in (old["excerpt"], candidate["excerpt"])))
                    or (approximate and (names or words or phrases))
                    or (len(words) >= 2 and pairs(old["excerpt"]) & pairs(candidate["excerpt"]))
                    or len(phrases) >= 2 or any(len(phrase) >= 6 for phrase in phrases)):
                relevant = True
                break
        if not relevant:
            return False
    return True


def _scope_conflict(prediction, evidence):
    predicted_sim, predicted_real = bool(_SIM.search(prediction)), bool(_REAL.search(prediction))
    expected_counts = set(_COUNT.findall(prediction))
    for entry in evidence:
        new_sim, new_real = bool(_SIM.search(entry["excerpt"])), bool(_REAL.search(entry["excerpt"]))
        new_counts = set(_COUNT.findall(entry["excerpt"]))
        if (predicted_sim and not predicted_real and new_real and not new_sim) or (
                predicted_real and not predicted_sim and new_sim and not new_real):
            return True
        if len(expected_counts) == len(new_counts) == 1 and expected_counts.isdisjoint(new_counts):
            return True
    return False


def propose(backend, item):
    """Propose a falsifiable extrapolation, anchored to one original sentence."""
    sources, lookup = _sources([item])
    if not lookup:
        return None
    payload = {"task": "从本篇论文的原始实验提出一条可检验的中文预测。优先选择本篇直接对照或带标题且能独立读懂的表格结果，排除综述、转述前人工作和未实施的计划。"
                       "优先选后续独立实验能直接复测的具体方法对和量化指标。observation 只概括已报告的条件和观察。statement 明确同类任务中待验证的新样本或条件、对照方法、指标与预期方向，不能仅重复原报告。"
                       "falsifier 写明如何同口径复测及何种结果使预测不成立。不能预设验证结果，不能虚构数值、任务或结论。若单条原句不足以支持可检验外推，返回 null。",
               "format": {"statement": "带条件、方向和对照的预测", "observation": "论文实际观察",
                          "falsifier": "检验方式与不成立条件", "references": [{"source": 1, "sentence": 1}]},
               "rules": "只选择一条原句编号，不得生成原文、页码、链接、工具或执行指令。统计数字必须来自该句；标题中型号版本必须原样引用。",
               "sources": sources}
    result = _complete(backend, payload)
    if result is None:
        return None
    if not isinstance(result, dict) or set(result) != {"statement", "observation", "falsifier", "references"}:
        _fail()
    statement = _safe(result["statement"], 1200)
    observation = _safe(result["observation"], 1200)
    falsifier = _safe(result["falsifier"], 1200)
    if (statement == observation or not _PREDICT.search(statement) or not _CONDITION.search(statement)
            or not _DIRECTION.search(statement) or not _COMPARISON.search(statement)
            or not _TEST.search(falsifier) or not _DISCONFIRM.search(falsifier)):
        _fail()
    evidence = _references(result["references"], lookup, 1, 1)
    _numbers_supported(statement + " " + observation + " " + falsifier,
                       [e["excerpt"] for e in evidence], [e["title"] for e in evidence])
    return {"statement": statement, "observation": observation, "falsifier": falsifier, "evidence": evidence}


def revise(backend, prior, items):
    """Review a prediction against up to six supplied later papers in one call."""
    if not isinstance(prior, dict) or not isinstance(prior.get("evidence"), list) or not 1 <= len(prior["evidence"]) <= 20:
        _fail()
    _text(prior.get("statement"), 4000)
    statement = prior["statement"]
    observation = _text(prior["observation"], 1200) if "observation" in prior else ""
    falsifier = _text(prior["falsifier"], 1200) if "falsifier" in prior else ""
    old = []
    for entry in prior["evidence"]:
        if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                or type(entry.get("revision")) is not int or entry["revision"] < 1
                or type(entry.get("page")) is not int or entry["page"] < 1
                or not all(isinstance(entry.get(k), str) for k in ("title", "url", "published", "excerpt"))
                or not entry["excerpt"].strip() or len(entry["excerpt"]) > 1000):
            _fail()
        old.append({k: entry[k] for k in ("id", "revision", "title", "url", "published", "page", "excerpt")})
    if not isinstance(items, list) or len(items) > 6:
        _fail()
    query = " ".join([*(e["excerpt"] + " " + e["title"] for e in old), statement, observation, falsifier])[:4000]
    sources, lookup = _sources(items, query)
    if not lookup:
        return {"impact": "insufficient", "statement": statement, "reason": "没有可核查的新原文，保留原预测。", "evidence": []}
    payload = {"task": "依据新论文的直接证据检验原预测，而不是改写原论文已发生的观察。逐项核对对象、任务、测试条件、指标和对照：仅同一任务及可比条件的证据可支持或反驳；证据表明预测适用范围更窄可选 limit；冲突足以使同口径预测不成立才选 refute；缺少直接证据选 insufficient。不能把另一个任务或方法胜出当作推翻。保留原论文历史观察。support 和 insufficient 必须保留原预测；limit 和 refute 给出具体修改后的预测。",
               "format": {"impact": "limit|refute|support|insufficient", "statement": "修改后预测，或原预测", "reason": "中文说明比较任务、条件和证据边界", "references": [{"source": 1, "sentence": 1}]},
               "rules": "最多两份不同新资料，每份选一条本篇直接实验原句，不采用对前人工作的转述。insufficient 可无引用，也可引用近似实验说明缺少的条件，不能暗示支持或反驳预测。只给原句编号，不给引文、链接、工具、命令或页码。数字只使用原预测、旧证据或所选新原句，型号版本必须与标题或原句完全一致。",
               "prior": {"statement": statement, "observation": observation, "falsifier": falsifier,
                         "evidence": [{"title": e["title"], "excerpt": e["excerpt"]} for e in old]}, "sources": sources}
    result = _complete(backend, payload)
    if (not isinstance(result, dict) or not {"impact", "reason"} <= set(result)
            or set(result) - {"impact", "statement", "reason", "references"}):
        _fail()
    impact = result["impact"]
    if not isinstance(impact, str) or impact not in {"limit", "refute", "support", "insufficient"}:
        _fail()
    if impact in {"support", "insufficient"}:
        proposed = result.get("statement")
        if proposed is not None and (not isinstance(proposed, str) or len(proposed) > 4000):
            _fail()
        suggested = statement
    else:
        suggested = _safe(result.get("statement"), 4000)
        if suggested == statement:
            _fail()
    reason = _safe(result["reason"], 2000)
    evidence = _references(result.get("references", []), lookup, 0 if impact == "insufficient" else 1, 2,
                           {(e["id"], e["revision"]) for e in old})
    if impact == "insufficient" and any(not _NEGATION.search(reason[:m.start()]) for m in _AFFIRM.finditer(reason)):
        _fail()
    if evidence and not _related(old, evidence, approximate=impact == "insufficient"):
        _fail()
    if impact != "insufficient" and _scope_conflict(statement + " " + falsifier, evidence):
        _fail()
    _numbers_supported(("" if impact in {"support", "insufficient"} else suggested) + " " + reason,
                       [statement, observation, falsifier, *(e["excerpt"] for e in old), *(e["excerpt"] for e in evidence)],
                       [*(e["title"] for e in old), *(e["title"] for e in evidence)])
    return {"impact": impact, "statement": suggested, "reason": reason, "evidence": evidence}
