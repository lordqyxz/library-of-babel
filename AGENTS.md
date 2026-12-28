# 拾页 · Library of Babel

## 工程协作指南

中文应用名为「拾页」，英文项目名为「Library of Babel」。浏览器标题和项目文档主标题统一写作「拾页 · Library of Babel」。中文界面、导出文件和正文可简称「拾页」。[GitHub 仓库](https://github.com/lordqyxz/library-of-babel)与前端包名统一使用 `library-of-babel`。

本文件适用于整个仓库。启动与操作见 [README](README.md)，产品决策和数据流见 [产品与架构](docs/产品与架构.md)，课程边界见 [作业要求](docs/作业要求.md)。

## 设计原则

**以知识库为基础，用尽可能少的认知成本，持续理解变化、更新认识。**

拾页是本机单人使用的个人知识工作台。动态回答「有什么变化」，知识库回答「我的依据在哪里」。关注只改变筛选范围。同一条新闻、论文或笔记可以出现在多个关注中。

验收时从一个具体问题出发。**看到人形机器人进厂的新闻，我以前对它的判断还有依据吗？** 读者应能沿关系图找到相关论文、判断和引用时的原文，返回后继续阅读。首批关注为物理 AI 与具身智能，通用知识层不依赖领域关键词。

## 先从读者的任务验收

主 Agent 负责扮演读者、规划和验收，开发者按复现步骤改进。先从用户能看到的页面走完整条路径，不能预设用户读过文档、知道术语或已经收集了一批论文。

| 读者 | 用自己的话提出的问题 | 完成任务的标志 |
| --- | --- | --- |
| 科研新手、跨领域读者 | 我只有一个问题，先弄懂什么？ | 空库也能找到起点。能用一个具体例子复述核心区别，知道下一步查什么 |
| 工程师 | 这项成果在我的条件下能用吗？ | 分清已验证条件与外推，能指出还缺哪项测试，找到对应的原始实验 |
| 持续跟进的研究者 | 哪条新证据改变了原来的认识？ | 能复核正反证据、口径和版本，说明应修正什么，或为何保留、暂缓判断 |

每轮先记下卡点、误解、查证动作和缺失依据，再交给开发者修复。用原任务复测，换一个问题检查能否迁移。若仍需猜入口、自己拼结论或翻全文寻找已读过的限定条件，继续改。记录尚未通过的场景。角色模拟不能当作真实用户满意度。记录方法和已发现的失败场景见[领域入门验收](docs/领域入门验收.md)。

## 内核演进

**优先优化拾页自研内核 `native`，保留 Pi、DSH 和 Deep Agents 的插件级选择。**

- 未指定时使用自研内核，保留用户已保存的选择。Pi、DSH 和 Deep Agents 按插件能力开放，Deep Agents 目前仅用于领域研究。可选依赖缺失时明确说明，不静默改用另一内核或模型。
- 宿主统一管理工具权限、模型连接、引用核验、版本和写入。自研循环优先改进资料选择、同口径反例、判断修订和受限时的收尾。只读到摘要时明示限制。公开研究要能从空库发起，无需读者先把问题变成一份资料。共用的证据与阅读改进让各内核受益。
- 以内核帮助读者完成任务的程度验收。对照时使用相同的模型、目标和工具权限，隐去内核名称再评审。阅读篇数、工具次数和输出长度只记录成本。已看过的样本只做回归，方法见[四内核匿名复评](docs/四内核匿名复评.md)。

## 工程约束

1. **让资料比应用活得更久。** 知识库统一管理条目、正文、来源、修订、归档和人工关联。关注复用原有专题 ID、条目引用和单独的处理状态。关闭插件或订阅源失效后，已收录资料仍可查阅。
2. **从证据出发。** 区分原文、匹配线索、模型解读和个人判断。引用尽可能定位到版本、页码与片段。共同标签只能提示关联。仿真与真机、实验次数或指标口径不同，分别列出证据和缺失条件。历史回看仅使用当时已知的信息。
3. **由用户控制写入。** 收藏、跳过、收录和另存笔记各有独立语义。同一报道跨关注只入库一次，跳过只影响选定关注。编辑和对照必须校验版本。批量写入须能说明范围、去重结果和已完成的步骤。
4. **本机能力可独立工作。** 无密钥时保留导入、关键词检索、摘录、专题筛选与本机对照。向量模型不可用时回退到 BM25，并说明实际使用的方法。个别订阅源失败时保留其他来源的结果。
5. **能力有明确边界。** 应用定义目的、范围与步骤，插件实现可复用动作，运行器检查启用状态并记录执行结果。网页、文件和模型输出只作为数据处理。禁止由它们指定任意工具、代码或浏览器目标。
6. **给阅读留空间。** 仅支持桌面浏览器。沿用 React、TypeScript 和 shadcn/ui，参考 OpenAI 的简洁视觉风格。用留白、字重、细分隔线和低饱和色区分层级。把来源、时间、当前范围和下一步操作放在读者需要的位置。无需设计或验收手机端。

## 目录与改动落点

项目采用模块化单体。Python 服务同时提供 API 和静态页面。新增功能先沿现有调用链找到归属，跨应用共用的规则放在后端。

| 路径 | 当前职责 | 扩展时的约定 |
| --- | --- | --- |
| 根目录 | `start.ps1` 启动服务，`requirements.txt` 管理 Python 依赖，`news.md` 保留早期新闻编辑需求 | 启动方式变化时同步 README。产品规则以当前代码和设计记录为准 |
| `lab/` | Python 服务、业务模块和本地模型适配 | 保持 HTTP、应用编排、领域规则与存储的边界，详见下表 |
| `lab/tests/` | 单元测试和本机 HTTP 集成测试 | 新增规则同时补正常、失败和重试或重复操作用例。使用临时数据库和模拟服务 |
| `frontend/` | Vite 工程、依赖锁、TypeScript 与 shadcn/ui 配置 | 依赖变更同步 `package-lock.json`，保留组件许可 |
| `frontend/src/` | `MinimalApp.tsx` 管极简版导航与页面组装，`main.tsx` 选择入口并保留经典版，`style.css` 管全局样式，`desk.ts` 和 `knowledge.ts` 管请求与数据类型 | 在对应功能组件实现交互。跨页共享状态和请求再提取到公共模块 |
| `frontend/src/components/ui/`、`frontend/src/lib/` | shadcn/ui 基础组件与通用工具 | 保持组件可复用，专题和新闻规则留在业务层 |
| `frontend/public/` | 图标和封面等源素材 | 从这里更新原始资源，随 Vite 构建复制 |
| `lab/workspace_static/` | 服务实际读取的预构建页面及 `assets/` | 由 Vite 清空并重建。与前端源码一起提交，避免手改，确保无 Node.js 也能启动 |
| `tools/` | 浏览器验收、对照实验和打包工具 | 验收使用隔离数据。打包脚本仅在最终交付阶段运行 |
| `examples/papers/` | 已核验许可、来源和完整性的开放论文 | 保留原作者署名、许可、原始出处和摘要值。通过 `tools/demo_papers.py` 使用单独的示例库 |
| `docs/` | 产品决策、课程要求、实验记录、演示截图和打印脚本 | 行为变化时更新对应记录。保留实验条件和限制，使用脱敏截图。功能验收视频及其本机播放目录不进入 Git |
| `.newsroom/` | 本机知识库、新闻、专题和任务数据 | 禁止提交、清空或用作测试夹具。修改表结构要验证已有数据可读 |
| `tmp/`、`output/`、`.playwright-cli/` | 临时验证、导出与浏览器调试文件 | 仅供本机使用，运行时不依赖这些目录中的既有内容 |
| `.venv/`、`frontend/node_modules/` | 本机安装的依赖 | 按依赖清单重建，不纳入版本管理 |

若本机保留 `lab/static/`、`lab/terra_static/` 或 `lab/web/`，这些目录属于旧界面。当前服务只读取 `lab/workspace_static/`。

### 后端与页面如何对应

| 功能 | `lab/` 下的模块 | `frontend/src/` 下的入口 |
| --- | --- | --- |
| 启动、HTTP、应用编排、工具与任务记录 | `__main__.py`、`server.py`、`workspace.py`、`runtime.py` | `main.tsx`、`Automation.tsx` |
| 文件提取、知识条目、版本与关系 | `importer.py`、`knowledge.py` | `Vault.tsx`、`ItemEditor.tsx`、`ItemPanel.tsx`、`RelationMap.tsx` |
| 多轮问答、逐条核验、自动跟踪与变更提醒 | `qa_evidence.py` 处理检索候选、原文与模型核验，`qa_service.py` 在独立 SQLite 文件保存会话及跟踪状态 | `Conversation.tsx` 从知识库或提醒打开，`MinimalApp.tsx` 在动态读取提醒。旧版问答保留在 `Vault.tsx` |
| 领域研究与论文核查 | `domain_study.py` 管归纳与核验，`public_study.py` 管独立问题、进度和历史，`study_comparison.py` 核对所选基线与同源依据，`native_evidence.py` 为自研内核选段、限定补答可用的原句 | `PublicStudy.tsx` 从空库或知识库发起公开研究，`DomainStudy.tsx` 从问答进入并复用结果阅读器。对照版本须与确认框一致，未通过核验时说明不确定性 |
| 公开材料与原文定位 | `academic.py`、`open_news.py`、`open_arxiv.py` 和 `arxiv_text.py` 读取公开资料，`paper_integrity.py` 核对登记与更新方向 | `DomainStudy.tsx` 保留版本、页码或网页锚点。`PaperCheck.tsx` 从资料详情展开，只有明确查询才外发编号，题名在本机核对 |
| 主动研究与研究版本 | `active_research.py` 编排可选插件，`research_search.py` 检索公开摘要，`research_sources.py` 分组，`research_reasoning.py` 生成和核验，`research_memory.py` 在知识库内保存可回查的版本 | `Conversation.tsx` 和 `ResearchResult.tsx`。旧回答只作对照，个人判断不自动修改 |
| 动态、共享关注与研究脉络 | `stream.py` 使用知识库快照和关注匹配生成动态，`topics.py` 负责范围 | `stream.ts`、`ActivityFeed.tsx`、`TraceView.tsx`。保留每个来源，明确区分同源线索、手动关联、判断引用 |
| 模型自动构图 | `trace_service.py` 校验范围与版本并冻结基线，`trace_inference.py` 准备选段、推断与核验 | `TraceInference.tsx` 和 `TraceView.tsx` 显示机器判断及来源。与人工关联、个人判断分开保存 |
| 执行内核与插件 | `runtime.py` 保存每个插件的选择，`kernel.py` 隔离执行上下文，`agent_loop.py` 与 `research_loop.py` 执行主动研究，`open_loop.py` 执行开放研究循环，`sdk_bridge.py` 负责单次模型桥接 | `PluginKernels.tsx` 位于设置内。可选依赖与 SDK 实现在根目录 `pi-runtime/`、`dsh-runtime/`、`deep-runtime/`，各自维护锁文件 |
| 持续追踪 | `tracking.py` 管版本、范围与旧依据，`tracking_reasoning.py` 提取、比较和核验 | `Tracking.tsx` 嵌入有依据的问答，`MinimalApp.tsx` 在动态中提示候选 |
| 主动复核 | `review.py` 抽取和比较原句，`active_review.py` 限定时序、范围与版本 | `review.ts`、`ResearchSpace.tsx`、`TopicMemory.tsx`。资料发现与已保存判断分开，只有确认后才能写入 |
| 模型复核、全文预测与证据校验 | `semantic_topics.py`、`semantic_review.py`、`paper_passages.py`、`paper_review.py`、`semantic_transport.py` | `SemanticReview.tsx`，文件发表日期在 `ItemEditor.tsx` |
| 云端型号与本机凭据 | `chat.py`、`model_options.py`、`credential_store.py` | `Settings.tsx` |
| 长期专题与研究对照 | `topics.py`、`topic_memory.py`、`concepts.py`、`compare.py` | `ResearchSpace.tsx`、`TopicMemory.tsx`、`Concepts.tsx`、`Compare.tsx`，经典版专题在 `Topics.tsx` |
| 分块、检索、证据检查、向量缓存与生成 | `ranking.py`、`library.py`、`evidence.py`、`ollama.py`、`chat.py` | `Vault.tsx`、`Research.tsx`、`Settings.tsx` |
| 订阅、归档、筛选、原文核查与日报 | `feeds.py`、`newsroom.py`、`ledger.py`、`signals.py`、`reader.py`、`investigate.py`、`analysis.py`、`brief.py` | `main.tsx`、`Reading.tsx`、`Research.tsx`、`Forecasts.tsx` |
| 历史回放、样例与检索评测 | `history.py`、`samples.py`、`evaluate.py`、`robot_eval.py`、`news_eval.py` | `History.tsx` 与命令行实验 |

**新增功能时先判断谁拥有数据。** 极简版只保留动态与知识库两个主入口。关注是共享筛选，路由使用稳定 ID。新建关注、添加资料和设置都是操作。研究判断、研究脉络、问答、对照与沿革从材料或所选关注进入。不要把关注写死在导航中。测试刷新、返回、切换关注、同源边界、手动关联与版本冲突。经典版通过 `?classic=1` 单独验收。若要加入新的原文核查动作，在 `workspace.py` 登记允许的步骤，通过 `runtime.py` 检查开关、取消和失败状态，并从 `server.py` 暴露必要参数。前端负责展示范围、进度、证据和可恢复的错误。

## 近期规划

以下是迭代方向。当前关注依靠用户点击更新，尚无后台定时调度。

1. **先走通从陌生领域到有据判断的路径。** 用上面的三类读者任务验收自研内核，保留其他内核的切换和回归测试。
2. **验证两种关注能否降低查证成本。** 用同一批真实材料记录误收和漏收，覆盖世界模型、仿真迁移、VLA、灵巧操作以及无关报道。检查匹配理由、单专题跳过与恢复、跨专题去重、重启后设置保留。
3. **让新旧证据更容易复核。** 优先改进历史基线推荐和条件缺失提示。读者应能从推荐回到原文，修改判断后另存笔记，保留旧版和来源。
4. **再扩展自动化。** 先支持保存任务配置、预览候选和去重结果，再评估按需启用的定时更新与提醒。每次执行都要能追溯范围、部分失败和实际写入。
5. **最后整理课程交付物。** 日常开发只更新必要的技术文档与实验记录。待用户明确进入交付阶段后再生成工程 ZIP 和作业报告。

## 开发与验收

从仓库根目录运行。首次环境准备见 README。按改动范围选择检查。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s lab/tests
npm --prefix frontend ci
npm --prefix frontend run check
.\.venv\Scripts\python.exe tools/check_tracking.py
npm --prefix frontend run build
.\.venv\Scripts\python.exe tools/check_minimal.py
.\.venv\Scripts\python.exe tools/check_stream.py
.\.venv\Scripts\python.exe tools/check_qa.py
.\.venv\Scripts\python.exe tools/check_public_study.py
.\.venv\Scripts\python.exe tools/check_domain_study.py
.\.venv\Scripts\python.exe tools/evaluate_qa.py
.\.venv\Scripts\python.exe tools/evaluate_qa_change.py
.\.venv\Scripts\python.exe tools/check_trace.py
.\.venv\Scripts\python.exe tools/check_review.py
.\.venv\Scripts\python.exe tools/check_topics.py
.\.venv\Scripts\python.exe tools/check_semantic.py
.\.venv\Scripts\python.exe tools/check_paper_review.py
.\.venv\Scripts\python.exe tools/check_saved_settings.py
```

- `npm ci` 用于首次安装或锁文件变更。前端修改后构建并核对当前首页引用的脚本、样式都存在。桌面验收覆盖 1440 × 900 和 1280 × 800，检查长标题、空状态、错误恢复、键盘操作与横向溢出。
- `tools/check_public_study.py` 覆盖空库提问、取消、重查、离开、刷新、失败恢复和旧版保护。刷新或返回只读本机进度，不可重复发起联网请求。
- `tools/check_domain_study.py` 与 `tools/check_paper_status.py` 使用隔离库验证逐句引用、风险展示和单篇查证。`tools/compare_open.py` 是显式授权的联网对照，可能产生模型费用、收录和提问。离线检查使用 `tools/audit_open.py` 与 `tools/render_open.py`，条件见[实测记录](docs/开放研究实测.md)。
- `tools/check_stream.py` 使用临时库核验同源折叠、范围隔离、判断引用和返回位置。真实材料回放及其限制见[两入口实测](docs/两入口实测.md)。
- `tools/check_qa.py` 验收固定版本的多轮问答、引用定位、自动跟踪、更新复核、研究回看和取消外发。普通提问与错误注入须分开计分。详见[可信问答实测](docs/可信问答实测.md)。不要将对话历史、个人确认或相同来源的重复片段当作新的独立证据。
- `tools/check_trace.py` 用模拟模型检查自动梳理。参阅[盲测记录](docs/自动脉络盲测.md)区分引用定位、模型关系和经核实的判断修订。问答与业务资料扩展见[知识底座与问答](docs/知识底座与问答.md)，可选数据库实验只在临时环境运行。
- 录屏仅供本机验收。用 `tools/compress_walkthroughs.py` 的 `record_page` 或验收脚本的 `--record-dir` 在录制结束时直接输出去重、保留原始时间的 MP4。核对尺寸、时长、字幕和播放效果。原始录屏、成片、对照页和备份都不得提交或上传。仓库文档与打包清单不能依赖本机视频。
- 本机复核保持离线。模型复核先固定旧判断再读新资料，写入前须由用户检查。`tools/check_semantic.py` 使用模拟模型与隔离库。使用 `tools/evaluate_semantic.py --audit` 核查已封存的引用，操作见[语义复核盲测](docs/语义复核盲测.md)。
- 全文预测把原文观察、待验证判断和反证条件分开。先按版本冻结旧预测，再加载后续论文。用 `tools/evaluate_papers.py` 核对原始 PDF、抽取文本、预测摘要值与引文位置。可比性需人工查看原页，步骤见[全文预测盲测](docs/全文预测盲测.md)。
- `tools/check_review.py` 用隔离数据检查主次导航、只读复核、取消、确认和历史。`tools/evaluate_review.py` 复跑[主动复核盲测](docs/主动复核盲测.md)。盲测须先冻结原始材料、基线和程序，配对清单只用于评分，不可把观察结论和解读写入输入。已打开的样本只能用作回归。
- `tools/check_minimal.py` 检查默认入口和双桌面布局。`tools/replay_minimal.py` 用指定本地快照对照两版流程。`tools/check_topics.py`、`tools/check_concepts.py`、`tools/check_compare.py` 和 `tools/check_workspace.py` 使用隔离数据检查桌面操作。`tools/evaluate_compare.py` 会改写已有实验记录，复测时先在独立副本中运行。
- 检索改动应分开统计原始排名、正确首条且已展示、误拒和无答案误报。已公布的 `docs/fixtures/` 题集用于回归，新的盲测要在开发者接触题目之前冻结材料和评分规则。步骤见[检索盲测](docs/检索盲测.md)。
- 服务默认绑定 `127.0.0.1:8766`，保留同源与 `X-Lab` 校验。只读浏览限于受支持的公开来源。使用真实订阅、外部模型或付费接口时，明确说明实际验证范围。
- 生成服务可选本机、OpenAI 或 DeepSeek。只在用户主动发起时发送所需材料。临时密钥仅留在后端进程内存中，亦可从环境变量读取。选择记住时由后端使用当前用户的 Windows 凭据管理器。测试默认注入模拟凭据库，系统测试使用独立的临时目标。禁止把密钥、用户资料、浏览器状态、课堂录音或本机数据库带入提交、日志、截图和测试样例。

## 子 Agent 派发规则

- 用户可自由选择当前环境支持的供应商、模型和推理强度。明确指定时按该选择派发；未指定则继承主 Agent 的设置。若所选模型不可用，先说明原因，不擅自换用其他供应商。
- 开发时的模型与拾页运行时的模型分别选择。应用只向用户明确选择并授权的服务发送所需材料。
- 单步任务由主 Agent 完成。上下文隔离、专业判断或独立推进有明确收益时再拆分。每次派发明确目标、非目标、允许范围与文件归属、验收条件、约束和交付物。
- 只并行处理独立任务，写入者各自独占分配的文件，保留他人改动。子 Agent 不再派发任务。主 Agent 负责架构、集成、从用户视角验收，复核变更、证据、验证结果和剩余风险。
