"""在 Meta 同一财年的五份披露摘要上对照检索排名、拒答与历史回放。"""

import argparse
from datetime import date, timedelta
from pathlib import Path

from .evaluate import _RunClient, _position, _row
from .history import META, archive, as_of
from .library import Library
from .ollama import Ollama

# 题目、目标公告、核对要点。只把题目交给检索器，日期和要点仅供事后评分。
CASES = (
    ("最初预计开销会增长，主要是哪两方面的投入在推动？", META[0], "生成式 AI 和核心业务"),
    ("哪一类设备预计会变贵，促使公司调高支出计划？", META[1], "基础设施硬件"),
    ("年度预算改为 640 至 720 亿美元时，公司还要往哪里追加投资？", META[1], "支持 AI 的数据中心"),
    ("为了让人工智能和日常运营有更多计算资源，公司如何调整了预期范围？", META[2], "收窄至 660–720 亿美元"),
    ("支出指引下限提高到 700 亿美元时，上限有什么变化？", META[3], "维持 720 亿美元"),
    ("最后三个月的单季资本开支是多少？", META[4], "221.4 亿美元"),
)
NEGATIVES = (
    "Meta 给数据中心实际采购了多少块 GPU？",
    "珊瑚礁白化和海水温度有什么关系？",
)
METHODS = {"bm25": "BM25", "vector": "BGE-M3", "hybrid": "RRF"}
QUESTION = "Meta 全年实际支出是多少亿美元？"
RELEASE = next(item for item in META if item.actual)


def _rates(ranks: list[int | None]) -> list[str]:
    if len(ranks) != len(CASES):
        return ["未完整运行"] * 2
    rates = []
    for k in (1, 3):
        hits = sum(rank is not None and rank <= k for rank in ranks)
        rates.append(f"{hits}/{len(ranks)}（{hits / len(ranks):.1%}）")
    return rates


def _retrieval(library: Library) -> list[str]:
    keys = list(library.documents)
    ranks: dict[str, list[int | None]] = {method: [] for method in METHODS}
    rows = []
    for question, target, fact in CASES:
        result = library.search(question, keys, limit=len(keys))
        cells = [question, f"[{target.period}]({target.url})", fact]
        for method in METHODS:
            if method != "bm25" and not result["embedder"]:
                cells.append("未运行")
                continue
            rank = _position(result, method, target.day, 1)
            ranks[method].append(rank)
            cells.append(str(rank) if rank else "未命中")
        rows.append(_row(*cells))
    return [
        "## 在完整资料库里找证据", "",
        f"每题均检索全部 {len(keys)} 段摘要，不按日期或问题类型预筛。"
        f"每题标注一份目标公告，Hit@K 为目标出现在前 K 名的题数除以 {len(CASES)}。"
        "排名从 1 开始，零分未召回仍计入分母。缺少向量时不以关键词成绩替代。", "",
        "| 方法 | Hit@1 | Hit@3 |", "| --- | --- | --- |",
        *[_row(name, *_rates(ranks[method])) for method, name in METHODS.items()], "",
        _row("问题", "目标公告", "核对要点", *METHODS.values()),
        "| --- | --- | --- | --- | --- | --- |", *rows, "",
        "BM25 依据词项匹配打分，BGE-M3 按向量余弦相似度排序。"
        "RRF 把两份排名中同一条目的 1 / (60 + 名次) 相加，缺席项记零。"
        "各方法共享候选集，单独计算命中率。", "",
    ]


def _returned(result: dict) -> list[str]:
    """只统计本次实际选中方法的结果，不把其他方法的来源混进来。"""
    return [
        result["sources"][str(hit["index"])]["id"]
        for hit in result["scores"][result["method"]]
    ]


