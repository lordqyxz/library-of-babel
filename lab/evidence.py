"""Bounded, generic clues for document identity and answer-bearing passages."""
import re
from decimal import Decimal

_ID = re.compile(r"(?<![a-z0-9])(?=[a-z][a-z0-9._-]*\d)[a-z0-9]+(?:[-_.][a-z0-9]+)*(?![a-z0-9])", re.I)
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_ASK_NUMBER = re.compile(r"是多少|多少|几(?:个|次|台|只|人|件|年|月|日|小时|分钟|秒|米|元)|数值|数额|\b(?:how many|how much|what (?:is|was) the (?:number|amount|rate))\b", re.I)
_ASK_DATE = re.compile(r"何时|什么时候|什么时间|什么日期|哪(?:一)?天|哪(?:一)?年|几月几(?:日|号)|哪月哪(?:日|号)|几号|几点(?:钟)?|\b(?:when|what (?:date|time|day|year))\b", re.I)
_ASK_MONTH_DAY = re.compile(r"几月几(?:日|号)|哪月哪(?:日|号)")
_ASK_CLOCK = re.compile(r"几点(?:钟)?|\bwhat time\b", re.I)
_TEMPORAL_CONDITION = re.compile(r"(?:何时|什么时候|什么时间)(?:需要|应该|应当|可以|才能)|\bwhen\s+(?:should|can|must)\b", re.I)
_MONTH = r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.?(?![a-z])"
_MONTH_DAY = re.compile(r"(?<!\d)(?:1[0-2]|0?[1-9])月\s*(?:3[01]|[12]\d|0?[1-9])(?:日|号)|"
                        r"(?<!\d)(?:19|20)\d{2}[-/.](?:1[0-2]|0?[1-9])[-/.](?:3[01]|[12]\d|0?[1-9])(?!\d)|"
                        r"(?<!\d)(?:1[0-2]|0?[1-9])[-/](?:3[01]|[12]\d|0?[1-9])[-/](?:19|20)\d{2}(?!\d)|"
                        r"\b" + _MONTH + r"\s+(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?\b|"
                        r"\b(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?\s+" + _MONTH, re.I)
_CLOCK = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?!\d)|"
                    r"(?:上午|下午|早上|晚上|中午|凌晨)?\s*(?:\d{1,2}|[一二三四五六七八九十两]{1,3})点(?:钟|半|[一二三四五六七八九十\d]+分)?|"
                    r"\b(?:1[0-2]|0?[1-9])\s*(?:a\.?m\.?|p\.?m\.?)\b", re.I)
_RELATIVE_DATE = re.compile(r"昨天|前天|今天|明天|后天|昨日|次日|翌日|当日|当天|当晚|上周|本周|下周|上个月|本月|下个月|去年|今年|明年|"
                            r"\b(?:yesterday|today|tomorrow|the next day|the previous day|last week|this week|next week|last month|this month|next month)\b", re.I)
_TIME_UNCERTAIN = re.compile(r"待定|未定|尚未确定|尚未发生|未发生|尚未举行|尚未公布|尚未发布|时间未确定|日期未确定|预计|拟定|计划于|"
                             r"\b(?:pending|unknown|not yet|not scheduled|to be determined|tbd|expected|scheduled for)\b", re.I)
_ASK_REASON = re.compile(r"为什么|为何|什么原因|原因是什么|目的(?!地)|用意|\bwhy\b", re.I)
_ASK_ACTION = re.compile(r"如何|怎样|怎么|如何处理|\bhow (?:to|do|should|can)\b", re.I)
_ASK_EFFECT = re.compile(r"什么作用|有什么用|起什么作用|何种作用|什么影响|什么后果|有什么影响|有何影响|\b(?:what (?:effect|purpose|benefit)|what does .{1,60} do)\b", re.I)
_ASK_OBJECT = re.compile(r"(?:哪种|哪款|哪个|什么|哪一款|哪一种)(?:设备|装置|工具|机器|型号|器材|仪器|机型)|"
                         r"(?:哪一款|哪款)|"
                         r"\b(?:which|what)\s+(?:device|equipment|instrument|machine|model|tool)\b", re.I)
