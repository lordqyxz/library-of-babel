"""Local, source-grounded comparison of explicitly selected snapshots."""

import json
import math
import re
from datetime import datetime
from decimal import Decimal

from .chat import backends
from .ollama import ModelError
from .ranking import _terms, rank, split_page

_STOP = set("通过 进行 研究 结果 使用 一个 这些 可以 相关 方法 模型 系统 数据 实验 分析 基于 不同 没有 需要 可能 其中 表示 以及 这个 该项 显示 发现 表明 我们 他们 the a an and or of to in for on with is are was were this that from by using study results data model method".split())
_NUMBERS = re.compile(r"(?<![0-9.])\d+(?:\.\d+)?%?")
_METRICS = (("抓取成功率", ("抓取成功率", "grasp success rate")),
            ("成功率", ("成功率", "success rate")), ("准确率", ("准确率", "accuracy")),
            ("精确率", ("精确率", "precision")), ("召回率", ("召回率", "recall")),
            ("耗时", ("耗时", "latency")))
_SUBJECT = r"机器人|机械臂|机械手|\brobotic\s+arm\b|\brobot(?:ic|s)?\b"
_QUALIFIER = re.compile(
    r"不超过|未超过|超过|高于|低于|不少于|不低于|不高于|大于|小于|至少|至多|"
    r"约|大约|大概|近似|接近|左右|以上|以下|以内|以外|上下|不到|不及|预计|估计|目标|计划|预期|期望|未|没有|不是|并非|不为|不等于|"
    r"[<>≤≥≈~～±]|\d+(?:\.\d+)?\s*%?\s*(?:[-–—至到]|\bto\b)\s*\d+(?:\.\d+)?\s*%|"
    r"\b(?:at\s+least|at\s+most|no\s+more\s+than|no\s+less\s+than|above|below|under|over|"
    r"less\s+than|more\s+than|greater\s+than|up\s+to|or\s+more|or\s+less|approximately|approx(?:imately)?\.?|about|around|roughly|nearly|almost|near|"
    r"estimated|estimate|expected|target|goal|aims?|intended|planned|not|no|never|cannot|without|failed|between)\b", re.I)


def _words(text: str) -> set[str]:
    return {word for word in _terms(text) if word not in _STOP and not word.isdigit() and len(word) > 1}


def _parts(item: dict) -> list[dict]:
    return [{"id": item["id"], "revision": item["revision"], "page": page["page"],
             "number": number, "text": text}
            for page in item["pages"] for number, text in enumerate(split_page(page["text"]), 1)]


def _cosine(a, b):
    if len(a) != len(b) or not a:
        raise ValueError("向量维度无效")
    norm = math.hypot(*a) * math.hypot(*b)
    score = sum(x * y for x, y in zip(a, b)) / norm if norm else 0
    if not math.isfinite(score):
        raise ValueError("向量无效")
    return score


def _facts(text: str) -> dict:
    text = text.casefold()
    env = {label for label, terms in (("仿真", ("仿真", "模拟", "simulation", "simulated")),
           ("真机", ("真机", "实机", "真实世界", "real-world", "real world", "physical robot")))
           if any(term in text for term in terms)}
    planned = bool(re.search(r"计划|拟将|预计|规划|planned|proposed|\bwill\b", text))
    actual = bool(re.search(r"试点|实测|已测试|实际测试|已完成|measured|observed|piloted|pilot|tested", text))
    stage = {label for label, found in (("计划", planned), ("试点或实测", actual)) if found}
    metrics = {label for label, terms in _METRICS if any(t in text for t in terms)}
    if "抓取成功率" in metrics:
        metrics.discard("成功率")
    patterns = (("测试次数", r"(?:测试|试验|试跑)\s*(\d+)\s*次|(\d+)\s*(?:次测试|次试验|trials?\b|tests?\b)"),
                ("样本数", r"(?:样本(?:量|数)?|受试者|参与者|samples?|participants?)\s*[:：]?\s*(\d+)|(\d+)\s*(?:个样本|名受试者|samples?\b|participants?\b)"))
    counts = {}
    for label, pattern in patterns:
        values = {a or b for a, b in re.findall(pattern, text, re.I)}
        if values:
            counts[label] = values
    return {"env": env, "stage": stage, "metrics": metrics, "counts": counts}