def _rejections(library: Library) -> list[str]:
    rows = []
    rejected = 0
    for question in NEGATIVES:
        result = library.search(question, list(library.documents), limit=3)
        declined = result["mode"] == "insufficient"
        rejected += int(declined)
        first = next(iter(_returned(result)), "无")
        rows.append(_row(question, METHODS[result["method"]], first, "是" if declined else "否"))
    return [
        "## 相关材料能否支持回答", "",
        f"两题的答案均不在这五段摘要中，系统实际拒答 **{rejected}/{len(NEGATIVES)}**。"
        "按默认混合检索取前三项，模型不可用时回退到 BM25。"
        "判断依据是原系统的 insufficient 标记，未调整阈值。", "",
        "| 问题 | 实际方法 | 首位公告日期 | 是否拒答 |", "| --- | --- | --- | --- |",
        *rows, "",
    ]


def _cutoffs(library: Library) -> list[str]:
    before = (date.fromisoformat(RELEASE.day) - timedelta(days=1)).isoformat()
    keys = list(reversed(library.documents))
    # 基线没有时间条件，两个回放日应复用完全相同的检索结果。
    baseline = library.search(QUESTION, keys, limit=3)
    rows = []
    for day in (before, RELEASE.day):
        allowed = [key for key in keys if key <= day]
        by_date = library.search(QUESTION, allowed, limit=3)
        guarded = as_of(library, day, QUESTION, "hybrid", 3, "")
        for policy, result in [
            ("全库基线", baseline), ("仅限日期", by_date), ("历史回放", guarded),
        ]:
            returned = _returned(result)
            future = sum(key > day for key in returned)
            if result["mode"] == "insufficient":
                action = "拒答"
            elif returned and returned[0] == RELEASE.day:
                action = f"摘录全年实际支出 {RELEASE.low:g} 亿美元"
            else:
                action = "摘录指引，未答到实际金额"
            rows.append(_row(
                day, policy, METHODS[result["method"]], str(result["total"]),
                returned[0] if returned else "无", str(future), action,
            ))
    return [
        "## 年报公布前后，系统能看到哪些证据", "",
        f"固定问题为“{QUESTION}”"
        f"[全年实际支出公告]({RELEASE.url})于 {RELEASE.day} 公开。"
        "按公告日回放，前一天应拒答，披露当天可以引用年报。", "",
        "| 回放日 | 处理方式 | 实际方法 | 检索前候选数 | 首位公告日期 | 前三名中未来公告数 | 系统行为 |",
        "| --- | --- | --- | --- | --- | --- | --- |", *rows, "",
        "全库基线允许访问未来公告。仅限日期组先去除尚未公开的材料，"
        "但仍可能返回支出指引。历史回放再识别询问实际金额的意图，"
        "如尚无实绩则拒答，否则只检索实绩公告。"
        "首位公告字段记录检索候选，拒答时该候选不会作为答案。", "",
    ]


def evaluate(client: Ollama) -> str:
    """输出可复核的实验记录，所有条件都关闭生成模型。"""
    library = archive(client)
    return "\n".join([
        "# 新闻场景实验 · Meta 全年资本开支", "",
        "语料限定为同一财年五次披露的人工摘要，点击目标公告可核对原始来源。"
        "正例只评价检索排名，负例和回放另行观察系统行为。全程关闭生成模型。", "",
        *_retrieval(library), *_rejections(library), *_cutoffs(library),
        "样本只涉及一家公司的一个财年，题目由摘要人工设计。"
        "指标不代表其他新闻的检索表现，也不衡量生成答案的准确性。", "",
    ])


def main() -> None:
    """写入指定 Markdown 文件，省略路径则打印到终端。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-port", type=int, default=11434, help="本机 Ollama 端口")
    parser.add_argument("--output", type=Path, help="Markdown 输出文件")
    args = parser.parse_args()
    if not 1 <= args.ollama_port <= 65535:
        parser.error("Ollama 端口应在 1 到 65535 之间")
    report = evaluate(_RunClient(args.ollama_port))
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
