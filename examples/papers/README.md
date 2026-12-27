# 拾页 · Library of Babel

## 三篇可随项目分发的机器人论文

三篇论文共 39 页，来自 *Frontiers in Robotics and AI*。下面的 PDF 均为出版社原文件，没有裁剪、翻译或改写。版权归原作者，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 分享。请保留署名、来源和许可，另有版权说明的第三方内容以各自标注为准。逐篇出版日期、下载地址、页数与 SHA-256 见 [manifest.json](manifest.json)。

| 出版日期 | 作者 | 论文和原始出处 |
| --- | --- | --- |
| 2025-10-22 | Li Y, Jin Z, Liu J, Ma D | [Visuo-tactile feedback policies for terminal assembly facilitated by reinforcement learning](2025-10-22-visuo-tactile-assembly.pdf) · [出版社](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2025.1660244/full) |
| 2026-01-12 | Shen C, Sloth C | [Solving robotics tasks with prior demonstration via exploration-efficient deep reinforcement learning](2026-01-12-learning-from-demonstrations.pdf) · [出版社](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2025.1682200/full) |
| 2026-12-08 | You J, Pan C, Lee S, Hughes J | [Sim-to-real transfer for manipulation with zero-shot embodiment augmentation via mechanical compliance](2026-12-08-sim-to-real-compliance.pdf) · [出版社](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2026.1942059/full) |

按[项目说明](../../README.md)安装依赖后，在仓库根目录运行以下命令。

```powershell
.\.venv\Scripts\python.exe tools/demo_papers.py
```

打开[示例库](http://127.0.0.1:8777/#graph)，可从知识库查看原页、选择材料提问，或在研究脉络中按发布日期分期。例如可以在 2026-01-31 划分前后两期，检查系统对证据不足的处理。示例库位于 `tmp/open-papers-demo/`，重复启动跳过已导入的文件。启动不调用生成模型，没有预置标签、判断或关联。这里的文件与[盲测材料](../../docs/自动脉络盲测.md)分开选取。