_ASK_RESPONSIBLE = re.compile(r"负责人(?:是谁|叫什么|是哪位|为谁|是(?:哪个|什么)|由谁)|谁(?:是|担任)负责人|谁负责|谁来|由谁|谁执行|谁承担|\bwho\s+(?:is responsible|will|handles|performs|carries out)\b", re.I)
_ASK_METHOD = re.compile(r"(?:什么|哪种|哪一种|哪类)(?:方法|办法|方式|手段)|(?:怎么|如何|怎样)(?:判断|判定|识别|确认)|\b(?:what|which)\s+(?:method|approach|procedure)\b", re.I)
_REASON = re.compile(r"因为|由于|缘于|原因是|因此|导致|使得|以便|为了|为避免|避免|防止|以免|故而|造成|使.{0,25}(?:困难|受限|失败)|"
                     r"\b(?:because|due to|owing to|results? from|in order to|causes?|caused by|leads? to|can hurt|makes?\b.{0,60}\bdifficult|when\b.{0,80}\bcan)\b", re.I)
_CAUSE_BY = re.compile(r"(?<!原)因(?!素|子|为|此|果|应|由)[^，。！？；;\n]{2,30}?(?:而|改期|取消|暂停|推迟|更改|调整|关闭|延期|中断|终止)")
_NOT_DESCRIBED = re.compile(r"(?:尚未|未曾|未|没有|并未|不曾)(?:具体|明确|详细|实际)?(?:说明|描述|记录|提及|公布|给出|披露|标明|指出|确定|写明)|"
                            r"(?:原因|方法|办法|步骤|负责人)(?:尚未|未|没有)(?:说明|描述|记录|提供|确定)|原因(?:是|为)?(?:未知|不明)|"
                            r"\b(?:not described|not specified|not disclosed|not provided|no explanation)\b", re.I)
_ACTION = re.compile(r"应该|应当|应先|需要|须|应|先|再|请|使用|采用|进行|检查|更换|清洗|调整|清理|记录|保留|保存|存放|避免|放行|处理|决定|复核|确认|讨论|批准|发布|"
                     r"\b(?:use|uses|using|check|inspect|replace|clean|adjust|record|keep|avoid|verify|rinse|apply|applies|remove|should|must|enable|enables|leverage|leverages|train|trained|estimate|estimates|calculate|predict|measure|measures|control|performs)\b", re.I)
_EFFECT = re.compile(r"改善|降低|减少|提高|防止|提供|用于|有助|能够|使得|促进|支持|影响|"
                     r"\b(?:improve|improves|reduce|reduces|enable|enables|prevent|prevents|support|supports|provide|provides|allow|allows|increase|increases|result|results|hurt|makes?\b.{0,60}\bdifficult)\b", re.I)
_DIMENSIONS = {
    "frequency": (r"频率|frequency", {"hz": "1", "khz": "1000", "mhz": "1000000", "ghz": "1000000000"}),
    "temperature": (r"温度|temperature", {"℃": "1", "°c": "1", "摄氏度": "1"}),
    "length": (r"长度|距离|宽度|高度|length|distance|width|height", {"mm": ".001", "毫米": ".001", "cm": ".01", "厘米": ".01", "m": "1", "米": "1", "meter": "1", "meters": "1", "metre": "1", "metres": "1", "km": "1000", "千米": "1000"}),
    "area": (r"面积|area", {"m²": "1", "m2": "1", "㎡": "1", "平方米": "1", "square meter": "1", "square meters": "1", "square metre": "1", "square metres": "1", "km²": "1000000", "km2": "1000000", "平方公里": "1000000", "公顷": "10000", "hectare": "10000", "hectares": "10000"}),
    "mass": (r"重量|质量|weight|mass", {"g": ".001", "克": ".001", "gram": ".001", "grams": ".001", "kg": "1", "千克": "1", "公斤": "1", "kilogram": "1", "kilograms": "1"}),
    "ratio": (r"比例|百分比|成功率|准确率|rate|percentage", {"%": "1", "％": "1", "percent": "1"}),
}
_UNIT_LOOKUP = {unit: (dimension, Decimal(scale)) for dimension, (_, units) in _DIMENSIONS.items() for unit, scale in units.items()}
_OTHER_UNITS = {"ms", "usd", "eur", "元", "美元", "欧元", "英镑", "毫秒", "秒", "分钟", "小时", "天", "周", "个月", "次", "人", "台", "只", "条", "件", "份", "项", "组", "帧", "个", "头", "羽"}
_UNITS = "(?:" + "|".join(re.escape(u).replace(r"\ ", r"\s+") for u in sorted(set(_UNIT_LOOKUP) | _OTHER_UNITS, key=len, reverse=True)) + r"|°\s*c)"
_NUMBER = re.compile(r"(?<![a-z0-9.])(?P<value>\d+(?:\.\d+)?|[一二三四五六七八九十百千万两]+)\s*[|:：]?\s*(?P<unit>" + _UNITS + r")(?![a-z])|(?<![a-z0-9.])(?P<bare>\d+(?:\.\d+)?|[一二三四五六七八九十百千万两]+)", re.I)
_UNIT_PREFIX = re.compile(r"(?<![a-z])(?P<unit>" + _UNITS + r")(?![a-z])[\s)|:：]*$", re.I)
_FIELDS_STOP = {"什么", "多少", "几何", "是否", "可以", "需要", "哪个", "哪些", "怎样", "如何", "怎么", "数据", "记录", "报告", "研究", "模型", "项目", "实验", "结果", "资料", "情况", "内容", "上一", "同一", "另一", "去年", "今年", "设备", "材料", "文件", "what", "which", "number", "amount", "many", "much"}
_DATE = re.compile(r"(?<!\d)(?:19|20)\d{2}[-/.年]\s*\d{1,2}(?:[-/.月]\s*\d{1,2}日?)?|(?<!\d)\d{1,2}月\s*\d{1,2}日")
_REFERENCE_NUMBER = re.compile(r"第\s*\d+\s*(?:章|节|卷|页|册)|(?:卷|章|节|页|编号|序号|型号|批次)\s*[:：]?\s*\d+|"
                               r"\b(?:chapter|section|volume|vol|page|id)\s*[:：.]?\s*\d+\b", re.I)