def _differences(a: dict, b: dict) -> list[tuple[str, str, str]]:
    result = []
    for key, label in (("env", "环境"), ("stage", "阶段"), ("metrics", "指标")):
        x, y = a[key], b[key]
        if x and y and x != y:
            result.append((label, "、".join(sorted(x)), "、".join(sorted(y))))
    for label in ("测试次数", "样本数"):
        x, y = a["counts"].get(label, set()), b["counts"].get(label, set())
        if len(x) == len(y) == 1 and x != y:
            result.append((label, next(iter(x)), next(iter(y))))
    return result


def _date(value: str):
    try:
        return datetime.fromisoformat(value).timestamp() if value else None
    except (ValueError, OverflowError, OSError):
        return None


def _excerpt(text: str, other: str, question: str) -> str:
    sentences = [s.strip() for s in re.findall(r"[^。！？!?;；\n]+[。！？!?;；]?", text) if s.strip()]
    if not sentences:
        return text[:200]
    qterms, terms = _query_words(question), _words(other)
    return max(sentences, key=lambda s: 8 * len(_words(s) & qterms) + len(_words(s) & terms)
               + (2 if _NUMBERS.search(s) else 0))[:240]


def _query_words(question: str) -> set[str]:
    clean = re.sub(_SUBJECT, " ", question, flags=re.I)
    clean = re.sub(r"有什么|什么|哪些|如何|怎么|是否|变化|对比|比较|请问|以及|\b(?:and|what|which|how|compare|difference)\b", " ", clean, flags=re.I)
    return _words(clean)


def _task_words(text: str) -> set[str]:
    clean = re.sub(_SUBJECT, " ", text, flags=re.I)
    clean = re.sub(r"真机|实机|仿真|模拟|真实世界|成功率|准确率|精确率|召回率|测试|试验|评测|实验|样本|任务|结果|指标|次数|百分比|达到|分别|进行了|进行|共计|其中|记录|"
                   r"\b(?:real.world|simulation|simulated|physical|success|rate|accuracy|precision|recall|tests?|trials?|experiments?|samples?|tasks?|results?|measured|observed)\b|"
                   r"\d+(?:\.\d+)?\s*%?|[的在上共为是次]", " ", clean, flags=re.I)
    return _words(clean)


def _percentage(text: str, facts: dict) -> tuple[str, Decimal] | None:
    values = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*%", text)
    if len(values) != 1 or len(facts["metrics"]) != 1 or _QUALIFIER.search(text):
        return None
    metric = next(iter(facts["metrics"]))
    if metric == "耗时":
        return None
    sentences = re.split(r"[。！？!?；;\n]|\.(?=\s|$)", text.casefold())
    aliases = next(terms for label, terms in _METRICS if label == metric)
    if not any(re.search(r"\d+(?:\.\d+)?\s*%", sentence)
               and any(alias in sentence for alias in aliases) for sentence in sentences):
        return None
    return metric, Decimal(values[0])


def _factual(text: str) -> bool:
    return bool(re.search(
        r"\d+(?:\.\d+)?\s*(?:%|次|个样本|名受试者|毫秒|秒|小时|公里|米|kg|ms|samples?|trials?|tests?|participants?|seconds?)\b|"
        r"\d+(?:\.\d+)?\s*(?:%|次|个样本|名受试者|毫秒|秒|小时|公里|米)(?![a-z])|"
        r"实测|测得|测试通过|完成部署|完成测试|实际部署|实验验证|实验证明|measured|observed|tested|deployed|completed|demonstrated", text, re.I))


def _candidate(parts: list[dict], query: str, method: str, vectors, query_vector):
    scores = rank(query, [p["text"] for p in parts], vectors=vectors, query_vector=query_vector, limit=8)
    hits = scores[method]
    return [row["index"] for row in hits] if hits else []


