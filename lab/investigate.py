"""受限的单事件核查流程。浏览器目标由订阅库决定，网页不拥有工具权限。"""

from threading import Lock
from .library import Library
from .ollama import Ollama
from .reader import allowed, read_article

_BROWSER = Lock()


def investigate(event: dict, engine: Ollama, query: str, method: str) -> dict:
    """选择当前来源，读取可见段落，按问题排序，在首个可用来源或两次尝试后停止。"""
    if not isinstance(query, str) or len(query.strip()) > 400:
        raise ValueError("核查问题最多 400 字。")
    if method not in ("bm25", "hybrid", "vector"):
        raise ValueError("请选择有效检索方式。")
    options = [a for a in event["articles"] if allowed(a)]
    if not options:
        raise ValueError("没有可自动读取的订阅原文，请通过来源链接自行核对。")
    if not _BROWSER.acquire(blocking=False):
        raise ValueError("已有核查在进行，请稍候再试。")
    log = [f"候选来源 {len(options)} 个，优先原始发布方，最多尝试 2 个"]
    try:
        for article in options[:2]:
            try:
                page = read_article(article)
                break
            except ValueError as exc:
                log.append(f"{article['source']} · {exc}")
        else:
            return {"ok": False, "log": log+["已停止，仍可使用原摘要。"]}
    finally:
        _BROWSER.release()
    is_preprint = article["feed"] == "arxiv_ro"
    kind = "论文摘要页" if is_preprint else "原文页"
    log.append(f"通过独立浏览器读取{kind} · {page['chars']} 字符")
    index = Library(engine)
    index.documents.clear()
    key = index.add(article["title"], [(1, page["text"])])
    question = query.strip() or (
        "实验结果 真机测试 对照基线 任务 成功率 失败 部署 局限"
        if article["lang"] == "zh" else
        "experimental results real robot evaluation hardware tasks baseline success rate limitations"
    )
    result = index.search(question, [key], method, 3)
    matches = result["scores"][result["method"]]
    paragraphs = [
        {"number": result["sources"][str(match["index"])]["number"],
         "score": match["score"], "text": result["sources"][str(match["index"])]["text"]}
        for match in matches
    ]
    log.extend(result["warnings"])
    log.append(f"分为 {result['total']} 个片段，按 {result['method'].upper()} 排序")
    log.append("核查结束。相似度只反映相关性，不能证明实验结论。" if paragraphs
               else "未找到对应的证据片段，停止核查。")
    return {"ok": True, "log": log, "url": article["url"], "source": article["source"],
            "kind": kind, "query": question, "paragraphs": paragraphs}
