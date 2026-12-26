"""仅用已收录报道归并事件、对照历史和生成有来源的 Markdown 日报。"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

BEIJING = timezone(timedelta(hours=8))
TOPICS = ("人工智能", "芯片", "具身智能", "财经", "国际")
_TOPIC_WORDS = {
    "具身智能": r"具身|机器人|机械臂|人形|自动驾驶|robot|humanoid|embodied|autonomous driving",
    "芯片": r"芯片|晶圆|半导体|光刻|显卡|制程|chip|wafer|semiconductor|gpu|foundry|hbm",
    "财经": r"财经|财报|营收|利率|降息|加息|资本开支|资本性?支出|通胀|融资|收购|上市|央行|美联储|"
            r"capex|capital expenditure|capital spending|revenue|earnings|inflation|interest rate|funding|ipo\b",
    "人工智能": r"人工智能|大模型|生成式|智能体|模型|深度学习|(?<![a-z])ai(?![a-z])|"
              r"openai|anthropic|deepseek|claude|gpt|gemini|llm|chatbot|artificial intelligence",
}
_ALIASES = {
    "meta": r"meta|脸书|facebook", "google": r"google|谷歌|alphabet",
    "nvidia": r"nvidia|英伟达|輝達|辉达", "tsmc": r"tsmc|台积电|台積電",
    "openai": r"openai|chatgpt", "anthropic": r"anthropic|claude",
    "microsoft": r"微软|microsoft", "amazon": r"亚马逊|amazon|aws",
    "tesla": r"特斯拉|tesla", "apple": r"苹果|apple", "amd": r"amd|超威",
    "intel": r"英特尔|intel", "asml": r"阿斯麦|asml", "samsung": r"三星|samsung",
    "bytedance": r"字节跳动|bytedance", "tencent": r"腾讯|tencent",
    "alibaba": r"阿里巴巴|alibaba", "deepseek": r"深度求索|deepseek",
    "unitree": r"宇树|unitree", "fed": r"美联储|federal reserve|fed",
}
_SUBJECTS = {
    "capex": r"资本开支|资本支出|资本性支出|capex|capital (?:expenditure|spending)",
    "results": r"财报|季度业绩|营收|净利润|earnings|financial results|revenue",
    "funding": r"融资|募资|funding|raises? \$|fundrais",
    "exports": r"出口限制|出口管制|出口禁令|export (?:ban|control|restriction)",
    "factory": r"建厂|工厂|晶圆厂|量产|factory|foundry|mass production|fab\b",
    "rates": r"利率|降息|加息|interest rate|rate (?:cut|hike|decision)",
    "chip": r"芯片|半导体|显卡|chip|gpu", "robot": r"机器人|人形|robot|humanoid",
    "model": r"模型|大语言|model|gpt|claude|gemini|llm",
    "data_center": r"数据中心|data cent(?:er|re)",
}
_ENTITIES = {
    key: re.compile(r"(?<![a-z])(?:" + pattern + r")(?![a-z])")
    for key, pattern in _ALIASES.items()
}
_OFFICIAL = (
    "atmeta.com", "meta.com", "openai.com", "nvidia.com", "anthropic.com", "abc.xyz",
    "googleblog.com", "blog.google", "tsmc.com", "tesla.com", "microsoft.com",
    "apple.com", "amd.com", "federalreserve.gov", "intel.com", "asml.com",
)
_PRODUCT = re.compile(
    r"(?:gpt|claude|gemini|qwen|deepseek|blackwell|h100|h200|b200|gb200|llama)"
    r"[- ]?\d*(?:\.\d+)?"
)
_LAUNCH = re.compile(r"发布|推出|亮相|问世|launch|unveil|introduc|releas|debut")
_QUARTERS = (
    r"q1\b|一季度|第一季|first quarter", r"q2\b|二季度|第二季|second quarter",
    r"q3\b|三季度|第三季|third quarter", r"q4\b|四季度|第四季|fourth quarter",
)
_NUMBER = re.compile(
    r"[$¥€￥]?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*(?:万亿|亿|万|千|百|billion|trillion|"
    r"million|bn|[%％]|nm|纳米))?(?:美元|人民币|元|美金|台|家|人|倍|个)?"
)


def _when(article: dict) -> datetime:
    stamp = datetime.fromisoformat(article["published"])
    if stamp.tzinfo is None:
        raise ValueError("新闻发布时间须包含时区")
    return stamp.astimezone(BEIJING)


def _compact(text: str) -> str:
    return re.sub(r"[^\w]+", "", text.casefold())


def _topic(article: dict) -> str:
    topic = article.get("topic")
    if topic in TOPICS:
        return topic
    for text in (topic or "", article["title"], article["summary"]):
        for label, words in _TOPIC_WORDS.items():
            if re.search(words, text, re.I):
                return label
    return "国际"


def _official(article: dict) -> bool:
    try:
        host = urlsplit(article["url"]).hostname or ""
    except ValueError:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in _OFFICIAL)


def _figures(text: str) -> dict[str, str]:
    """提取可原样引用的数字，排除日期、时刻和字母紧接的型号。"""
    text = re.sub(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?|\d{1,2}:\d{2}", "", text)
    values = {}
    for match in _NUMBER.finditer(text):
        raw = match.group()
        if match.start() and re.fullmatch("[a-zA-Z]", text[match.start() - 1]):
            continue
        if re.fullmatch(r"(?:19|20)\d{2}", raw):
            continue
        key = re.sub(r"[\s,]", "", raw.casefold()).replace("％", "%")
        values.setdefault(key, raw)
    return values


@dataclass(frozen=True)
class _Item:
    row: dict
    stamp: datetime
    thread: str
    title: str
    entities: set[str]
    subjects: set[str]
    products: set[str]
    years: set[str]
    quarters: set[int]
    figures: dict[str, str]

    @classmethod
    def read(cls, row: dict, stamp: datetime) -> "_Item":
        title = row["title"].casefold()
        contents = f"{row['title']} {row['summary']}"
        return cls(
            row, stamp, (row.get("thread") or "").strip().casefold(), _compact(title),
            {name for name, word in _ENTITIES.items() if word.search(title)},
            {name for name, word in _SUBJECTS.items() if re.search(word, title)},
            {re.sub("[- ]", "", s) for s in _PRODUCT.findall(title)},
            set(re.findall(r"20\d{2}", title)),
            {i for i, pattern in enumerate(_QUARTERS) if re.search(pattern, title)},
            _figures(contents),
        )

    def keys(self) -> Iterator[tuple]:
        if self.thread:
            yield ("thread", self.thread)
        if self.title:
            yield ("title", self.title)
        for name in self.entities:
            for subject in self.subjects:
                yield ("subject", name, subject)


def _similarity(a: _Item, b: _Item) -> int:
    if a.thread and b.thread:
        return 100 if a.thread == b.thread else 0
    if a.title == b.title and a.title:
        return 90
    if a.years and b.years and a.years.isdisjoint(b.years):
        return 0
    if a.quarters and b.quarters and a.quarters.isdisjoint(b.quarters):
        return 0
    if a.products and b.products and a.products.isdisjoint(b.products):
        return 0
    subjects = a.subjects & b.subjects
    common = a.figures.keys() & b.figures.keys()
    if not (a.entities & b.entities and subjects):
        return 0
    # 泛称如“芯片”不够具体，除非同日都在报道发布，或能找到相同型号、数字。
    if subjects <= {"chip", "robot", "model"} and not (common or a.products & b.products):
        if a.stamp.date() != b.stamp.date() or not (_LAUNCH.search(a.title) and _LAUNCH.search(b.title)):
            return 0
    return 10 + len(subjects) + min(len(common), 5)


class _Index:
    """先按事件标识、标题或公司与事项建立索引，对每个键只比较前 48 个候选。"""

    def __init__(self) -> None:
        self.buckets: dict[tuple, list[_Item]] = defaultdict(list)

    def add(self, item: _Item) -> None:
        for key in item.keys():
            if len(self.buckets[key]) < 48:
                self.buckets[key].append(item)

    def best(self, item: _Item) -> _Item | None:
        candidates = (x for key in item.keys() for x in self.buckets.get(key, ()))
        matched = [(score, x) for x in candidates if (score := _similarity(item, x))]
        if not matched:
            return None
        return max(matched, key=lambda pair: (pair[0], pair[1].stamp, pair[1].row["id"]))[1]


def _compare(current: _Item, prior: _Item | None) -> tuple[str, str]:
    if not prior:
        return "新收录", "本地资料中未找到更早的同一事件报道。"
    stamp = prior.stamp.date().isoformat()
    new = [raw for key, raw in current.figures.items() if key not in prior.figures]
    if new:
        values = "、".join(new[:3])
        older = "、".join(list(prior.figures.values())[:3])
        old = f"对照稿提到 {older}。" if older else ""
        return "进展", f"较 {stamp} 对照稿，本稿另见数字 {values}。{old}统计口径需核对。"
    before = _compact(prior.row["title"] + prior.row["summary"])
    current_text = _compact(current.row["title"] + current.row["summary"])
    if current_text in before or (current.title == prior.title and not current.row["summary"]):
        return "重复报道", f"标题或正文已见于 {stamp} 的报道，未识别出新增内容。"
    return "进展", f"与 {stamp} 的稿件相比，表述有变化，尚不能确认事实发生变化。"


def _make_event(group: list[_Item], history: _Index) -> dict:
    group.sort(key=lambda x: (_official(x.row), x.stamp, x.row["id"]), reverse=True)
    main = group[0]
    # 有标识的报道优先用于历史定位，主来源仍优先选原始发布方。
    anchor = next((item for item in group if item.thread), main)
    prior = history.best(anchor)
    if prior is None and anchor is not main:
        prior = history.best(replace(main, thread=anchor.thread))
    status, change = _compare(main, prior)
    rows = [item.row for item in group]
    return {
        **{k: main.row[k] for k in ("id", "title", "summary", "lang", "published")},
        "topic": next((r["topic"] for r in rows if r.get("topic") in TOPICS), _topic(main.row)),
        "articles": rows,
        "previous": prior.row if prior else None,
        "status": status,
        "change": change,
    }


def _priority(event: dict) -> tuple:
    return (
        event.get("signal", {}).get("score", 0),
        event["status"] != "重复报道", event["status"] == "进展",
        _official(event["articles"][0]), len({a["source"] for a in event["articles"]}),
        _when(event), event["id"],
    )


def build_events(articles: list[dict], day: str) -> list[dict]:
    """按北京时间筛选，归并当天新闻，用更早的本地报道作为对照。"""
    target = date.fromisoformat(day)
    today, older = [], []
    for article in articles:
        stamp = _when(article)
        if stamp.date() <= target:
            bucket = today if stamp.date() == target else older
            bucket.append(_Item.read(article, stamp))
    history, anchors = _Index(), _Index()
    for item in sorted(older, key=lambda x: (x.stamp, _official(x.row)), reverse=True):
        history.add(item)
    groups: dict[str, list[_Item]] = {}
    for item in sorted(today, key=lambda x: (bool(x.thread), x.stamp, x.row["id"]), reverse=True):
        anchor = anchors.best(item)
        if not anchor:
            anchors.add(item)
            anchor = item
        groups.setdefault(anchor.row["id"], []).append(item)
    events = [_make_event(group, history) for group in groups.values()]
    return sorted(events, key=_priority, reverse=True)


def _plain(text: str) -> str:
    text = " ".join(text.split()).replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\*\x60_\[\]|])", r"\\\1", text)


def _source(article: dict) -> str:
    name = _plain(article["source"] or article["feed"] or "未署名来源")
    url = article["url"].strip()
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("https", "http") and parsed.hostname:
            escaped = quote(url, safe=":/?&=+#%,-._~")
            return f"[{name}]({escaped})"
    except ValueError:
        pass
    return f"{name}（无可用链接）"


def select_events(events: list[dict]) -> list[dict]:
    ordered = sorted(events, key=_priority, reverse=True)
    selected, extra = [], []
    counts = Counter()
    for event in ordered:
        counts[event["lang"]] += 1
        (selected if counts[event["lang"]] <= 6 else extra).append(event)
    return (selected + extra)[:12]


def render_daily(events: list[dict], day: str) -> str:
    """选取至多 12 件当日事件，优先中英文主报道各 6 条，缺项据实说明。"""
    target = date.fromisoformat(day)
    chosen = select_events([e for e in events if _when(e).date() == target])
    lines = [f"# 物理 AI 与前沿研究日报 · {day}", ""]
    if not chosen:
        return "\n".join(lines + [
            "当日暂无已收录的报道，中文和英文均为 0 条。"
            "目前没有可核对的短期进展。现有资料不足以判断长期趋势。\n"
        ])
    counts = Counter(e["lang"] for e in chosen)
    status = Counter(e["status"] for e in chosen)
    topics = Counter(e["topic"] for e in chosen)
    gap = "，现有报道不足以凑齐中英文各 6 条" if min(counts["zh"], counts["en"]) < 6 else ""
    sections = tuple(dict.fromkeys(("物理 AI", "具身智能", "AI 前沿", *TOPICS, *topics)))
    focus = "、".join(topic for topic in sections if topics[topic] == max(topics.values()))
    lines.append(
        f"本期选入 **{len(chosen)}** 件事，中文主报道 {counts['zh']} 条、英文主报道 {counts['en']} 条{gap}。"
        f"对照本地历史，{status['进展']} 件有新增表述，{status['新收录']} 件为新收录，"
        f"{status['重复报道']} 件为重复报道。"
        f"**{focus}** 在本期报道中占比最高，单日样本不足以判断长期趋势。"
    )
    for topic in sections:
        if not topics[topic]:
            continue
        lines.extend(["", f"## {topic}"])
        for event in chosen:
            if event["topic"] != topic:
                continue
            lines.extend(["", f"**{_plain(event['title'])}**", ""])
            summary = event["summary"].strip()
            if summary and summary != event["title"]:
                lines.extend([_plain(summary[:180]) + ("…" if len(summary) > 180 else ""), ""])
            if signal := event.get("signal"):
                lines.extend([f"**{signal['stage']}**　{_plain(signal['check'])}", ""])
            if event.get("previous") or not event.get("signal"):
                lines.extend([f"**{event['status']}**　{_plain(event['change'])}", ""])
            refs = list(dict.fromkeys(_source(row) for row in event["articles"]))
            if event["previous"]:
                refs.append("历史对照 " + _source(event["previous"]))
            lines.append("来源　" + " · ".join(refs))
    return "\n".join(lines) + "\n"