def _pair(focus: dict, baseline: dict, newer: list[dict], older: list[dict], question: str,
          vectors: tuple[list, list] | None, method: str, query_vector=None) -> dict:
    # Rank each side independently first; compare at most eight candidates per side.
    qa = question.strip() or " ".join(p["text"] for p in older)
    qb = question.strip() or " ".join(p["text"] for p in newer)
    def centroid(group):
        return [sum(values) / len(group) for values in zip(*group)]
    va = (query_vector if question.strip() else centroid(vectors[1])) if vectors else None
    vb = (query_vector if question.strip() else centroid(vectors[0])) if vectors else None
    indices_a = _candidate(newer, qa, method, vectors[0] if vectors else None, va)
    indices_b = _candidate(older, qb, method, vectors[1] if vectors else None, vb)
    found = bool(indices_a and indices_b)
    indices_a, indices_b = indices_a or [0], indices_b or [0]
    words_a, words_b = [_words(p["text"]) for p in newer], [_words(p["text"]) for p in older]
    qwords = _query_words(question)
    best, choice = -float("inf"), (0, 0)
    for i in indices_a:
        a = words_a[i]
        for j in indices_b:
            b = words_b[j]
            shared = len(a & b)
            lexical = shared / max(1, math.sqrt(len(a) * len(b)))
            relevance = (len(a & qwords) + len(b & qwords)) / max(1, len(qwords)) if qwords else 0
            semantic = _cosine(vectors[0][i], vectors[1][j]) if vectors else 0
            score = (semantic if method == "vector" else (lexical + semantic) / 2 if method == "hybrid" else lexical) + relevance
            if score > best:
                best, choice = score, (i, j)
    i, j = choice
    a, b = newer[i]["text"], older[j]["text"]
    common = words_a[i] & words_b[j]
    facts_a, facts_b = _facts(a), _facts(b)
    differences = _differences(facts_a, facts_b)
    date_a, date_b = _date(focus["published"]), _date(baseline["published"])
    reversed_time = date_a is not None and date_b is not None and date_a < date_b
    order = "两份资料有发布日期；所选新材料早于基线，不能认定时间上的新增。" if reversed_time else (
        "按明确发布日期核对先后。" if date_a is not None and date_b is not None else "缺少明确发布日期，按指定对照顺序比较。")
    relevant = not question.strip() or bool(qwords and qwords & words_a[i] and qwords & words_b[j])
    if reversed_time:
        status, delta = "insufficient", "所选顺序与发布日期相反，不能确认时间上的新增。"
    elif not found or not relevant:
        status, delta = "insufficient", "所选片段没有提供所问问题的足够依据。"
    elif a.strip() == b.strip():
        status, delta = "same", "所选原文片段相同。"
    elif len(common) < 2:
        status, delta = "insufficient", "所选片段的共同依据不足，不能确认是否描述同一事项。"
    elif differences:
        status, delta = "incomparable", "两段所述的实验条件、阶段或样本不同，不能直接比较。"
    elif not (_factual(a) and _factual(b)):
        status, delta = "insufficient", "片段缺少双方可核对的具体结果或动作，无法确认实际变化。"
    else:
        status, delta = "different", "所选原文的表述或数值不同；这本身不能证明效果提升或结论被推翻。"
    quote_a, quote_b = _excerpt(a, b, question), _excerpt(b, a, question)
    percent_a, percent_b = _percentage(a, facts_a), _percentage(b, facts_b)
    comparable_percent = percent_a and percent_b and percent_a[0] == percent_b[0]
    same_task = bool(_task_words(a) & _task_words(b))
    if status == "different" and comparable_percent and not same_task:
        status, delta = "insufficient", "两份材料缺少可核对的共同任务依据，暂不相减。"
    details = []
    for label in ("env", "stage"):
        x, y = facts_a[label], facts_b[label]
        name = "环境" if label == "env" else "阶段"
        if x or y:
            details.append(f"{name}：新材料{'、'.join(sorted(x)) if x else '未说明'}，基线{'、'.join(sorted(y)) if y else '未说明'}")
        else:
            details.append(f"{name}未明确")
    for label in ("测试次数", "样本数"):
        x, y = facts_a["counts"].get(label, set()), facts_b["counts"].get(label, set())
        if x or y:
            details.append(f"{label}：新材料{'、'.join(sorted(x)) if x else '未说明'}，基线{'、'.join(sorted(y)) if y else '未说明'}")
    if not facts_a["counts"] and not facts_b["counts"]:
        details.append("测试次数和样本数未明确")
    impact = "当前证据不足以确认原判断是否需要调整。"
    check = "查看所选原文及上下文，确认两段是否回答同一问题。"
    if status == "same":
        impact = "该对片段未显示文字变化；不能代表全文一致。"
        check = "核对其他相关片段，确认全文是否仍有变化。"
    elif status == "incomparable":
        delta = "；".join(f"{label}不同：新材料 {x}，基线 {y}" for label, x, y in differences) + "，不能直接比较。"
        if comparable_percent and any(d[0] == "环境" for d in differences):
            delta += f" 新材料{'、'.join(sorted(facts_a['env']))} {percent_a[1]}%，基线{'、'.join(sorted(facts_b['env']))} {percent_b[1]}%。"
        impact = "应分别记录两项结果，不能据此判断效果变化或调整原结论。"
        names = {d[0] for d in differences}
        check = ("查找相同环境下的基线，再比较对应指标。" if "环境" in names else
                 "查找相同阶段的实测资料，确认计划是否实际完成。" if "阶段" in names else
                 "查找测试次数和样本一致的结果，确认比较口径。" if names & {"测试次数", "样本数"} else
                 "查找相同指标的结果，核对统计口径。")
    elif status == "different" and comparable_percent:
        metric, new_value = percent_a
        old_value = percent_b[1]
        known_environment = (len(facts_a["env"]) == 1 and facts_a["env"] == facts_b["env"]
                             and facts_a["stage"] == facts_b["stage"] and "计划" not in facts_a["stage"])
        ambiguous_counts = (facts_a["counts"] != facts_b["counts"] or
                            not facts_a["counts"] or
                            any(len(values) != 1 for item in (facts_a, facts_b) for values in item["counts"].values()))
        if known_environment and not ambiguous_counts:
            if new_value == old_value:
                delta = f"{metric}均为 {new_value}%；原文表述存在差异，请人工核查。"
            else:
                gap = abs(new_value - old_value)
                delta = f"{metric}从 {old_value}% 到 {new_value}%，相差 {gap} 个百分点。"
        else:
            delta = f"{metric}：基线 {old_value}%，新材料 {new_value}%；比较条件尚不明确，暂不相减。"
        impact = f"可补充记录新材料中的{metric} {new_value}%；仅凭这两个数不能确认效果改善或因果。"
        check = "核对任务、环境和统计口径是否一致，再判断原结论是否需要调整。"
    elif status == "different":
        delta = f"新材料提到「{quote_a}」；基线提到「{quote_b}」。"
        check = "核对这两处表述的对象与条件，确认是否代表同一指标。"
    if (_QUALIFIER.search(a) or _QUALIFIER.search(b)) and re.search(r"\d\s*%", a + b):
        def percentage_sentence(text):
            sentences = re.split(r"(?<=[。！？!?；;])|\n|(?<=\.)\s+", text)
            return next((s.strip() for s in sentences if re.search(r"\d\s*%", s)), text.strip())
        if status == "different":
            delta = f"新材料提到「{percentage_sentence(a)}」；基线提到「{percentage_sentence(b)}」。"
        else:
            delta += f" 新材料原句：「{percentage_sentence(a)}」；基线原句：「{percentage_sentence(b)}」。"
        delta += " 原文含限定，不能视为确定值。"
    return {"baseline": baseline["id"], "status": status, "delta": delta,
            "conditions": order + " " + "；".join(details) + "。",
            "impact": impact,
            "check": check,
            "evidence": [newer[i], older[j]]}


