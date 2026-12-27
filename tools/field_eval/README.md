# 拾页 · Library of Babel

## 四内核匿名研究评测

研究者只收到自然语言问题、可查时间、统一的来源编号说明和五个只读研究工具。截止日期控制材料开放范围，模型本身可能知道后续知识。先运行所有基线，再运行所有更新，每次启动全新 SDK 会话。重复题也从零开始。两次独立评分与一次浏览器回查均先于揭名。

### 在本机复现流程

正式拾页运行在 8766，复用其 Windows 凭据和 OpenAI Terra 型号。复跑会调用付费模型。只在获准后使用带有 confirm-live 的选项。不同实验使用不同目录名。以下 PowerShell 命令从仓库根目录执行，联网检索在不同时间会返回不同候选。

~~~powershell
$run = 'field-eval-new'
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.field_eval.collect --run $run
& $python -m tools.field_eval.archive $run
& $python -m tools.field_eval.collect papers --run $run
& $python -m tools.field_eval.collect news --run $run
& $python -m tools.field_eval.releases $run
& $python -m tools.field_eval.more_news $run
& $python -m tools.field_eval.restore_pdf $run
& $python -m tools.field_eval.snapshot $run
& $python -m tools.field_eval.run --run $run --confirm-live
& $python -m tools.field_eval.blind --run $run --confirm-live-review
& $python -m tools.field_eval.inspect_blind $run
& $python -m tools.field_eval.reader $run
~~~

在新目录中，首次检索前由 [protocol.py](protocol.py) 封存问题、准则和预算。研究正式启动前封存原始快照、身份表摘要、研究程序和工具定义。封存后若代码、材料或身份表有变化，校验会失败。所有摘要都在本机生成，只用于检查内容是否变动，没有外部时间戳背书。

- 资料来自 arXiv、MIT News 的站内检索，以及发布方网站的公开检索结果。[collect.py](collect.py) 记录词表和按主题匹配的取样方法。网页补充候选保存于 [releases.py](releases.py) 和 [more_news.py](more_news.py)，保留网址及原查询。不会给内核指定文章配对、可取结论或应读数量。
- 浏览器从本机缓存解析发布稿，禁用脚本和外部请求。只读工具按开放期跨题搜索。模型可搜索标题与摘要、读取编号对应的新闻或摘要、按页与关键词读取已抓取的 PDF、核对原话。正文和引用由拾页提供。SDK 自带提示和会话内动作保留。
- 除用户批准的公开资料与问题，研究请求不携带个人库内容。仅在本机取正式知识库与前次实验中的标题、网址、论文编号做去重比对。已存文章的其他译名和引用它的新闻可能仍在场。
- 运行一次只写入 tmp 下的独立实验目录。请勿把目录中的模型回执、原文、身份表或浏览器输出加入 Git。生成的阅读页同样留在本机。历史同名目录不能作为新盲测使用。封存摘要按文件字节计算，重放原始回执请使用封存时的代码和换行格式。独立验证随仓库提供的匿名评分、时间序列与汇总分时，只需运行末尾的单元测试。
- 独立评阅者先用 inspect_blind 查看匿名顺序和答复。例如再传入 1A 可看一份答复，追加来源编号和 --where p4 可看第 4 页中实际返回的片段。所有评分应写明各项理由、一个决定性主张、原答提供的编号及定位。禁止提前查看 private、其他评阅结果和费用。
- 使用 [blind.submit](blind.py) 在 audit 下按份提交评分。用 [verify.save_probe](verify.py) 记录一条可复查的探针。open 为短摘要，jump 按答复中的页或段，search 使用答复中的检索串，manual 和 wrong 分别保留定位不足及错引，missing 保留缺稿。探针使用库内实际出现的原文作核对，不会添加进回答。
- 两份评分均采用五个 0 至 2 整数，依次为证据、反例、修正、理解、查证。第一次评阅对完全部资料后执行 verify。它在两个桌面尺寸用浏览器点击原回答编号，检查页段与原文，再封存记录。第二份评阅由独立 Terra 调用完成，未与第一份交换评分或理由。两份评分与回查均完成后方可揭名。

~~~powershell
& $python -m tools.field_eval.audit_run $run
& $python -m tools.field_eval.verify $run
& $python -m tools.field_eval.analyze $run
& $python -m tools.field_eval.reader $run --summary '这里填入这次匿名复评的汇总结论'
& $python -m tools.field_eval.check_reader $run
& $python -m tools.field_eval.publish_data $run
& $python -m unittest tools.field_eval.test_field
~~~

浏览器计数从选定的决定性主张开始。一次点击编号打开来源，另选指定页段增加一次操作，填检索词与执行查找各增加一次。无法定位时按未解决记录，不用更少的动作奖励失败。动作数不含读懂内容、滚动和思考时间。可由读者使用阅读页的本机计时按钮另测。模型速度、输入量、缓存与缺稿单列，均不加入内容分。