def identities(text):
    return {m.group(0).casefold() for m in _ID.finditer(text)} | {m.group(0) for m in _YEAR.finditer(text)}


def unique_head_phrases(query, heads, eligible=None):
    eligible = set(heads) if eligible is None else eligible
    phrases = set()
    for sequence in re.findall(r"[\u3400-\u9fff]+", query):
        for size in (4, 5, 6):
            for pos in range(len(sequence) - size + 1):
                phrase = sequence[pos:pos + size]
                if (not re.search(r"什么|多少|哪些|如何|怎么|是否|请问|为什么", phrase)
                        and sum(phrase in head for group, head in heads.items() if group in eligible) == 1):
                    phrases.add(phrase)
    return phrases


def measurements(text):
    """Normalize explicit comparable units; never interpret years as measurements."""
    results = set()
    for match in _NUMBER.finditer(text):
        value, unit = match.group("value") or match.group("bare"), match.group("unit")
        if not unit:
            prefix = _UNIT_PREFIX.search(text[max(0, match.start() - 32):match.start()])
            unit = prefix.group("unit") if prefix else None
        if not value or not unit or not value.isascii():
            continue
        normalized = re.sub(r"\s+", " ", unit.casefold()).replace("° c", "°c")
        if normalized in _UNIT_LOOKUP:
            dimension, factor = _UNIT_LOOKUP[normalized]
            results.add((dimension, Decimal(value) * factor))
    return results


def identity_conflict(requested, observed):
    """Different identity kinds cannot conflict or satisfy one another."""
    for numeric in (False, True):
        wanted = {x for x in requested if x.isdigit() == numeric}
        present = {x for x in observed if x.isdigit() == numeric}
        if wanted and present and wanted.isdisjoint(present):
            return True
    return False


def _fields(query):
    text = _ID.sub(" ", _YEAR.sub(" ", query.casefold()))[-48:]
    text = re.sub(r"是多少|有多少|多少|哪些|什么|几何|如何|怎么|是否|请问", " ", text)
    chunks = re.findall(r"[\u3400-\u9fff]+|[a-z]{3,}", text)
    terms = set()
    for chunk in chunks:
        if chunk.isascii():
            if chunk not in _FIELDS_STOP:
                terms.add(chunk)
        else:
            terms.update(chunk[i:i + 2] for i in range(len(chunk) - 1)
                         if chunk[i:i + 2] not in _FIELDS_STOP)
    return terms


