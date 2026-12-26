"""按报道原文标注研究方向和证据阶段。优先级只用于编辑排序。"""

import re
from collections.abc import Iterator


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


_PHYSICAL = {
    "世界模型": _rx(r"世界(?:基础)?模型|世界模拟器|world[- ](?:foundation[- ])?model(?:s|l?ing)?\b|world simulat(?:ors?|ion)|Genie \d+\b|Cosmos (?:Predict|Transfer)"),
    "自动驾驶": _rx(r"自动驾驶|无人驾驶|无人车|自动泊车|self[- ]driving|autonomous (?:driving|vehicles?|cars?|trucks?)|robotaxis?\b"),
    "物理仿真": _rx(r"物理引擎|物理模拟|可微(?:分)?仿真|物理仿真|仿真(?:平台|引擎|环境)|physics (?:engines?|simulation)|simulators?\b|Isaac (?:Lab|Sim)|MuJoCo|虚拟试车|rigid[- ]body dynamics"),
    "仿真迁移": _rx(r"仿真到现[实场]|仿真迁移|域随机化|sim[- ]?(?:2|to)[- ]?real|domain randomi[sz]ation"),
    "空间智能": _rx(r"空间智能|三维场景重建|(?<![a-z])spatial intelligence|3D scene reconstruction|\bSLAM\b"),
    "数字孪生": _rx(r"数字孪生|digital twins?\b"),
    "物理 AI": _rx(r"物理\s*(?:AI|人工智能)|physical[- ]AI\b|physics[- ]informed neural"),
}
_EMBODIED = {
    "VLA": _rx(r"(?<![a-z])(?:open)?VLA(?:s|\d+)?(?![a-z])|视觉[、·—\s-]*语言[、·—\s-]*(?:动作|行动)|vision[-– ]language[-– ]action"),
    "灵巧操作": _rx(r"灵巧(?:手|操作|抓取)|双臂协同|dexterous (?:hands?|manipulation|grasping)|bimanual manipulation|object manipulation|robotic grasping"),
    "机械臂": _rx(r"机械臂|机械手|机器人手臂|robot(?:ic)? arms?|robotic manipulators?|双臂机器人"),
    "人形机器人": _rx(r"人形机器人|类人机器人|humanoids?\b"),
    "机器人学习": _rx(r"机器人(?:学习|基础模型|策略)|robot(?:ics?)? (?:learning|foundation models?|polic(?:y|ies))"),
    "运动控制": _rx(r"运动控制|全身控制|运动规划|步态控制|双足机器人|机器狗|四足机器人|whole[- ]body control|motion (?:planning|control)|legged robots?|quadruped"),
    "触觉感知": _rx(r"触觉(?:传感|反馈|感知)|tactile (?:sensing|feedback|sensor)"),
    "具身智能": _rx(r"具身(?:智能|模型|大脑)|embodied (?:intelligence|AI|agents?)"),
}
_ROBOT = _rx(r"(?<!聊天)(?<!对话)(?<!客服)(?<!软件)(?<!交易)机器人|(?<![a-z])robot(?:s|ic|ics)?\b")
_FRONTIER = {
    "强化学习": _rx(r"强化学习|reinforcement learning|\bRLHF\b"),
    "模仿学习": _rx(r"模仿学习|行为克隆|imitation learning|behavio[u]?r cloning"),
    "智能体": _rx(r"智能体|代理式\s*AI|agentic\b|(?:AI|autonomous|coding|language model)[- ]agents?\b|multi[- ]agent"),
    "多模态": _rx(r"多模态|multimodal|视觉语言模型|vision[- ]language models?"),
    "基础模型": _rx(
        r"大模型|大语言模型|语言模型|基础模型|扩散模型|推理模型|开源模型|AI\s*模型|"
        r"(?:language|foundation|diffusion|generative|AI|reasoning) models?|\bLLMs?\b|"
        r"(?:OpenAI|DeepMind|Anthropic|DeepSeek|通义千问).{0,28}(?:模型|models?\b)|"
        r"(?:GPT|Gemini|Qwen|Llama|Gemma)[‑– -]?\d|Claude (?:Opus|Sonnet|Haiku|\d)|DeepSeek[- ]?[VR]\d"
    ),
    "模型训练": _rx(r"模型训练|预训练|后训练|模型微调|分布式训练|混合专家|pre[- ]?training|post[- ]training|fine[- ]tuning|mixture of experts|training (?:clusters?|pipeline)|neural networks?|神经网络"),
    "推理优化": _rx(r"推理(?:优化|加速|引擎|成本|吞吐)|投机解码|模型量化|长上下文|inference (?:engine|speed|cost|optim|accelerat|throughput)|speculative decoding|model quanti[sz]ation|long[- ]context"),
    "模型评测": _rx(r"(?:AI|模型|智能体)\s*(?:基准|评测|评估)|(?:AI|model|agent) (?:evaluation|benchmark|risk bench)|SWE[- ]bench|MMLU\b"),
    "AI 基础设施": _rx(r"AI\s*(?:算力|芯片|加速器|基础设施|数据中心|集群)|智算中心|算力集群|推理芯片|GPU\s*集群|(?:AI|inference|training) (?:chips?|accelerators?|infrastructure|data cent(?:er|re)s?|factories)|GPU clusters?"),
}
_NOISE = _rx(
    r"优惠券|领券|促销|历史低价|限时(?:抢|特价|免费)|到手价|直降|立减|元起售|国补|今日特惠|"
    r"股价|涨停|跌停|概念股|股票代码|净利润|季度营收|每股收益|财报|指数涨|股市|"
    r"\b(?:coupon|black friday|best deals?|discount|sponsored|buy now|stock price|earnings report)\b|"
    r"\d+\s*%\s*off\b|(?:shares|stocks?) (?:climb|jump|rise|fall|surge|drop|rally)"
)
_CONSUMER = _rx(r"扫地机器人|扫拖机器人|手机|智能手表|耳机|电视机|车机|座舱|数字钥匙|CarPlay|(?<![a-z])OTA(?![a-z])|robot vacuum|smartphone|smartwatch|earbuds")
_TECH = _rx(r"论文|开源|基准测试|训练方法|实测|评测集|新架构|research paper|benchmark|open[- ]sourc|architecture")


