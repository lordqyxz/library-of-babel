# 拾页 · Library of Babel

拾页是运行在本机的个人知识工作台。以知识库为基础，用尽可能少的认知成本，持续理解变化、更新认识。新闻、论文和笔记保留出处与版本，读者可以回到原文，核对新旧证据。当前仅支持桌面浏览器，空间用于个人分组，不提供账号权限隔离。

英文名取自博尔赫斯的短篇小说 [*The Library of Babel*](https://exhibits.lib.lehigh.edu/exhibits/show/imaginary-places/20th-century/borges)。

[动态](http://127.0.0.1:8766/#inbox) · [知识库](http://127.0.0.1:8766/#vault) · [物理 AI](http://127.0.0.1:8766/#inbox/physical) · [具身智能](http://127.0.0.1:8766/#inbox/embodied) · [两入口实测](docs/两入口实测.md) · [产品与架构](docs/产品与架构.md) · [作业要求](docs/作业要求.md)

![拾页 · 研究脉络](docs/工作台研究脉络.png)

**试用自动梳理**　[三篇开放论文与启动方法](examples/papers/README.md) · [22 份真实材料盲测](docs/自动脉络盲测.md)

**工程设计**　[Agent 架构图](docs/Agent架构.svg) · [知识底座与问答设计](docs/知识底座与问答.md) · [嵌入式数据库对照](docs/嵌入式数据库评估.md)

## 启动

在 Windows 安装 Python 3.11 或更高版本，在项目根目录打开 PowerShell。首次安装依赖需要联网。项目包含 [预构建页面](lab/workspace_static/index.html)，日常运行无需 Node.js。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.ps1
```

打开 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)，保持终端运行，按 `Ctrl+C` 停止。以后可直接运行 `.\start.ps1`。浏览器收藏和临时资料不会跨端口自动迁移。同一 Windows 用户启动的拾页服务共用已保存的云端凭据，已运行的进程需重启才能同步其他实例的更改。

## 第一次试用

拾页默认打开「动态」。左栏的两个核心入口是「动态」和「知识库」，「关注」是两页共用的筛选条件；切换页面时保留范围，清除筛选后查看全部。更新工程后请重新启动 Python 服务，让接口与预构建页面使用同一版本。

### 从新材料开始

1. 在左栏「添加资料」新建笔记，或批量导入有文本层的 PDF、TXT、Markdown。PDF 每份上限 40 MiB，TXT 和 Markdown 每份上限 10 MiB；每份最多 100 页、15 万字符。扫描件须先做 OCR。入库保留提取文字和页码，原文件由你管理。
2. 在「动态」浏览订阅候选和已入库资料。选择关注后点「更新」读取该关注配置的来源；全部范围的更新使用各关注所选来源的并集。来源失败会提示，其他来源的结果仍保留。
3. 选择「未收录」查看候选，打开原文核实后收录；跳过和恢复作用于指定关注。多关注共用候选时先选择操作范围。同一报道只入库一次。相关来源按明确的链接、标识等线索合并，展开后可分别查看；合并线索不代表实验结果相同。
4. 在知识库按正文、标签、空间或来源检索、编辑、归档和恢复。关注范围内只展示匹配或显式关联的有效资料；清除筛选后可访问全库及归档。要保持明确关联，打开资料并点「关联关注」。选择材料可提问或对照。

### 从关注进入研究判断

左栏可选择「物理 AI」「具身智能」，也可点「关注」旁的加号创建。创建后在「关注设置」配置问题、关键词和订阅；没有来源也能使用已有知识。关注是筛选和判断的归属，同一资料可以属于多个关注。

将鼠标移到关注名称上，或用键盘聚焦该行，可以取消关注。取消后停止在动态中跟踪该方向，原有资料、关联和判断会保留。在「添加关注」中点「重新关注」即可恢复。只想暂时看全部内容时，点「清除关注筛选」。

在动态选择关注后点「研究判断」，或从知识库点「研究判断与关注设置」。这里保留主动复核、模型复核、全文预测、判断历史和添加判断。复核先展示原句、来源和版本；修改草稿后须由读者检查并确认，才写入新判断。主动复核仅检查有限范围，未发现线索不代表旧判断仍成立。模型复核和全文预测的发送范围与限制见[语义复核盲测](docs/语义复核盲测.md)和[全文预测盲测](docs/全文预测盲测.md)。

从动态、知识库或资料详情进入「研究脉络」，以材料为中心查看同源线索、手动关联和已保存判断及其引用。点击判断可核对引用、版本和页码。问答、概念沿革和研究对照也从相应上下文进入。

点「自动梳理」，在当前范围选取 1 至 12 份有日期的资料，选择可用的供应商与模型，设置分期日期。使用云端模型前需确认发送。系统先固定旧判断，再用后期材料检验。点开模型线索可查看关系两端的原句。没有后期资料时只建立基线。模型结果单独保留，不自动改写个人判断或添加人工关联。

默认地址为 `#inbox`，关注筛选可使用 `#inbox/<关注ID>` 或 `#vault/<关注ID>`；`#activity`、旧的 `#topics/<关注ID>` 和 `#space/<关注ID>` 地址仍可打开对应筛选或判断详情。刷新和浏览器前进、后退保留地址中的范围。[经典版](http://127.0.0.1:8766/?classic=1)是兼容入口，共用本机数据，保留新闻核查、预测、回放、日报、临时资料和插件管理。当前没有后台定时订阅。

## 模型与检索

在左下角「设置」中打开「模型与检索」。默认使用混合检索。知识问答里点击摘录下的出处即可核对版本和页码，展开「对照检索排名」可比较三种方法。看到「证据不足」时，列表只提供核查线索，系统会说明缺少的条件。通过检查的摘录仍可能答非所问，涉及数字或版本时请回看原文。

默认无需云端密钥即可使用知识库、BM25 关键词检索和摘录。打开「模型与检索」可选择本机或云端生成模型；选择生成模型后才使用生成回答。使用 Ollama 向量检索时，可先安装并启动 Ollama，准备 `bge-m3`，然后重新扫描。未连接向量模型时可使用 BM25。已运行的 Ollama 默认地址为 `127.0.0.1:11434`；`start.ps1` 检测到已有 `D:\ollama\models` 时会尝试使用该目录在 11435 启动独立服务。可用 `-Models ''` 使用已有的默认服务，或用 `-Models 'E:\ollama\models'` 指定目录；脚本不会自动下载模型。

云端配置支持 OpenAI 和 DeepSeek。在 Windows 的「模型与检索」中，「在此电脑上记住密钥」默认勾选。点「保存并载入」会把密钥和型号放进当前用户的 Windows 凭据管理器，重启服务会自动载入。点「删除已保存的密钥」并确认可以删除它。保存和恢复本身不会调用云端。选中生成模型并应用设置后，手动发起生成会发送相关问题和材料，可能产生费用。请勿把密钥写入源码或提问框。

取消勾选可以只在本次服务中使用密钥，重启后清除临时配置，已保存的配置仍然保留。系统凭据库不可用时可临时载入或使用环境变量。界面清除操作不会修改环境变量。

载入 OpenAI 后，可点「查看可用模型」查询当前项目的型号，选择后点「切换模型」，再选定生成模型并应用设置。使用已保存的配置时，切换型号也会同步保存。型号出现在列表中并不保证所有接口都能调用。这次在模型复核中实际使用了 OpenAI 的 `gpt-6.1-terra`。其他模型的表现需要单独验证。

## 本机数据与开发

服务只监听本机。`.newsroom/knowledge.sqlite3` 保存知识条目、提取文字、关联与版本。`.newsroom/desk.sqlite3` 保存新闻和预测。`.newsroom/topics.sqlite3` 保存专题设置、收录关系、跳过记录、更新状态和研究判断的历次证据。`.newsroom/concepts.sqlite3` 保存概念名称、别名和按版本记录的解读。`.newsroom/runtime.sqlite3` 保存工具及任务记录，`.newsroom/sources.json` 保存最近同步状态。收藏和部分偏好保存在浏览器中。临时资料和临时云端密钥在服务进程内存中。分享项目时请排除 `.newsroom/`、`.venv/` 和个人配置。

从项目根目录运行测试；修改前端后可重新构建预构建页面：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s lab/tests -v
Set-Location frontend
npm ci
npm run build
Set-Location ..
```

前端构建需要 Node.js，输出至 `lab/workspace_static`。读取支持的新闻原文优先使用已安装的 Microsoft Edge；没有 Edge 时可选运行 `.\.venv\Scripts\python.exe -m playwright install chromium`。摘要浏览和资料检索不需要该浏览器。

## 查看与复现实验

历史验收录屏仅保存在本机 `docs/功能验收视频/`，不随 Git 分发。要录制自动梳理的桌面验收，请使用已安装 Microsoft Edge 的电脑，确保系统 `ffmpeg` 和 `ffprobe` 可从命令行运行。首次录制还需在项目的 Python 环境中安装 Playwright 专用的 FFmpeg。

```powershell
python -m playwright install ffmpeg
python tools/check_trace.py --record-dir tmp/trace-demo
```

录制结束后，`tmp/trace-demo/` 中会生成 1440 × 900 和 1280 × 800 两种尺寸的 MP4，保留原有播放时长并压缩重复画面。

- [全文预测盲测](docs/全文预测盲测.md)记录两批论文、每条预测和事后核查。运行 `python tools/check_paper_review.py` 和 `python tools/check_saved_settings.py` 离线检查桌面流程。
- [语义复核盲测](docs/语义复核盲测.md)记录另外 50 篇论文的三次试验。可[逐条查看](docs/语义复核实测.html)原认识、新发现、来源和失败项。运行 `python tools/check_semantic.py` 做离线桌面回归。
- [主动复核盲测](docs/主动复核盲测.md)保留三批 60 篇论文的清单、各次命中和漏报。运行 `python tools/check_review.py` 做离线桌面回归。公开论文的复跑需按文中命令单独下载。
- [两入口实测](docs/两入口实测.md)记录动态、知识库、关注和研究脉络。运行 `python tools/check_minimal.py` 检查导航、收录和部分失败；运行 `python tools/check_stream.py` 以合成材料检查同源聚合、脉络、判断引用与范围隔离。两者均使用隔离数据和模拟订阅。
- 运行 `python tools/check_trace.py` 用隔离库和模拟模型核验自动梳理。运行 `python tools/benchmark_embedded.py` 复查 SQLite 合成型号、版本过滤与中文检索。两者都不读取个人知识库。
- [极简版实测](docs/极简版实测.md)保留上一版界面的对照记录。
- [异构文档实测](docs/异构文档实测.md)核对文件解析、页码、重复内容、预期拒绝和失败后的知识库状态。运行 `python tools/evaluate_documents.py`。
- [检索盲测](docs/检索盲测.md)比较旧版与新版的原始排名、正确摘录、误拒和误报。附三批独立冻结的合成材料、逐题记录和本机重放命令。
- [跨领域自然提问](docs/跨领域自然提问.md)用合成材料检查改写、中英文检索和无答案问题。运行 `python tools/evaluate_transfer.py`，加 `--local` 比较本机 BGE-M3 和混合检索。运行前请先激活项目虚拟环境。

七题检索实验检查相关材料排在第几位，[研究对照实验](docs/研究对照实验.md)检查十组教学材料的证据和条件判断。后者的三轮结果为 9/10、9/10、10/10。同一批材料参与了规则改进，结果仅用于这批样例的回归验证。

以下命令对应历史对照实验与经典版浏览器验收。第一条会更新 `docs/研究对照实验.md`。浏览器验收需要本机已安装 Microsoft Edge。

```powershell
.\.venv\Scripts\python.exe tools/evaluate_compare.py
.\.venv\Scripts\python.exe tools/check_compare.py
.\.venv\Scripts\python.exe tools/check_workspace.py
.\.venv\Scripts\python.exe tools/check_topics.py
.\.venv\Scripts\python.exe tools/check_concepts.py
```

以下三组小样本实验记录历史结果，均未调用生成模型。具身智能题名实验保留等权 RRF 基线。用当前代码重跑新闻和讲义会使用新版混合检索和证据检查。

| 实验 | 可核对的结果 |
| --- | --- |
| [具身智能研究](docs/具身智能检索实验.md) | 7 条英文题名附中文线索，BM25、BGE-M3、RRF 的首位命中数分别为 4、5、5。 |
| [新闻场景](docs/新闻场景实验.md) | 5 次财报披露，比较完整库的检索排序与按日期回看的效果。 |
| [示例讲义](docs/检索对照实验.md) | 12 张知识卡，观察正例的排名和无答案问题。 |

保持本机 Ollama 运行，在项目根目录另开 PowerShell，根据连接方式将 `$port` 设为 `11434` 或 `11435`。命令另存复测结果，不覆盖原实验记录。

```powershell
$python = '.\.venv\Scripts\python.exe'
$port = 11434
& $python -m lab.robot_eval --ollama-port $port --output docs/复测-具身智能.md
& $python -m lab.news_eval --ollama-port $port --output docs/复测-新闻.md
& $python -m lab.evaluate --ollama-port $port --output docs/复测-讲义.md
```

缺少向量模型时只报告实际运行的方法。小样本结果不能外推为所有论文的检索准确率或模型回答的可信度。