def number_clue(query, text):
    """Reject years/identifiers alone; accept a quantity tied to a unit or query field."""
    clean = _REFERENCE_NUMBER.sub(lambda m: " " * len(m.group()), _MONTH_DAY.sub(lambda m: " " * len(m.group()), _DATE.sub(
        lambda m: " " * len(m.group()), _ID.sub(
            lambda m: m.group() if m.group().casefold() in _UNIT_LOOKUP else " " * len(m.group()), text))))
    fields = _fields(query)
    q = query.casefold()
    wanted = {dimension for dimension, (pattern, _) in _DIMENSIONS.items() if re.search(pattern, q)}
    for match in _NUMBER.finditer(clean):
        value, unit = match.group("value") or match.group("bare"), match.group("unit") or ""
        if not unit:
            prefix = _UNIT_PREFIX.search(clean[max(0, match.start() - 32):match.start()])
            unit = prefix.group("unit") if prefix else ""
        if value == "一" and match.start() and clean[match.start() - 1] in "另同上每某这那其任第":
            continue
        if value == "一" and unit == "个" and not re.search(r"(?:共|有|仅|只有|达到)\s*$", clean[max(0, match.start() - 4):match.start()]):
            continue
        if value.isascii() and re.fullmatch(r"(?:19|20)\d{2}", value) and (not unit or unit == "年"):
            continue
        left = max((clean.rfind(c, 0, match.start()) for c in "。！？!?；;\n"), default=-1) + 1
        stops = [p for c in "。！？!?；;\n" if (p := clean.find(c, match.end())) >= 0]
        right = min(stops) if stops else len(clean)
        around = clean[left:right].casefold()
        unit_l = re.sub(r"\s+", " ", unit.casefold()).replace("° c", "°c")
        dimension = _UNIT_LOOKUP.get(unit_l, (None, None))[0]
        if wanted and dimension not in wanted:
            continue
        matching_unit = bool(unit and (unit_l in q or dimension in wanted))
        if any(field in around for field in fields) or matching_unit:
            return True
    return False


def _clauses(text):
    return [clause for clause in re.split(r"[，,。！？!?；;\n]", text) if clause and not _NOT_DESCRIBED.search(clause)]


def _datetime_clue(query, text):
    for clause in re.split(r"[。！？!?；;\n]", text):
        if _NOT_DESCRIBED.search(clause) or _TIME_UNCERTAIN.search(clause):
            continue
        if _ASK_MONTH_DAY.search(query):
            if _MONTH_DAY.search(clause):
                return True
        elif _ASK_CLOCK.search(query):
            if _CLOCK.search(clause):
                return True
        elif _MONTH_DAY.search(clause) or _CLOCK.search(clause) or _RELATIVE_DATE.search(clause) or _YEAR.search(clause):
            return True
    return False


def _responsibility_clue(query, text):
    target = re.sub(r"请问|负责人是谁|谁来负责|谁负责|谁来|由谁负责|由谁|谁执行|谁承担|负责人|是谁|"
                    r"\b(?:who|is responsible for|will|handles|performs|carries out)\b|[？?\s]", " ", query, flags=re.I).strip()
    anchors = {s.strip("的") for s in re.findall(r"[\u3400-\u9fff]{2,}|[a-z]{3,}", target.casefold())
               if s.strip("的") not in {"", "项目", "工作", "任务", "负责", "the", "for"}}
    actions = ("检查", "复核", "审核", "检修", "维修", "部署", "清洗", "记录", "测试", "审批", "采购", "处理", "安装", "执行", "回复", "承担")
    if any(anchor not in actions for anchor in anchors):
        anchors.difference_update(actions)

    def relevant(clause):
        clause = clause.casefold()
        if not anchors or any(anchor in clause for anchor in anchors):
            return True
        for anchor in anchors:
            for action in actions:
                if action in anchor and action in clause:
                    subject = anchor.replace(action, "")
                    if not subject or (len(subject) >= 2 and subject in clause):
                        return True
        return False

    for clause in _clauses(text):
        if re.search(r"计划|拟由|预计|建议|或由|可能|不确定|待定|未知|无人|(?:不|未|并非|不是|没有)由|(?:不|未|没有)(?:负责|执行|承担|回复)|\b(?:plan|planned|proposed|may|not|unknown)\b", clause, re.I):
            continue
        # An actor must be attached to responsibility or execution, not mere approval.
        passive = re.search(r"由\s*([\u4e00-\u9fff]{2,8}|[A-Z][a-z]+)\s*(?:负责|执行|承担|实施|完成|处理|复核|回复)", clause)
        if passive and re.fullmatch(r"某人|相关人员|系统|平台|程序|机器|自动", passive.group(1)):
            continue
        actor = re.search(r"(?:[\u4e00-\u9fff]{2,12}|[A-Z][a-z]+|[A-Z]{2,8})(?:负责(?!人)|承担|执行|主持|完成|实施|处理|复核|回复)|"
                          r"由[\u4e00-\u9fffA-Za-z]{2,12}(?:负责|执行|承担|实施|完成|处理|复核|回复)|"
                          r"\b[A-Z][a-z]+\s+(?:is responsible for|handles|performs|carries out)\b", clause)
        role = re.search(r"负责人(?:是|为|[:：])\s*([\u4e00-\u9fff]{2,8}|[A-Z][a-z]+)", clause)
        role_named = bool(role and not re.match(r"未知|未定|待定|尚未|某人|相关人员", role.group(1)))
        if (actor or role_named) and relevant(clause):
            return True
    return False