def compare(items: list[dict], question: str, method: str, generator: str, library) -> dict:
    parts = [_parts(item) for item in items]
    if any(not p for p in parts) or sum(map(len, parts)) > 1200:
        raise ValueError("资料没有可检索片段或总片段数超过 1200。")
    warnings, vectors, query_vector = [], None, None
    if method != "bm25":
        try:
            model, _ = library.client.models()
            if not model:
                raise ValueError("没有本地向量模型")
            vectors = [library.client.embed(model, [p["text"] for p in group]) for group in parts]
            if any(len(vec) != len(group) for vec, group in zip(vectors, parts)):
                raise ValueError("向量数量不匹配")
            for vec in vectors:
                for value in vec:
                    _cosine(value, value)
                    if len(value) != len(vectors[0][0]):
                        raise ValueError("向量维度不匹配")
            if question.strip():
                query_vector, = library.client.embed(model, [question])
                _cosine(query_vector, vectors[0][0])
        except (ValueError, TypeError, ModelError, OverflowError):
            vectors, method = None, "bm25"
            warnings.append("向量模型不可用，已使用本地关键词对照。")
    pairs = [_pair(items[0], item, parts[0], parts[i], question,
                   (vectors[0], vectors[i]) if vectors else None, method, query_vector)
             for i, item in enumerate(items[1:], 1)]
    result = {"mode": "local", "generator": "", "method": method, "warnings": warnings, "pairs": pairs}
    if generator:
        try:
            if any(p["status"] == "insufficient" or any(
                    _QUALIFIER.search(e["text"]) or (re.search(r"\d\s*%", e["text"])
                    and _percentage(e["text"], _facts(e["text"])) is None) for e in p["evidence"])
                   for p in pairs):
                raise ValueError("依据不足或原文含限定")
            _, models = library.client.models()
            backend = backends(library.client.port, models, library.providers).get(generator)
            if backend is None:
                raise ValueError("模型不可用")
            payload = {"question": question, "pairs": [{"index": i, "new": p["evidence"][0]["text"],
                       "baseline": p["evidence"][1]["text"]}
                       for i, p in enumerate(pairs)]}
            raw = backend.complete("仅返回 JSON 对象，格式为 {\"pairs\":[{\"index\":0,\"new_quote\":\"原文短引\",\"old_quote\":\"原文短引\",\"explanation\":\"简明对照\"}]}。引用必须逐字来自各自原文，说明只可依据两条引用，不要推断提高、因果或结论调整，不要添加数字。", json.dumps(payload, ensure_ascii=False))
            generated = json.loads(raw)
            rows = generated["pairs"]
            if not isinstance(rows, list) or len(rows) != len(pairs):
                raise ValueError("结构无效")
            edits = []
            for i, (row, pair) in enumerate(zip(rows, pairs)):
                if not isinstance(row, dict) or set(row) != {"index", "new_quote", "old_quote", "explanation"} or type(row["index"]) is not int or row["index"] != i:
                    raise ValueError("配对序号无效")
                sources = [e["text"] for e in pair["evidence"]]
                for key, source in zip(("new_quote", "old_quote"), sources):
                    value = row[key]
                    if not isinstance(value, str) or not 5 <= len(value) <= 240 or value not in source:
                        raise ValueError("引用无法核对")
                explanation = row["explanation"]
                quotes = row["new_quote"] + " " + row["old_quote"]
                if (not isinstance(explanation, str) or not 1 <= len(explanation) <= 200
                        or not set(_NUMBERS.findall(explanation)) <= set(_NUMBERS.findall(quotes))
                        or len(_words(explanation) & _words(quotes)) < 2
                        or re.search(r"百分点|percentage\s+points?|提升|提高|下降|优于|超过|证明|推翻|反驳|显著|因果|导致|improv|outperform|increase|decrease|prove|caus|significant|https?://", explanation, re.I)):
                    raise ValueError("解释未通过保守核对")
                edits.append(row)
            for pair, row in zip(pairs, edits):
                pair["delta"] += f" 模型对照：{row['explanation']}（新材料：{row['new_quote']}；基线：{row['old_quote']}）。"
            result.update(mode="generated", generator=generator)
        except Exception:
            warnings.append("生成模型不可用或结果未通过核对，已使用本地对照。")
    return result
