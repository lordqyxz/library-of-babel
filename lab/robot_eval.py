"""用七份机器人研究快讯复现关键词、向量和融合检索实验。"""

import argparse
from pathlib import Path

from .ollama import ModelError, Ollama
from .ranking import rank

# 每行依次为原题、原始记录、依据本机所收摘要写的中文线索、独立提问。
# 每个问题只标注同一行作为目标。链接和问题都不参加候选文本编码。
CASES = (
    (
        "Motion World Models for Robot Control",
        "https://arxiv.org/abs/2612.41448v1",
        "借助语言指令与当前彩色图像预测后续画面，同时估计逐像素运动和相对深度。",
        "只给普通摄像头的画面和一句话，哪篇工作还要估计远近关系？",
    ),
    (
        "Seasoned Place: Benchmarking Spatial Understanding for Seasoned Robots",
        "https://arxiv.org/abs/2612.41439v1",
        "在两个房间按时间记录 180 场活动，考查机器人能否学会使用者的行为怎样改变物品摆放。",
        "想让家务助手记住住户的习惯，哪项评测按先后收集了室内经历？",
    ),
    (
        "RUA-R1: Scaling Reinforcement Learning across Heterogeneous Simulators for Robot-Use Agents",
        "https://arxiv.org/abs/2612.41437v1",
        "跨仿真器开展强化学习，研究外观、动力学和机器人本体不一致时的操控训练。",
        "要研究跨仿真器强化学习，哪项工作改变了训练时的物理条件？",
    ),
    (
        "AWKN-Mark: A Stage-Level Benchmark for Whole-Body Humanoid Loco-Manipulation with Real-to-Sim Validation",
        "https://arxiv.org/abs/2612.41209v1",
        "分阶段评估人形机器人行走、保持平衡和移动物体的长任务，关注仿真排名与真机结果是否一致。",
        "同样是任务失败，怎样看出是走路、站稳还是搬东西的环节出了问题？",
    ),
    (
        "YanLing: Contact-Centric Humanoid Skill Learning from Language and Human Demonstrations",
        "https://arxiv.org/abs/2612.41243v1",
        "利用与运动表面的接触，把人类示范和语言请求转换为人形机器人全身动作，同一示范可适应不同布局。",
        "只教一遍，换了家具的位置还想模仿，人形机器人能借助什么线索？",
    ),
    (
        "When Should Robot-Use Agents Forget?",
        "https://arxiv.org/abs/2612.41181v1",
        "抓取后物理状态改变，比较保留或清空旧对话，观察过期记录对后续操作的影响。",
        "夹爪里的物体已经掉了，智能体还该不该沿用上一轮聊天的说法？",
    ),
    (
        "COLD: Correcting Open-Loop Dexterous Trajectories from Reinforcement Learning with LLMs and Human Feedback",
        "https://arxiv.org/abs/2612.41132v1",
        "仿真中靠强化学习得到的灵巧动作，在真机因接触错位而失败。研究借助大语言模型和人的反馈调整关节轨迹。",
        "策略搬到真正的机器上就抓偏了，哪项研究让人帮忙修正动作？",
    ),
)
METHODS = {"bm25": "BM25", "vector": "BGE-M3", "hybrid": "RRF"}


