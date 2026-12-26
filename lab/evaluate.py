"""对内置知识卡运行固定的检索对照实验，输出 Markdown。"""

import argparse
from functools import lru_cache
from pathlib import Path

from .library import Library
from .ollama import Ollama

# 每题只标注一张卡。运行时用资料名解析 ID，不依赖 NOTES 的排列顺序。
CASES = [
    ("关键词", "RAG 怎样利用昨天刚发布、训练时还没有的资料？", "检索增强生成", 1),
    ("改写", "一句话被截成两半，怎样让后半句还能看到前面的限定条件？", "检索增强生成", 2),
    ("关键词", "BM25 里，一个词出现十次就能得到十倍分数吗？", "信息检索方法", 1),
    ("改写", "两句话几乎没有相同的字，怎样判断它们讲的是不是一回事？", "信息检索方法", 2),
    ("关键词", "RRF 中某条结果只上了一张榜，另一张榜贡献多少分？", "信息检索方法", 3),
    ("改写", "每走一步花费都一样，哪种逐层探索的方法能找到步数最少的路线？", "搜索与机器学习", 1),
    ("关键词", "A* 的启发值全部设成零后，靠什么决定先走哪一步？", "搜索与机器学习", 2),
    ("改写", "模型做练习题几乎全对，一换新题就错很多，该怎样改善？", "搜索与机器学习", 4),
]
NEGATIVES = ["木星最大的卫星叫什么名字？", "最早提出 BM25 的研究者叫什么名字？"]
METHODS = {"bm25": "BM25", "vector": "向量检索", "hybrid": "混合检索"}
LIMIT = 8


class _RunClient(Ollama):
    @lru_cache(maxsize=1)
    def models(self) -> tuple[str | None, list[str]]:
        """一次实验只探测一次本地模型，服务离线时也只等一次超时。"""
        return super().models()


def _position(result: dict, method: str, key: str, page: int) -> int | None:
    """按资料 ID 和页码同时匹配，未进入返回列表时保留空值。"""
    for position, hit in enumerate(result["scores"][method], 1):
        source = result["sources"][str(hit["index"])]
        if (source["id"], source["page"]) == (key, page):
            return position
    return None


def _metrics(ranks: list[int | None]) -> list[str]:
    if len(ranks) != len(CASES):
        return ["未完整运行", "未完整运行"]
    cells = []
    for k in (1, 3):
        count = sum(r is not None and r <= k for r in ranks)
        cells.append(f"{count}/{len(ranks)}（{count / len(ranks):.1%}）")
    return cells


def _row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |"


def evaluate(client: Ollama) -> str:
    """使用独立的示例资料库，不加载用户文件，也不调用生成模型。"""
    library = Library(client)
    keys = list(library.documents)
    ids = {doc.name: key for key, doc in library.documents.items()}
    total = sum(len(doc.parts) for doc in library.documents.values())
    ranks: dict[str, list[int | None]] = {method: [] for method in METHODS}
    details = []
    for kind, question, name, page in CASES:
        result = library.search(question, keys, limit=LIMIT)
        cells = [kind, question, f"{name} · 第 {page} 卡"]
        for method in METHODS:
            if method != "bm25" and not result["embedder"]:
                cells.append("未运行")
                continue
            position = _position(result, method, ids[name], page)
            ranks[method].append(position)
            cells.append(str(position) if position else f"前 {LIMIT} 未命中")
        details.append(_row(*cells))

    lines = [
        "# 示例知识卡检索对照实验",
        "",
        f"本次检索范围为 {len(keys)} 份示例讲义、{total} 张知识卡。"
        f"{len(CASES)} 道正例各指定一张目标卡，按资料 ID 和卡号匹配。"
        "Hit@K 表示前 K 项中出现目标卡的问题占比。实验衡量检索命中情况，不评价生成答案。",
        "",
        "| 方法 | Hit@1 | Hit@3 |",
        "| --- | --- | --- |",
        *[_row(name, *_metrics(ranks[method])) for method, name in METHODS.items()],
        "",
        "## 每道正例的目标卡名次",
        "",
        f"名次从 1 开始，最多查看前 {LIMIT} 项。未命中也计入分母。"
        "当本地 BGE-M3 不可用或嵌入失败时，相关方法标为未运行，缺题时不汇总命中率。",
        "",
        _row("类型", "问题", "目标", *METHODS.values()),
        "| --- | --- | --- | --- | --- | --- |",
        *details,
        "",
        "## 超出资料范围的问题",
        "",
        "以下问题不计入命中率。按默认设置取前三项，记录系统实际使用的方法和证据判断。"
        "包含相同关键词的负例可用于检查系统是否误把相关材料当作充分证据。",
        "",
        "| 问题 | 实际方法 | 标为证据不足（insufficient） |",
        "| --- | --- | --- |",
    ]
    for question in NEGATIVES:
        result = library.search(question, keys, limit=3)
        flag = "是" if result["mode"] == "insufficient" else "否"
        lines.append(_row(question, METHODS[result["method"]], flag))
    return "\n".join(lines) + "\n"


def main() -> None:
    """把实验结果写入指定文件，默认打印到终端。"""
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
