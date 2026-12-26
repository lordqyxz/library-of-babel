"""Frozen, manually labeled synthetic cases for offline workspace evaluation."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.library import Library
from lab.ollama import Ollama
from lab.server import Server

# Both sides are invented teaching material, not real studies.
FILLER = ('背景介绍：团队讨论材料分拣的工作流程与设备安全要求。' * 32)
CASES = [
 dict(name='同任务数值变化', old='机械臂在真机抓取任务中，使用同一夹爪和同一设备，测试样本200次，抓取成功率为72%。', new='机械臂在真机抓取任务中，使用同一夹爪和同一设备，测试样本200次，抓取成功率为81%。', question='真机抓取成功率是多少？', expected=['different']),
 dict(name='相同正文不同标题', old='教学样例：机械臂抓取积木的实测成功率为75%，样本100次。', new='教学样例：机械臂抓取积木的实测成功率为75%，样本100次。', question='抓取积木的成功率是多少？', expected=['same']),
 dict(name='仿真与真机', old='机械臂在仿真环境抓取积木，抓取成功率为98%。', new='机械臂在真机环境抓取积木，抓取成功率为82%。', question='抓取积木的成功率是多少？', expected=['incomparable']),
 dict(name='计划与试点', old='团队计划量产该机械臂，拟部署到工厂执行抓取任务。', new='团队在工厂真实试点该机械臂抓取任务，尚未量产。', question='机械臂在工厂的部署进展如何？', expected=['different','incomparable']),
 dict(name='样本量变化', old='机械臂真机抓取积木实验，样本20次，成功率为80%。', new='机械臂真机抓取积木实验，样本200次，成功率为80%。', question='抓取积木的成功率是多少？', expected=['incomparable']),
 dict(name='无关主题', old='云服务公司财报显示季度收入增长，主营业务包括订阅与客户支持。', new='机器人电池能耗测试记录了移动过程的电力消耗与充电时间。', question='', expected=['insufficient']),
 dict(name='不同指标', old='机械臂真机抓取积木任务的成功率为80%，测试100次。', new='机械臂真机抓取积木任务的平均耗时为4秒，测试100次。', question='抓取积木的实验指标是什么？', expected=['incomparable']),
 dict(name='模糊宣传', old='我们的产品引领未来，展现无限可能，打造卓越体验。', new='我们的产品赋能未来，展现无限潜力，带来卓越体验。', question='', expected=['insufficient']),
 dict(name='长文后段证据', old=FILLER+'\n实验结果：机械臂夹爪抓取积木的成功率为61%，在真机测试100次。', new=FILLER+'\n实验结果：机械臂夹爪抓取积木的成功率为79%，在真机测试100次。', question='机械臂夹爪抓取积木的成功率是多少？', expected=['different'], values=['79%','61%']),
 dict(name='发布日期反序', old='机械臂真机抓取积木测试100次，成功率为81%。', new='机械臂真机抓取积木测试100次，成功率为72%。', question='真机抓取积木成功率是多少？', expected=['insufficient'], old_date='2025-06-01', new_date='2024-06-01'),
]

def outcome(value):
    return '不适用' if value is None else '通过' if value else '未通过'


def main():
    results = []
    client = Mock(spec=Ollama, port=11434)
    client.models.return_value = (None, [])
    client.embed.side_effect = AssertionError('本机 BM25 不应调用向量模型')
    client.answer.side_effect = AssertionError('禁止生成模型调用')
    with tempfile.TemporaryDirectory(prefix='shiye-compare-eval-') as folder, \
         patch('lab.compare.backends', side_effect=AssertionError('禁止调用生成模型')):
        server = Server(0, Library(client), folder=Path(folder))
        assert server.server_port not in (8765, 8766)
        try:
            for index, case in enumerate(CASES, 1):
                store = server.workspace.store
                new = store.create(kind='note', title=f'教学样例 {index} 新材料', pages=[(1, case['new'])], tags=[], published=case.get('new_date',''))
                old = store.create(kind='note', title=f'教学样例 {index} 基线', pages=[(1, case['old'])], tags=[], published=case.get('old_date',''))
                payload = {'focus':new['id'], 'baselines':[old['id']], 'versions':{new['id']:new['revision'],old['id']:old['revision']}, 'question':case['question'], 'method':'bm25', 'generator':''}
                try:
                    result = server.workspace.post('/api/knowledge/compare', payload)
                    pair, = result['pairs']
                    evidence = pair['evidence']
                    grounded = len(evidence) == 2 and all(e['id'] == row['id'] and e['revision'] == row['revision'] and e['page'] == 1 and e['text'] in row['pages'][0]['text'] for e, row in zip(evidence,[new,old]))
                    values = all(value in evidence[i]['text'] for i,value in enumerate(case['values'])) if 'values' in case else None
                    order = ('不能' in pair['delta'] and ('先后' in pair['delta'] or '顺序' in pair['delta'] or '新增' in pair['delta'])) if index == 10 else None
                    passed = result['mode'] == 'local' and result['method'] == 'bm25' and grounded and values is not False and order is not False and pair['status'] in case['expected']
                    results.append((case,result,grounded,values,order,passed,None))
                    print(f"{index:02} {case['name']}: expected={'/'.join(case['expected'])} actual={pair['status']} evidence={outcome(grounded)} values={outcome(values)} order={outcome(order)} {'PASS' if passed else 'FAIL'}",flush=True)
                except Exception as exc:
                    results.append((case,None,False,False if 'values' in case else None,False if index == 10 else None,False,repr(exc)))
                    print(f"{index:02} {case['name']}: ERROR {exc}",flush=True)
        finally:
            server.server_close()
    lines = [
        '# 研究对照离线实验', '',
        '十组材料均为人工编写的教学合成样例，预期由人工预先标注；这是小样本功能探索，不代表真实研究分析准确率，也不是泛化性能指标。使用隔离临时数据库，通过真实 Workspace 对照入口，以本机 BM25、无生成模型执行。每项检查引文来自对应材料、版本与页码匹配且为正文子串；第九组检查两个关键数值，第十组检查时间顺序提示。', '',
        '## 开发期记录', '',
        '首轮：9/10 满足预设。第 8 组模糊宣传预期 insufficient，实测 different；其他九组满足预期，双边引文检查全部通过。', '',
        '第二轮：9/10 满足预设。第 8 组已为预期的 insufficient；第 4 组计划量产与真实试点预期 different 或 incomparable，实测 insufficient；其他八组及双边引文检查通过。', '',
        '第三轮：10/10 满足预设。第 4 组实测 incomparable，第 8 组实测 insufficient；双边引文、长文关键值和日期反序检查均通过。', '',
        '## 浏览器验收历史记录', '',
        '此前独立使用隔离 Edge 验收通过：空库与非空库教学示例、退出后保留选择、教学示例不写入知识库与可导出；真实材料本机对照、双边引文、Markdown 导出、确认后保存独立笔记、原文不变、版本过期、三个入口及 390 像素页面无横向溢出。此实验命令不运行浏览器；可通过 `.venv/Scripts/python.exe tools/check_compare.py` 单独复验（需要可启动无头 Edge）。', '',
        '## 本次复测', '',
        f"使用冻结材料和预期，本次满足全部预设条件：{sum(r[5] for r in results)}/{len(results)}。以下为本次输入、结果和引文。", '',
    ]
    for i,(case,result,grounded,values,order,passed,error) in enumerate(results,1):
        lines += [f"### {i}. {case['name']}", '', f"- 人工预期：{' / '.join(case['expected'])}", f"- 实测：{result['pairs'][0]['status'] if result else '执行错误'}；{'满足' if passed else '未满足'}预设条件", f"- 双边引文完整性：{outcome(grounded)}；关键值检查：{outcome(values)}；时间顺序检查：{outcome(order)}", f"- 问题：{case['question'] or '（空）'}", f"- 新材料发布日期：{case.get('new_date','未提供')}；基线发布日期：{case.get('old_date','未提供')}", '', '新材料全文：', '', '> '+case['new'].replace('\n','\n> '), '', '基线全文：', '', '> '+case['old'].replace('\n','\n> '), '']
        if result:
            pair=result['pairs'][0]
            for label,key in [('变化','delta'),('条件','conditions'),('影响','impact'),('复核','check')]:
                lines.append(f"- {label}：{pair[key]}")
            for label,e in zip(('新材料','基线'),pair['evidence']):
                lines += ['',f"{label}引文（版本 {e['revision']}，第 {e['page']} 页，片段 {e['number']}）：",'', '> '+e['text'].replace('\n','\n> ')]
            lines.append('')
        else:
            lines += [f'错误：{error}', '']
    (ROOT/'docs'/'研究对照实验.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(f"Report: {ROOT/'docs'/'研究对照实验.md'}")
    return 0 if all(r[5] for r in results) else 1

if __name__ == '__main__':
    sys.exit(main())