def _matches(rules: dict[str, re.Pattern], text: str) -> list[str]:
    return [name for name, pattern in rules.items() if pattern.search(text)]


def _classify(text: str) -> tuple[str, list[str]]:
    embodied = _matches(_EMBODIED, text)
    physical = _matches(_PHYSICAL, text)
    front = _matches(_FRONTIER, text)
    if embodied:
        return "具身智能", embodied + physical + front
    if physical:
        return "物理 AI", physical + front
    if _ROBOT.search(text):
        return "具身智能", ["机器人"] + front
    if front:
        return "AI 前沿", front
    return "其他", []


# 先识别语气，再按同一分句中的动作和环境决定阶段。保留原文供逐条核对。
_SPLIT = _rx(
    r"[。；;！!\n]+|(?<=\.)\s+|(?<=[?？])\s*|[，,]\s*(?=但|尚|未|仅|已|将|计划|"
    r"预计|目前|而|but\b|however\b|while\b|not\b|and (?:has|will|plans)\b)"
)
_UNCERTAIN = _rx(
    r"[?？]|尚无|未|没有|并非|否认|缺乏|无证据|无真机|不曾|未获证实|暂缺|"
    r"(?<![模虚])拟[于在将部完发推]|计划|打算|将于|将会|即将|或将|将[在向用部发推]|预计|有望|希望|"
    r"未来|目标是|准备|力争|传闻|据传|待验证|能否|暂不|尚待|不代表|"
    r"\b(?:will|would|could|may|might|not|no|never|without|yet to|rumou?red|"
    r"plans?|planned|planning|aims?|expected|hopes?|intends?|upcoming|proposed deployment|"
    r"set to|preparing to|scheduled|next year|next month|unreleased|enabling|"
    r"can be|increasingly|typically|to be deployed|to be tested)\b|n['’]t\b"
)
_SIM = _rx(r"仿真|模拟器|模拟环境|虚拟环境|模拟世界|simulat(?:ion|or|ed)|virtual environment|MuJoCo|Isaac (?:Sim|Lab)")
_TEST = _rx(
    r"完成|取得|达到|成功率.{0,5}\d|通过(?:了)?(?:仿真|真机|测试|验证)|展示了|"
    r"(?:验证|测试|试验|实测|评估|演示)(?:了|成功|通过|结果|显示)|"
    r"(?:已|进行了?|在|仅在|于).{0,24}(?:验证|测试|试验|实测|评估|演示)|"
    r"实机演示|真机演示|真机实测|实车路测|tested|evaluat(?:ed|es)|validated|"
    r"demonstrat(?:ed|es)|completed|achieved|\d+\s*(?:%|trials?)"
)
_REAL = _rx(r"真机|实机|实车|实物机器人|实体机器人|真实(?:的)?(?:机械臂|机器人|硬件|设备|场地|车辆|环境)|real[- ]world (?:trials?|robots?|hardware|tests?|experiments?|environments?)|real (?:robots?|hardware|vehicles?|robotic arms?)|physical (?:robots?|hardware)|on hardware")
_NOT_FIELD = _rx(r"数据集|部署测试|测试部署|部署条件|为部署|test deployment|pilot deployment|datasets?|deployment test|synthetic data")
_DEPLOY = _rx(
    r"已(?:经)?[^，,。]{0,28}(?:部署|上线运行|上岗|投入运营|投入使用|投入生产|投运)|"
    r"正式(?:投入运营|上线运行|投入使用|投运|上岗|商用)|完成(?:了)?(?:首批|规模化)?部署|部署完毕|"
    r"投入实际使用|开始商业运营|已连续运行|"
    r"\b(?:has|have|was|were|is|are|now|already|successfully) (?:been |now |already )*deployed\b|"
    r"\bdeployed (?:at|in|across|to|on|[0-9])\b|entered (?:commercial )?service|"
    r"now (?:in production|operational|operating)|in commercial operation"
)
_PAPER = _rx(r"(?:发表|发布|公开|刊登|推出).{0,14}(?:论文|预印本)|论文.{0,12}(?:发表|发布|公开|提出|发表于)|预印本上线|发表于|in (?:this|our) paper|new (?:research )?paper|paper (?:presents|introduces|proposes)|published (?:a |our )?(?:study|paper)|preprint (?:is|was) (?:published|posted)")
_RELEASE = _rx(
    r"发布(?:了|首个|新)?|推出|开源了|(?:正式|团队|首次)开源|开放权重|正式上线|上线了|公开了|"
    r"(?<![a-z])(?:releases|released|releasing|launched|launches|introducing|introduces|"
    r"introduced|open[- ]sourc(?:ed|es|ing)|now available|unveils?)(?![a-z])"
)
_MODEL = _rx(r"模型|权重|models?\b|weights\b|GPT[‑ -]?\d|Claude|Gemini|Genie \d|Qwen|Llama|DeepSeek|(?<![a-z])VLA(?![a-z])")
_NOT_RELEASE = _rx(r"模型(?:授权|使用|评估报告|许可)|发布会|开源协议|license|licensing|model (?:policy|access)|press release")
_INDUSTRY = _rx(r"融资|收购|并购|签约|达成合作|签署|成立公司|完成交付|投资建设|限制.{0,22}(?:访问|使用|爬取|获取)|funding round|raises? \$|raised \$|acqui(?:res|red|sition)|partnership|partner(?:s|ed) with")
_RESOURCE = _rx(r"数据集|评测集|基准测试|评测基准|benchmark|datasets?\b|\bbench\b")
_ARXIV = _rx(r"https?://(?:www\.|export\.)?arxiv\.org/abs/\d{4}\.\d{4,5}(?:v\d+)?/?")


