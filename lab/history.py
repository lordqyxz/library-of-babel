"""五次公司公告构成的可复核历史样例。金额统一为亿美元。"""

import re
from dataclasses import asdict, dataclass
from datetime import date

from .library import Document, Library, Passage
from .ollama import Ollama


@dataclass(frozen=True)
class Disclosure:
    """同一主体、同一财年、同一统计口径的一次披露。"""

    day: str
    period: str
    slug: str
    low: float
    high: float
    note: str
    actual: bool = False

    @property
    def url(self) -> str:
        """对应的 Meta 投资者关系公告。"""
        return ("https://investor.atmeta.com/investor-news/press-release-details/"
                f"{self.day[:4]}/Meta-Reports-{self.slug}-Results/")

    @property
    def summary(self) -> str:
        """供检索的人工整理摘要。"""
        result = f"实际支出 {self.low:g}" if self.actual else f"支出指引 {self.low:g}–{self.high:g}"
        return (f"{self.day}，Meta 公布 2025 年全年资本开支（CapEx，含融资租赁本金）"
                f"数据，{result} 亿美元。{self.note}")


META = (
    Disclosure("2025-01-29", "2024 年报", "Fourth-Quarter-and-Full-Year-2024", 600, 650,
               "公司预计，生成式 AI 和核心业务投资将推动开支增长。"),
    Disclosure("2025-04-30", "2025 一季报", "First-Quarter-2025", 640, 720,
               "公司将上调归因于支持 AI 的数据中心追加投资，以及预计将上升的基础设施硬件成本。"),
    Disclosure("2025-07-30", "2025 二季报", "Second-Quarter-2025", 660, 720,
               "公司收窄了预期区间，表示将继续为人工智能及业务运营增加算力。"),
    Disclosure("2025-10-29", "2025 三季报", "Third-Quarter-2025", 700, 720,
               "对比二季报，公司再次上调区间下限，维持上限。"),
    Disclosure("2026-01-28", "2025 年报", "Fourth-Quarter-and-Full-Year-2025", 722.2, 722.2,
               "第四季度单季支出 221.4 亿美元。本次披露了完整财年的实际金额。", True),
)


def archive(client: Ollama) -> Library:
    """构建隔离的公告摘要索引，不混入其他来源。"""
    library = Library(client)
    library.documents = {
        item.day: Document("Meta · " + item.period, [Passage(1, 1, item.summary)], True)
        for item in META
    }
    return library


def timeline() -> list[dict]:
    """披露值及相对上一份公告的变化，按时间排列。"""
    rows = []
    for index, item in enumerate(META):
        change = "首份年度指引"
        if index:
            prior = META[index - 1]
            if item.actual:
                change = f"实际值比上次指引上限高 {item.low - prior.high:g} 亿美元"
            else:
                delta = (item.high + item.low - prior.high - prior.low) / 2
                change = f"区间中点较上次上调 {delta:g} 亿美元"
        rows.append({**asdict(item), "url": item.url, "change": change, "summary": item.summary})
    return rows


def as_of(library: Library, day: str, question: str, method: str, limit: int,
          generator: str) -> dict:
    """在检索和构造提示词之前排除截点之后的所有材料。"""
    try:
        cutoff = date.fromisoformat(day)
    except (TypeError, ValueError):
        raise ValueError("请选择有效的回放日期。") from None
    keys = [key for key in reversed(library.documents) if date.fromisoformat(key) <= cutoff]
    if not keys:
        raise ValueError("此时还没有已披露的公告。")
    if not isinstance(question, str):
        raise ValueError("请输入问题。")
    # 对明确的时态先选定披露类别，避免把全年指引当作已经发生的支出。
    asks_actual = re.search(r"(全年|年度|2025).{0,8}(实际|最终|花了)|实际(支出|开支)", question)
    asks_latest = re.search(r"最新|最近|当前|目前|上一次", question)
    missing_actual = False
    if asks_actual:
        actual = [item.day for item in META if item.actual and item.day in keys]
        missing_actual = not actual
        keys = actual or keys[:1]
    elif asks_latest and re.search(r"指引|预期|预算|预计", question):
        keys = [item.day for item in reversed(META) if not item.actual and item.day in keys][:1]
    result = library.search(question, keys, method, limit, "" if missing_actual else generator)
    if missing_actual:
        result["mode"] = "insufficient"
        result["answer"] = f"截至 {day}，所选公告只有年度指引，尚无全年实际支出。"
        result["evidenceStatus"] = "insufficient"
        result["evidenceReason"] = result["answer"]
    lookup = {item.day: item.url for item in META}
    for source in result["sources"].values():
        source["url"] = lookup[source["id"]]
        source["name"] += " · " + source["id"]
    result["cutoff"] = day
    return result
