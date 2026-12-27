"""Render the local seven-step experiment. Never copy raw receipts to a public site."""

from collections import Counter
from html import escape
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tmp' / 'loop-seven-01'
OUTPUT = ROOT / 'output' / '拾页验收' / '三内核与26处引用.html'
NAMES = {'native': '自研', 'pi': 'Pi', 'dsh': 'DSH'}
LABELS = {'支持': '支持', '部分': '部分支持', '不足': '支持不足'}
STEPS = ['search', 'select', 'extract', 'import', 'ask', 'followup', 'catalog', 'audit']


def read(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(engine):
    first = SOURCE / engine
    recovery = SOURCE / (engine + '-recovery')
    final = first if (first / 'result.json').exists() else recovery
    result, anchors, checks, times = [
        read(final / f'{name}.json') for name in ('result', 'anchors', 'checks', 'times')
    ]
    item, followup, initial = [read(first / f'{name}.json') for name in ('item', 'followup', 'times')]
    history = result['history']
    require([s['action'] for s in history] == STEPS and result['tools'] == len(STEPS), '操作序列发生变化')
    completed = [v['action'] for v in initial['events'] if v['phase'] == 'tool']
    if final == recovery:
        require(completed == STEPS[:-1] and initial['events'][-1]['action'] == 'audit', '核查中断点不符')
        replayed = [v['action'] for v in times['events'] if v['phase'] == 'tool' and v['seconds'] == 0]
        require(
            replayed == completed
            and [v['action'] for v in times['events'] if v['phase'] == 'plan'] == ['finish'],
            '恢复范围有变化，请检查回放数据',
        )
    else:
        require(completed == STEPS, '首轮工具未完整执行')
    observations = {s['action']: json.loads(s['observation']) for s in history}
    require(
        observations['import']['verified'] is True
        and item['title'] == observations['extract']['title'] == observations['import']['title'],
        '导入验证失败',
    )
    turns = followup['turns']
    refs = [sum(len(c['evidence']) for c in t['claims']) for t in turns]
    require(
        len(turns) == 2
        and all(t['status'] == 'answered' for t in turns)
        and refs == [observations[k]['refs'] for k in ('ask', 'followup')],
        '问答回执不一致',
    )
    require(
        len(anchors) == len(checks) == 26 and [c['n'] for c in checks] == list(range(1, len(anchors) + 1)),
        '引用编号不完整',
    )
    require(all(type(a['ok']) is bool for a in anchors), '定位状态错误')
    counts = Counter(c['status'] for c in checks)
    located = sum(a['ok'] for a in anchors)
    audit = observations['audit']
    require(
        set(counts) <= LABELS.keys()
        and counts == audit['semantic']
        and audit['total'] == len(anchors)
        and located == audit['located'],
        '引用明细与核查汇总不符',
    )
    return dict(
        anchors=anchors,
        checks=checks,
        counts=counts,
        located=located,
        initial=initial['total'],
        seconds=times['total'],
        item=item,
        turns=turns,
        refs=refs,
        text=result['text'],
        selected=history[1]['argument'],
        provider=observations['extract']['provider'],
        candidates=len(observations['search']),
        replayed=len(completed) if final == recovery else 0,
    )


def summary(engine, row):
    timing = f"{row['initial']:.1f} 秒"
    state = '首次完成'
    if row['replayed']:
        state = '恢复后完成'
        timing += f"<small>另用 {row['seconds']:.1f} 秒恢复</small>"
    refs = ' / '.join(map(str, row['refs']))
    counts = ''.join(f'<td>{row["counts"][label]}</td>' for label in LABELS)
    return (
        f'<tr><th>{NAMES[engine]}</th><td>{state}<small>{"新增摘要" if row["item"]["created"] else "复用摘要"}</small></td>'
        f'<td>{len(row["turns"])} 轮<small>各 {refs} 处引用</small></td>'
        f'<td>{row["located"]} / {len(row["anchors"])}</td>{counts}<td>{timing}</td></tr>'
    )


def citation(n, rows):
    anchor = rows['native']['anchors'][n - 1]
    ratings, reasons, statuses = [], [], set()
    for key, row in rows.items():
        check = row['checks'][n - 1]
        status = check['status']
        statuses.add(status)
        located = '已定位' if row['anchors'][n - 1]['ok'] else '未定位'
        color = {'支持': 'ok', '部分': 'part', '不足': 'low'}[status]
        ratings.append(f'<span class="{color}">{LABELS[status]}<small>{located}</small></span>')
        reasons.append(f'<p><b>{NAMES[key]} · {LABELS[status]}</b>{escape(check["why"])}</p>')
    differing = len(statuses) > 1
    filters = ['all']
    if differing:
        filters.append('diff')
    if '不足' in statuses:
        filters.append('low')
    if '部分' in statuses:
        filters.append('part')
    if statuses == {'支持'}:
        filters.append('full')
    if not all(row['anchors'][n - 1]['ok'] for row in rows.values()):
        filters.append('miss')
    title = anchor['title']
    short = title if len(title) <= 42 else title[:41].rstrip() + '…'
    excerpt = ' '.join(anchor['excerpt'].split())
    excerpt = excerpt[:80].rstrip() + ('…' if len(excerpt) > 80 else '')
    flag = '<em>分歧</em>' if differing else ''
    html = f"""<details class="citation" data-types="{' '.join(filters)}" data-turn="{int(anchor['turn'])}"{' open' if differing else ''}>
    <summary class="grid"><span class="number">{n:02d}{flag}</span>
    <span><small title="{escape(title)}">{escape(short)}　·　第 {int(anchor['turn'])} 轮第 {int(anchor['index'])} 处</small>
    <strong>{escape(anchor['claim'])}</strong><span class="quote" lang="en">{escape(excerpt)}</span></span>
    {''.join(ratings)}<span class="toggle" aria-hidden="true">⌄</span></summary>
    <div class="reasons"><small>{escape(title)}　·　版本 {int(anchor['revision'])}　·　第 {int(anchor['page'])} 页</small>
    {''.join(reasons)}</div></details>"""
    return html, filters


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#202123;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;
font-variant-numeric:tabular-nums}main{max-width:1140px;margin:auto;padding:52px 42px 80px}
header{margin-bottom:28px}header p,.note,footer{color:#626569;font-size:14px}h1,h2,p{margin:0 0 12px}
h1{font-size:32px;line-height:1.3;letter-spacing:-.8px}h2{font-size:21px;margin-top:36px}
small,.quote{display:block;color:#686d71;font-size:13px;font-weight:400;line-height:1.55}
table{border-collapse:collapse;width:100%;margin:12px 0 16px;text-align:left}
td,th{padding:13px 10px;border-bottom:1px solid #e6e6e6}thead th{font-weight:500;font-size:13px;color:#626569}
th:first-child,td:first-child{padding-left:0}th:last-child,td:last-child{padding-right:0}
.note{max-width:97ch}.aside{border-left:3px solid #f0d09a;padding-left:16px;margin:20px 0}
summary,button,select{cursor:pointer}summary:focus-visible,button:focus-visible,select:focus-visible{outline:2px solid #337565}
.reports{margin:20px 0}.reports summary{font-weight:600}.reports article{margin-top:16px;border-top:1px solid #eee;padding-top:16px}
.reports p{overflow-wrap:anywhere}button,select{font:inherit;font-size:13px;color:inherit;background:white;border-radius:20px;
border:1px solid #ddd;padding:6px 12px}button[aria-pressed=true]{background:#202123;border-color:#202123;color:white}
.filters{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:20px 0 12px}select{margin-left:auto}
.grid{display:grid;grid-template-columns:50px minmax(250px,1fr) repeat(3,86px) 20px;align-items:center;gap:14px}
.head{background:#fff;position:sticky;top:0;padding:10px 0;color:#666;font-size:13px;border-bottom:1px solid #ddd}
.citation{border-bottom:1px solid #e7e7e7}.citation summary{padding:16px 0;list-style:none}
.citation summary::-webkit-details-marker{display:none}.citation summary:hover{background:#fafafa}
.citation strong{display:block;font-weight:500;margin:4px 0;overflow-wrap:anywhere}.quote{overflow-wrap:anywhere}
.number{color:#666}em{display:block;font-size:12px;color:#945014;font-style:normal;font-weight:600}
.ok{color:#206852}.part{color:#87531c}.low{color:#a13936}.toggle{font-size:20px;color:#777;text-align:center}
details[open] .toggle{transform:rotate(180deg)}.reasons{margin:0 20px 18px 64px;padding:16px 20px;
background:#f7f7f7;border-radius:10px;font-size:14px}.reasons p{margin:9px 0 0;display:flex;gap:12px}
.reasons b{font-weight:500;min-width:120px}footer{padding-top:16px;margin-top:22px;border-top:1px solid #ddd}
[hidden]{display:none!important}@media print{.filters,.toggle{display:none}.head{position:static}details{break-inside:avoid}}
"""

SCRIPT = """
const controls = Array.from(document.querySelectorAll('button[data-filter]'));
const items = Array.from(document.querySelectorAll('.citation'));
const turn = document.querySelector('select');
const count = document.querySelector('#count');
function apply() {
  const kind = controls.find(b => b.getAttribute('aria-pressed') === 'true').dataset.filter;
  let visible = 0;
  for (const item of items) {
    item.hidden = !item.dataset.types.split(' ').includes(kind) || (turn.value !== 'all' && item.dataset.turn !== turn.value);
    if (!item.hidden) visible++;
  }
  count.textContent = visible ? '显示 ' + visible + ' / ' + items.length + ' 处。展开可读三次判断的理由。' : '没有符合条件的引用。';
}
for (const button of controls) button.addEventListener('click', () => {
  for (const other of controls) other.setAttribute('aria-pressed', String(other === button));
  apply();
});
turn.addEventListener('change', apply);
apply();
"""


def render():
    rows = {key: load(key) for key in NAMES}
    overhead = read(ROOT / 'tmp' / 'loop-overhead.json')
    first = rows['native']
    anchors = first['anchors']
    require(
        all(
            [{k: v for k, v in a.items() if k != 'ok'} for a in r['anchors']]
            == [{k: v for k, v in a.items() if k != 'ok'} for a in anchors]
            for r in rows.values()
        ),
        '三组引用内容或顺序不一致',
    )
    require(
        len({(r['item']['id'], r['item']['revision'], r['item']['title']) for r in rows.values()}) == 1,
        '三个内核使用的材料不一致',
    )
    models = {t['generator'] for r in rows.values() for t in r['turns']}
    require(len(models) == 1, '模型不一致')
    model = escape(models.pop())
    added = sum(r['item']['created'] for r in rows.values())
    cards, types = zip(*(citation(n, rows) for n in range(1, len(anchors) + 1)))
    counts = Counter(k for flags in types for k in flags)
    filters = {
        'all': '全部',
        'diff': '有分歧',
        'low': '有不足',
        'part': '有部分支持',
        'full': '一致支持',
        'miss': '未定位',
    }
    buttons = ''.join(
        f'<button data-filter="{k}" aria-pressed="{str(k == "all").lower()}">{v} {counts[k]}</button>'
        for k, v in filters.items()
        if counts[k] or k == 'all'
    )
    by_turn = Counter(int(a['turn']) for a in anchors)
    options = ''.join(f'<option value="{n}">第 {n} 轮 · {v} 处</option>' for n, v in sorted(by_turn.items()))
    reports = ''.join(
        f'<article><b>{NAMES[key]}</b><p class="note">从 {r["candidates"]} 份候选中选择　'
        f'{escape(r["selected"])}</p><p>{escape(r["text"])}</p></article>'
        for key, r in rows.items()
    )
    offline = ''.join(
        f'<tr><th>{NAMES[key]}</th><td>{r["elapsedMs"]["median"]:.3f}</td>'
        f'<td>{r["elapsedMs"]["min"]:.3f} – {r["elapsedMs"]["max"]:.3f}</td>'
        f'<td>{int(r["correction"]["corrections"])} 次</td>'
        f'<td>{int(r["afterWriteException"]["simulatedWrites"])} / {int(r["turnLimit"]["simulatedWrites"])} 次</td></tr>'
        for key, r in overhead['results'].items()
    )
    protocol = overhead['protocol']
    recovery_note = ''.join(
        f'<p class="aside"><b>{NAMES[key]} 首次核查中断。</b>恢复时回放前 {r["replayed"]} 个工具回执，只重做只读核查和最终决策。没有再次入库或提问。该行定位与支持度来自恢复后的结果。</p>'
        for key, r in rows.items()
        if r['replayed']
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>拾页 · Library of Babel｜三内核与引用核查</title><style>{STYLE}</style></head>
<body><main><header><p>拾页 · Library of Babel　 /　 本机验收　 /　 {model}</p>
<h1>同一项研究任务，逐条核对 {len(anchors)} 处引用</h1>
<p>三个内核共用拾页的模型连接和工具。先查找、筛选论文，再提取摘要、通过浏览器入库并追问，最后检查旧对话里的分类建议和引用。</p></header>
<h2>实际执行</h2>
<p>三次都选中 <b>{escape(first['item']['title'])}</b>。知识库新增 {added} 条摘要，另有 {len(rows) - added} 次复用同一版本。单篇问答的依据限于摘要。</p>
<table><thead><tr><th>内核</th><th>任务与入库</th><th>单篇问答</th><th>旧引用定位</th>
<th>支持</th><th>部分支持</th><th>支持不足</th><th>本次观测耗时</th></tr></thead>
<tbody>{''.join(summary(key, row) for key, row in rows.items())}</tbody></table>
{recovery_note}
<p class="note">耗时包含联网、模型响应和浏览器操作。三次运行的写入、复用和恢复路径不同，单次观测无法用于一般性能排名。</p>
<details class="reports"><summary>查看选论文的理由、分类差异与各次模型原答</summary>{reports}</details>
<h2>旧对话的引用依据</h2>
<p>三次核查中，{len(anchors) - counts['diff']} 处支持度判断一致，{counts['diff']} 处有分歧。定位只检查能否返回所引原文。支持度由同一模型逐条评估，仍需人工核实。</p>
<p class="note">一条主张可以合用多处来源。单个片段只支持部分内容，不能据此认定整条结论错误。列表保留原主张，英文摘录最多显示 80 个字符。</p>
<div class="filters">{buttons}<select aria-label="按对话轮次筛选"><option value="all">全部轮次</option>{options}</select></div>
<small id="count" aria-live="polite"></small>
<div class="grid head"><span>编号</span><span>来源、原主张与原文摘录</span>{''.join(f'<span>{v}</span>' for v in NAMES.values())}<span></span></div>
{''.join(cards)}
<h2>离线回放的进程开销</h2>
<p class="note">相同合成决策，每轮执行 {len(protocol['scriptedTools'])} 次工具调用并结束。各预热 {int(protocol['warmupsPerEngine'])} 次后交错测量 {int(protocol['timedRunsPerEngine'])} 次。计入依赖检查、进程启动、工具回调与退出，不含真实模型、网络、浏览器或存储。纠错及中断检查单独执行。</p>
<table><thead><tr><th>内核</th><th>中位数（毫秒）</th><th>范围（毫秒）</th><th>策略修正</th><th>异常 / 超限时模拟写入</th></tr></thead>
<tbody>{offline}</tbody></table>
<footer>仅供本机核对　·　摘录和模型判断保存在此文件中。请勿上传或公开分享。</footer>
</main><script>{SCRIPT}</script></body></html>"""


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', default=SOURCE.name)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    if Path(args.run).name != args.run or args.run in ('', '.', '..'):
        parser.error('请输入实验目录名。')
    SOURCE = ROOT / 'tmp' / args.run
    OUTPUT = args.output
    document = render()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(document, encoding='utf-8')
    print(OUTPUT)