def _stage(clause: str) -> str | None:
    if _UNCERTAIN.search(clause):
        return None
    simulated = _SIM.search(clause)
    tested = _TEST.search(clause)
    if simulated and tested and not _REAL.search(clause):
        return "仿真验证"
    if not simulated and _DEPLOY.search(clause) and not _NOT_FIELD.search(clause):
        return "实际部署"
    if not simulated and tested and _REAL.search(clause) and not _NOT_FIELD.search(clause):
        return "真机演示"
    if _PAPER.search(clause):
        return "论文发布"
    if _RELEASE.search(clause) and not _NOT_RELEASE.search(clause):
        if _RESOURCE.search(clause):
            return "评测与数据"
        if _MODEL.search(clause):
            return "模型发布"
    if _INDUSTRY.search(clause):
        return "行业动态"
    return None


_STAGES = {
    "实际部署": (30, "核对部署地点、连续运行时长及人工接管记录，区分试点与常态运行。"),
    "真机演示": (26, "核对硬件型号、遥操作比例、重复试验次数及失败样本。"),
    "仿真验证": (22, "核对仿真参数和任务覆盖范围，查找同一任务的真机复测结果。"),
    "论文发布": (20, "核对论文原文、对照基线和消融实验，查看是否有独立复现。"),
    "模型发布": (18, "核对模型卡、权重或接口的开放范围，以及同条件下的评测结果。"),
    "评测与数据": (17, "核对数据来源、训练集重叠情况、测试协议和评测脚本。"),
    "行业动态": (7, "核对当事方公告、资金或合作范围，以及可验证的技术里程碑。"),
    "待核实": (0, "查找原始公告或实验记录，确认已完成的工作和仍处计划中的目标。"),
}
_PENDING_CHECKS = {
    "世界模型": "核对预测时长、物理一致性指标，以及生成场景能否提升真实任务表现。",
    "自动驾驶": "查找道路类型、行驶里程、接管次数和是否配备安全员的记录。",
    "仿真迁移": "核对仿真与实物是否使用同一任务、同一策略和同一成功标准。",
    "VLA": "核对所用本体、未见过的指令与物体，以及闭环任务成功率。",
    "灵巧操作": "查看抓取对象、动作重复次数和失败视频，确认是否依赖遥操作。",
    "人形机器人": "核对演示是否连续拍摄、动作是否自主执行，以及是否有外部支撑。",
    "智能体": "核对工具权限、任务完成率、人工干预次数及每次任务的成本。",
    "AI 基础设施": "核对设备是否已交付上线，并比较同一负载下的吞吐、功耗与成本。",
    "推理优化": "核对硬件、批量大小与上下文长度，比较相同精度下的延迟和吞吐。",
    "强化学习": "核对奖励定义、训练预算、随机种子和独立测试任务上的表现。",
    "基础模型": "查找原始模型卡、可用版本、评测数据和对照模型的运行条件。",
}