def _method_clue(text):
    for clause in _clauses(text):
        if re.search(r"(?:无需|不需要|不必).{0,15}(?:操作|处理|检查|清洗|更换)", clause):
            return True
        if re.search(r"(?:根据|依据|基于)[^，。；;]{2,30}(?:判断|判定|识别|确认|为依据)|先[^，。；;]{2,30}再[^，。；;]{2,30}", clause):
            return True
        for found in re.finditer(r"(?:采用|使用|通过|利用|检查|观察|测量|比较|对照|读取|核对|清洗|调整|校准|分析)(?:了|的)?([\u4e00-\u9fff]{2,16})", clause):
            if not re.match(r"(?:目标|计划|方法|办法|方式|过程|操作|工作|相关|相应|该项|设备|系统)", found.group(1)):
                return True
        if re.search(r"\b(?:compare|inspect|check|measure|read|clean|calibrate|use|using|analyse|analyze)\s+(?:the\s+|a\s+|an\s+)?[a-z][a-z-]{2,}", clause, re.I):
            return True
    return False


def answer_signal(query, text):
    if _ASK_RESPONSIBLE.search(query):
        return _responsibility_clue(query, text), "片段未说明所问行动的负责人。"
    if _ASK_DATE.search(query) and not _TEMPORAL_CONDITION.search(query):
        return _datetime_clue(query, text), "片段未给出可核对的所问日期或时刻。"
    if _ASK_METHOD.search(query):
        return _method_clue(text), "片段未说明所问方法或判断步骤。"
    if _ASK_OBJECT.search(query):
        concrete_id = any(_ID.search(clause) and re.search(
            r"型号|机型|设备|仪器|装置|采用|选用|\b(?:model|device|instrument|use|uses)\b", clause, re.I)
            for clause in re.split(r"[，,。！？!?；;\n]", text))
        if re.search(r"型号|机型|\bmodel\b", query, re.I):
            if concrete_id or re.search(r"(?:型号|机型)\s*(?:为|是|[:：])\s*[\u3400-\u9fff]{2,8}型", text):
                return True, ""
        else:
            for found in re.finditer(r"(?:使用|采用|选用|配备|安装|采购)\s*(?:了|一台|一套|一架|该|的)*\s*([\u3400-\u9fff]{2,12})", text):
                candidate = re.sub(r"^(?:了|一台|一套|一架|该|的|新|合适|适当|适用|大型|小型|某种|特定|这种|相关|相应)+", "", found.group(1))
                if len(candidate) >= 2 and not re.match(r"(?:设备|仪器|工具|机器|装置|系统|产品|方案|相关|相应|新设备)", candidate):
                    return True, ""
            for found in re.finditer(r"\b(?:use|uses|using|employs?|selects?|install(?:ed)?)\s+(?:an?\s+|the\s+)?([a-z][a-z-]{2,})", text, re.I):
                if found.group(1).casefold() not in {"device", "equipment", "instrument", "machine", "model", "tool", "system", "new", "appropriate"}:
                    return True, ""
            if concrete_id:
                return True, ""
        return False, "片段未说明所问设备或型号。"
    if _ASK_REASON.search(query):
        for clause in _clauses(text):
            if _CAUSE_BY.search(clause):
                return True, ""
            for match in _REASON.finditer(clause):
                if match.group() not in ("因此", "故而") or not _NOT_DESCRIBED.search(text):
                    return True, ""
        return False, "片段未说明所问原因。"
    if _ASK_ACTION.search(query):
        return any(_ACTION.search(clause) for clause in _clauses(text)), "片段未说明所问操作或处理方式。"
    if _ASK_EFFECT.search(query):
        return bool(_EFFECT.search(text)), "片段未说明所问作用或结果。"
    if _ASK_NUMBER.search(query):
        return number_clue(query, text), "片段未给出可核对的相关数值或单位。"
    return None, ""


def undisclosed_for_query(query, text):
    pattern = re.compile(r"(?:尚未|未曾|未|没有|并未)(?:明确|公开|正式|具体)?(?:披露|公布|记录|提供|说明|提及|报告|给出|列出|确定|测量)|未知|未定|尚不明确|信息不详|\b(?:not disclosed|not reported|not provided|not specified|not measured|no information|unknown)\b", re.I)
    fields = _fields(query)
    for clause in re.split(r"[，,。！？!?；;\n]", text):
        if pattern.search(clause) and any(field in clause.casefold() for field in fields):
            return True
    return False