def evaluate(client: Ollama) -> str:
    """批量嵌入全部候选及问题，向量不可用时只发布 BM25 成绩。"""
    n = len(CASES)
    texts = [title + "\n" + clue for title, _, clue, _ in CASES]
    questions = [case[3] for case in CASES]
    model, _ = client.models()
    vectors = None
    if model:
        try:
            vectors = client.embed(model, texts + questions)
        except ModelError:
            pass
    active = list(METHODS) if vectors else ["bm25"]
    scores = {method: [] for method in active}
    rows, misses = [], []
    for target, question in enumerate(questions):
        results = rank(
            question, texts, limit=n, vectors=vectors[:n] if vectors else None,
            query_vector=vectors[n + target] if vectors else None,
        )
        cells = [question, f"D{target + 1}"]
        for method, name in METHODS.items():
            if method not in active:
                cells.append("未运行")
                continue
            order = [hit["index"] for hit in results[method]]
            pos = order.index(target) + 1 if target in order else None
            scores[method].append(pos)
            cells.append(str(pos) if pos else "未命中")
            if pos != 1:
                outcome = f"首位为 D{order[0] + 1}" if order else "没有返回候选"
                misses.append(f"- D{target + 1} 的问题采用 {name} 时，{outcome}。")
        rows.append("| " + " | ".join(cells) + " |")

    if scores["bm25"][1] is None:
        misses.append(
            "- D2 用“住户的习惯”询问“使用者的行为”，问题与七条候选都没有共同的 BM25 词项。"
        )
    if vectors and scores["vector"][5] == 1 and scores["hybrid"][5] != 1:
        misses.append(
            "- D6 提问中的“物体”只与 D4 的关键词相合。向量检索把旧对话研究排在首位，"
            "但融合给 D4 叠加了关键词名次，反而把目标挤出了首位。"
        )
    metrics = []
    for method, name in METHODS.items():
        rates = []
        for k in (1, 3):
            hits = sum(pos is not None and pos <= k for pos in scores.get(method, []))
            rates.append(f"{hits}/{n}（{hits / n:.1%}）" if method in active else "未运行")
        metrics.append(f"| {name} | {rates[0]} | {rates[1]} |")
    status = (
        f"本次通过本机 Ollama 使用 {model}，嵌入维度为 {len(vectors[0])}。"
        if vectors else "本次未取得本机 BGE-M3 向量，向量检索与融合检索均未运行。"
    )
    return "\n".join([
        "# 物理 AI 与具身智能检索实验", "",
        "当提问用的是日常中文，能否找到对应的英文研究？下表比较三种检索方法。"
        "每条候选由英文题名和中文线索组成。线索依据本机已收录的 arXiv 摘要人工转述，"
        "未复制摘要正文，也未核验论文全文。", "",
        status + "每题对全部七条记录排序，仅用题名和线索检索。每题指定一条目标，"
        "Hit@K 表示目标进入前 K 名的题数占比。未召回也计入分母。", "",
        "| 检索方法 | Hit@1 | Hit@3 |", "| --- | --- | --- |", *metrics, "",
        "## 逐题排名", "",
        "| 中文提问 | 目标 | BM25 | BGE-M3 | RRF |", "| --- | --- | --- | --- | --- |",
        *rows, "", "## 首位未命中的案例", "",
        *(misses or ["本次已运行的方法均把目标排在首位。"]), "",
        "BM25 按相邻汉字和英文词匹配，零分不返回。BGE-M3 以余弦相似度排序。"
        "RRF 对两份完整排名按 1 / (60 + 名次) 求和，未入榜的贡献为零。"
        "若错误候选在两个榜单都靠前，融合也可能保留错误。", "",
        "## 语料与来源", "",
        *[f"- **D{i}** [{title}]({url})。{clue}"
          for i, (title, url, clue, _) in enumerate(CASES, 1)], "",
        "## 范围与复现", "",
        "只有七条预印本记录，中文线索和问题一并编写，缺少独立标注，单一目标也会遗漏其他可能相关的材料。"
        "这里评估的是双语候选中的检索顺序，无法据此推断纯跨语言检索、生成答案或论文结论的可靠性。", "",
        "在项目根目录执行以下命令。脚本不下载内容，不启动模型，不调用生成接口。", "",
        "~~~powershell",
        "python -m lab.robot_eval --ollama-port 11435 --output docs/具身智能检索实验.md",
        "~~~", "",
    ])


def main() -> None:
    """默认显示实验记录，可选输出至 Markdown 文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-port", type=int, default=11435)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.ollama_port <= 65535:
        parser.error("请输入合法的本机端口")
    report = evaluate(Ollama(args.ollama_port))
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