def _claims(title: str, summary: str, preprint: bool) -> Iterator[tuple[str, str]]:
    for text in (summary, title):
        for clause in _SPLIT.split(text):
            clause = clause.strip()
            stage = _stage(clause)
            if stage and len(clause) <= 180:
                yield stage, clause
    # 只有指向具体预印本的摘要页才佐证发布，引用该页的原始题名。
    if preprint and title:
        yield "论文发布", title[:150]


def analyze(article: dict) -> dict:
    """返回单篇报道的领域、最多四个标签、可回查的证据和编辑排序分。"""
    title = (article.get("title") or "").strip()
    summary = (article.get("summary") or "").strip()
    text = f"{title}\n{summary}"
    field, tags = _classify(title)
    wider, all_tags = _classify(text)
    if field == "其他" or (field == "AI 前沿" and wider != field and all_tags[:1] != ["机器人"]):
        field, tags = wider, all_tags
    tags = list(dict.fromkeys(tags + all_tags))[:4]
    if field == "其他" or _NOISE.search(title) or (_CONSUMER.search(title) and not _TECH.search(text)):
        return {
            "field": "其他", "tags": [], "stage": "待核实", "evidence": "",
            "check": "请核对原文是否有与研究方向直接相关的技术进展。", "score": 0,
        }
    preprint = bool(_ARXIV.fullmatch(article.get("url") or ""))
    stage, evidence = max(
        _claims(title, summary, preprint), key=lambda pair: _STAGES[pair[0]][0],
        default=("待核实", ""),
    )
    bonus, check = _STAGES[stage]
    if stage == "论文发布" and preprint:
        check = "来源为 arXiv 预印本，请另查同行评审状态、对照基线与复现结果。"
    if stage == "待核实":
        if field in ("物理 AI", "具身智能"):
            check = "查找实际任务、测试环境和原始视频，确认属于仿真、真机试验还是正式运行。"
        check = _PENDING_CHECKS.get(tags[0], check)
    base = 55 if field != "AI 前沿" else 45
    return {
        "field": field, "tags": tags, "stage": stage, "evidence": evidence,
        "check": check, "score": base + bonus + 2 * (len(tags) - 1),
    }
