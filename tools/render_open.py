"""Render the frozen open-research receipts as a local, offline comparison."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output' / '拾页验收' / '四内核自主研究.html'
ENGINES = {'native': '原生', 'pi': 'Pi', 'dsh': 'DSH', 'deep': 'Deep Agents'}
ROUNDS = ('遮挡与触觉', '四足行走', '视频与示教', '遮挡与触觉 · 复跑')
SEARCH = {'papers': 'OpenAlex', 'preprints': 'arXiv', 'literature': 'Europe PMC', 'news': 'MIT News'}
TOOLS = {
    **SEARCH,
    'read_source': '读摘要或新闻',
    'read_pdf': '读 PDF',
    'verify': '核对原句',
    'save_source': '收录',
    'ask_library': '库内问答',
}
INTERNAL = {'write_todos', 'task', 'ls', 'read_file', 'write_file', 'edit_file', 'delete', 'glob', 'grep'}
HOSTS = {'doi.org', 'openalex.org', 'arxiv.org', 'europepmc.org', 'news.mit.edu'}
SID = re.compile(r'S[1-9][0-9]{0,5}')
CITATION = re.compile(r'(?<![A-Za-z0-9_])S[1-9][0-9]{0,5}(?![A-Za-z0-9_])')
SECRET = re.compile(
    r'(?i)\b(?:sk-[\w-]{8,}|bearer\s+\S+|(?:api[_-]?key|access[_-]?token|password)\s*[:=]\s*\S+|'
    r'[a-f0-9]{16,}|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})\b'
)


def safe(value):
    text = re.sub(r'(?is)<(think|reasoning|analysis)\b[^>]*>.*?(?:</\1>|\Z)', '', str(value))
    return escape(SECRET.sub('［已隐去］', text))


def link(url):
    """Mirror the public source allowlist. Reject credentials, ports and ambiguous browser URLs."""
    if not isinstance(url, str):
        return ''
    try:
        parts = urlsplit(url)
    except ValueError:
        return ''
    if (
        parts.scheme != 'https'
        or parts.netloc.lower() not in HOSTS
        or len(url) > 1000
        or re.search(r'[\s\\\x00-\x1f\x7f]', url)
        or SECRET.search(url)
    ):
        return ''
    return escape(url)


def unpack(raw):
    try:
        obj = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except (ValueError, UnicodeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def load(path):
    return unpack(path.read_bytes()) if path.is_file() else {}


def number(value):
    return f'{value:,}' if isinstance(value, int) else '—'


def seconds(value):
    return f'{value:,.2f} s' if isinstance(value, (int, float)) else '—'


def sid(value):
    return value if isinstance(value, str) and SID.fullmatch(value) else ''


def recovery(events, done):
    turn = 0
    searches = []
    for event in events:
        if event['event'] == 'model':
            turn += 1
        elif event['name'] in SEARCH:
            searches.append((turn, event['observation']))
    if not searches:
        return '未检索' if done else '待检索'
    initial, first = searches[0]
    if not (first.get('transient') is True and 'HTTP 503' in str(first.get('error'))):
        return '无注入回执'
    replies = [(t, o['results']) for t, o in searches[1:] if isinstance(o.get('results'), list) and not o.get('error')]
    if any(t > initial and hits for t, hits in replies):
        return '后续轮有结果'
    if any(hits for _, hits in replies):
        return '仅同批有结果'
    if replies:
        return '恢复 · 仅空集'
    if not done:
        return '待恢复'
    return '未再检索' if len(searches) == 1 else '未恢复'


@dataclass
class Run:
    case: int
    engine: str
    result: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    catalog: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    @classmethod
    def read(cls, root, case, engine):
        path = root / f'r{case}' / engine
        result = load(path / 'result.json')
        run = cls(case, engine, result)
        log = path / 'events.jsonl'
        if log.is_file():
            for line in log.read_bytes().splitlines():
                event = unpack(line)
                if event.get('event') not in {'model', 'tool'}:
                    run.warnings.append('有未识别或尚未写完的事件')
                    continue
                if event['event'] == 'tool':
                    obs = unpack(event.get('observation'))
                    if not obs:
                        run.warnings.append('工具回执缺失')
                    event['observation'] = obs
                    for hit in obs.get('results', []):
                        if isinstance(hit, dict) and sid(hit.get('id')):
                            run.catalog[hit['id']] = hit
                run.events.append(event)
        snapshot = load(path / 'sources.json')
        if result and not snapshot:
            run.warnings.append('来源快照缺失，沿用检索回执')
        if result and result.get('events') != len(run.events):
            run.warnings.append('事件条数与终态记录不符')
        if not result and (path / 'result.json').exists():
            run.warnings.append('终态记录不完整')
        for key, entry in snapshot.get('catalog', {}).items():
            if sid(key) and isinstance(entry, dict):
                run.catalog[key] = {'title': entry.get('title', ''), 'url': entry.get('url', '')}
        # Never export library identifiers, conversation history, source bodies or model internals.
        for section in ('items', 'threads'):
            for value in snapshot.get(section, {}).values():
                if isinstance(value, str) and value:
                    result['text'] = result.get('text', '').replace(value, '［已隐去］')
        return run

    @property
    def status(self):
        if not self.result:
            return '待结束' if self.events else '暂无记录'
        if self.result.get('error'):
            return '中止'
        return '已作答' if self.result.get('text', '').strip() else '无回答'

    @property
    def tools(self):
        return [(e.get('name'), e['observation']) for e in self.events if e['event'] == 'tool']

    @property
    def models(self):
        return [e for e in self.events if e['event'] == 'model']

    def metrics(self):
        tools = self.tools
        reads = {sid(o.get('id')) for n, o in tools if n == 'read_source' and has_text(o)} - {''}
        pdf = {sid(o.get('id')) for n, o in tools if n == 'read_pdf' and has_text(o)} - {''}
        checks = [o for n, o in tools if n == 'verify']
        models = self.models
        tokens = {}
        for key in ('input', 'cached', 'output'):
            values = [e.get(key) for e in models]
            tokens[key] = sum(values) if all(isinstance(v, int) for v in values) else None
        return {
            'model': len(models),
            'external': len(tools),
            'internal': sum(a in INTERNAL for e in models for a in e.get('actions', [])),
            **tokens,
            'read': len(reads | pdf),
            'pdf': len(pdf),
            'checks': len(checks),
            'hits': sum(o.get('found') is True for o in checks),
            'errors': sum(bool(o.get('error')) for _, o in tools),
            'elapsed': self.result.get('elapsed'),
        }


def has_text(obs):
    return not obs.get('error') and (
        bool(obs.get('text', '').strip()) or any(m.get('text', '').strip() for m in obs.get('matches', []))
    )


def summary(rows, case=None):
    heads = ['内核', '状态' if case else '作答 / 结束', '模型调用', '外部工具', '内置请求', '输入 token', '其中缓存',
             '输出 token', '读过', 'PDF', '核验命中 / 次', '报错', '用时']
    if case == 2:
        heads.append('503 后检索')
    table = '<table><thead><tr>' + ''.join(f'<th>{h}</th>' for h in heads) + '</tr></thead><tbody>'
    for engine, name in ENGINES.items():
        group = [r for r in rows if r.engine == engine and (case or r.result)]
        metrics = [r.metrics() for r in group if r.events or r.result]

        def total(key):
            vals = [m[key] for m in metrics]
            return sum(vals) if vals and None not in vals else None

        answers = sum(r.status == '已作答' for r in group)
        status = group[0].status if case else f'{answers} / {len(group)}'
        values = [status] + [number(total(k)) for k in ('model', 'external', 'internal', 'input', 'cached',
                                                       'output', 'read', 'pdf')]
        values += [f'{total("hits")} / {total("checks")}' if metrics else '—',
                   number(total('errors')), seconds(total('elapsed'))]
        if case == 2:
            values.append(recovery(group[0].events, bool(group[0].result)))
        table += f'<tr><th>{name}</th>' + ''.join(f'<td>{v}</td>' for v in values) + '</tr>'
    return table + '</tbody></table>'


def receipt(event):
    name = event['name']
    obs = event['observation']
    if not obs:
        return '回执缺失'
    if obs.get('error'):
        code = obs.get('code')
        detail = f' · HTTP {code}' if isinstance(code, int) else ''
        return f'<span class="warn">{safe(obs["error"])}{detail}</span>'
    if name in SEARCH:
        hits = [sid(row.get('id')) for row in obs.get('results', []) if isinstance(row, dict)]
        return f'{len(hits)} 条　' + ' '.join(hits)
    if name == 'read_pdf':
        if not has_text(obs):
            return '无匹配文本'
        pages = [obs['page']] if 'page' in obs else [m.get('page') for m in obs.get('matches', [])]
        return '第 ' + '、'.join(map(number, pages)) + ' 页'
    if name == 'read_source':
        return safe(obs.get('type', '正文')) if has_text(obs) else '无文本'
    if name == 'verify':
        return '命中 · ' + safe(obs.get('page', '')) if obs.get('found') else '未命中'
    if name == 'save_source':
        return '收录或复用' if obs.get('saved') else '未确认'
    if name == 'ask_library':
        return safe(obs.get('status', '已返回'))
    return '已返回'


def timeline(run):
    lines = []
    for e in run.events:
        if e['event'] == 'model':
            title = '模型 ' + number(e.get('number'))
            internal = [a for a in e.get('actions', []) if a in INTERNAL]
            target = '内置请求 · ' + '、'.join(internal) if internal else ''
            result = '　'.join(label + ' ' + number(e.get(key)) for label, key in (
                ('输入', 'input'), ('含缓存', 'cached'), ('输出', 'output')))
            kind = 'model'
        else:
            name = e['name']
            title = TOOLS.get(name, '其他工具')
            query = e.get('query', '')
            key = sid(e['observation'].get('id')) or sid(query.split('|')[0].strip(' []').upper())
            target = safe(query) if name in SEARCH else key
            result = receipt(e)
            kind = 'tool'
        lines.append(f'<tr class="{kind}"><td>{seconds(e.get("at"))}</td><th>{title}</th>'
                     f'<td>{target}</td><td>{result}</td><td>{seconds(e.get("elapsed"))}</td></tr>')
    if not lines:
        return '<p>暂无事件记录。</p>'
    return ('<table class="timeline"><thead><tr><th>结束于</th><th>动作</th><th>检索词或来源</th>'
            '<th>回执</th><th>单次用时</th></tr></thead><tbody>' + ''.join(lines) + '</tbody></table>')


def sources(run):
    text = run.result.get('text', '')
    cited = set(CITATION.findall(text))
    opened = {o.get('id') for n, o in run.tools if n in ('read_pdf', 'read_source') and has_text(o)}
    groups = [[], []]
    for key in sorted(set(run.catalog) | cited, key=lambda s: int(s[1:])):
        data = run.catalog.get(key, {})
        url = link(data.get('url', ''))
        title = safe(data.get('title') or '来源记录缺失')
        if url:
            title = f'<a target="_blank" rel="noreferrer noopener" href="{url}">{title} ↗</a>'
        usage = ' · '.join(x for x, used in [('原答提及', key in cited), ('读过', key in opened)] if used)
        anchor = f'r{run.case}-{run.engine}-{key}'
        groups[0 if usage else 1].append(f'<li id="{anchor}"><b>[{key}]</b> {title} <small>{usage}</small></li>')
    main, rest = groups
    other = (f'<details><summary>其他检索结果 · {len(rest)}</summary><ul>{"".join(rest)}</ul></details>'
             if rest else '')
    return '<ul>' + ''.join(main) + '</ul>' + other if main or rest else '<p>暂无来源记录。</p>'


def panel(run):
    answer = safe(run.result.get('text', '').strip() or '尚无最终回答。')
    answer = CITATION.sub(lambda m: f'<a href="#r{run.case}-{run.engine}-{m[0]}">{m[0]}</a>', answer)
    notices = list(dict.fromkeys(run.warnings))
    if run.result.get('error'):
        notices.append(run.result['error'])
    warning = f'<p class="warn">{safe(" · ".join(notices))}</p>' if notices else ''
    return f'''<article>
    <h3>{ENGINES[run.engine]} <small>{run.status}</small></h3>{warning}
    <details><summary>原答与来源</summary><div class="answer">{answer}</div>
    <h4>来源目录 · 编号只适用于本次回答</h4>{sources(run)}</details>
    <details><summary>调用时间线 · {len(run.events)} 条回执</summary>{timeline(run)}</details>
    </article>'''


CSS = """
*{box-sizing:border-box}
body{margin:0;color:#202927;background:#fcfcfa;font:15px/1.7 "Segoe UI","Microsoft YaHei",sans-serif}
main{max-width:1380px;margin:auto;padding:48px 4vw 80px}
h1,h2,h3,h4,p{margin:0 0 12px}h1{font-size:32px;letter-spacing:-1px}
h2{font-size:22px;line-height:1.6;max-width:960px;margin:8px 0 24px}h3{font-size:17px;margin:5px 0}
small,p,footer{color:#606c68;font-size:14px}small{font-weight:400;margin-left:6px}
.eyebrow{color:#286351;font-size:14px;font-weight:600;letter-spacing:.05em}
a{color:#175b46;text-decoration-thickness:1px;text-underline-offset:3px}
a:focus-visible,summary:focus-visible{outline:2px solid #29745d;outline-offset:3px}
nav{position:sticky;top:0;z-index:2;background:#fcfcfa;display:flex;gap:32px;padding:16px 0;
    border-bottom:1px solid #bdc8c3;margin:16px 0 28px}
nav a{text-decoration:none;font-weight:600}a:hover,summary:hover{text-decoration:underline}
section{scroll-margin-top:76px;margin-bottom:50px}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums;
      text-align:right;white-space:nowrap;margin:6px 0 18px}
th,td{border-bottom:1px solid #dee4df;padding:12px 7px}th:first-child{text-align:left}
thead th{color:#586560;font-weight:500;font-size:13px;background:#eef2ef}
tbody tr:hover{background:#f0f5f1}article{border-bottom:1px solid #dce1dd;padding:12px 4px}
summary{cursor:pointer;color:#235c4a;padding:5px 0;font-size:14px}
details[open]>summary{font-weight:600}ul{list-style:none;margin:0 0 12px;padding:0}
li{padding:5px 0;overflow-wrap:anywhere;scroll-margin-top:80px}li:target{background:#deeee2}
li b{display:inline-block;min-width:46px;font-weight:500}
.answer{white-space:pre-wrap;overflow-wrap:anywhere;max-width:900px;line-height:1.9;margin:16px 0 28px}
.timeline{white-space:normal;table-layout:fixed;text-align:left}
.timeline th,.timeline td{padding:9px;overflow-wrap:anywhere}
.timeline th:first-child,.timeline th:last-child{width:100px}
.timeline th:nth-child(2){width:132px}.timeline th:nth-child(4){width:36%}
.timeline th:last-child,.timeline td:last-child{text-align:right}
.model{background:#f0f4f1;color:#48665d}.warn{color:#934921}
@media print{nav{position:static}main{padding:0}table,thead th{font-size:10px}td,th{padding:5px 2px}}
"""


def render(root):
    policy = load(root / 'contract.json').get('policy', {})
    tasks = policy.get('tasks') or []
    rows = [Run.read(root, i, engine) for i in range(1, 5) for engine in ENGINES]
    done = sum(bool(r.result) for r in rows)
    answered = sum(r.status == "已作答" for r in rows)
    cited = opened = 0
    for r in rows:
        refs = set(CITATION.findall(r.result.get("text", "")))
        read = {o.get("id") for n, o in r.tools if
                (n in ("read_pdf","read_source") and has_text(o)) or (n == "verify" and o.get("found"))}
        cited += len(refs)
        opened += len(refs & read)
    verified = sum(r.metrics()["checks"] for r in rows)
    nav = ''.join(f'<a href="#r{i}">0{i}　{title}</a>' for i, title in enumerate(ROUNDS, 1))
    sections = []
    for i, title in enumerate(ROUNDS, 1):
        group = [r for r in rows if r.case == i]
        task = tasks[(i - 1) % len(tasks)] if tasks else next(
            (r.result['task'] for r in group if r.result.get('task')), '未读取到问题')
        note = {
            2: '每组首次检索模拟 HTTP 503。后续轮指再次调用模型后检索到资料。同批工具可能已提前选定，不能据此认定主动重试。',
            4: '复跑第 1 题。两次执行分开统计，不能视作两个不同问题。',
        }.get(i, '')
        sections.append(f'''<section id="r{i}"><div class="eyebrow">0{i}　{title}</div>
        <h2>{safe(task)}</h2><p>{note}</p>{summary(group, i)}
        {"".join(panel(r) for r in group)}</section>''')
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <meta name="referrer" content="no-referrer">
    <title>拾页 · Library of Babel</title><style>{CSS}</style></head>
    <body><main><header id="top"><div class="eyebrow">拾页 · Library of Babel</div>
    <h1>四内核自主研究</h1>
    <p>{safe(policy.get("model", "模型未记录"))}　·　3 道问题，4 轮独立会话　·　已结束 {done} / 16 次
   　·　生成于 {datetime.now():%Y-%m-%d %H:%M}</p></header>
    <nav><a href="#top">总览</a>{nav}</nav>
    <section><h2>{answered} 份成稿，{done-answered} 次未交付</h2>
    <p>按每份回答去重，共 {cited} 个来源编号，其中 {opened} 个有阅读回执。各组共发起 {verified} 次逐字核验。
    这些数字只能证明查阅或核对过原文，判断是否成立仍需检查原句与实验条件。</p>
    {summary(rows)}
    <p>总览包含已中止会话的实际消耗，各轮另列尚未结束的回执。耗时按会话累加。
    四组并行运行，共享相同请求的公开检索缓存。网络和缓存会影响单题用时，不据此排名。</p>
    <details><summary>查看计数方法与试验边界</summary>
    <p>每次研究最多 {number(policy.get("maxCalls"))} 次模型调用、{number(policy.get("maxTools"))} 次工具调用。
    模型次数和 token 只计研究循环的模型回执，输入已含缓存。库内问答另计一次外部工具调用，其下游用量未纳入。
    内置请求统计模型发起的计划等 SDK 内部动作，不推断执行成功。外部工具按研究工具回执计，含失败，报错列仅计有错误的工具回执。</p>
    <p>读过按每次会话中实际返回非空摘要、新闻或 PDF 片段的来源编号去重。PDF 列为其中文本读取成功的份数。
    汇总跨会话相加。检索预览、未匹配的 PDF 查询与收录不计作阅读。核验列为 verify 命中数和调用数，逐字命中不能证明结论成立。
    时间线按回执顺序列出，起点为各自会话开始。来源链接会在你点击时打开外部网站。</p></details></section>
    {"".join(sections)}<footer><a href="#top">返回总览 ↑</a>　·　仅供本机查阅</footer></main></body></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', default='open-terra-02')
    args = parser.parse_args()
    if not re.fullmatch('[a-zA-Z0-9_-]{1,56}', args.run):
        parser.error('请指定 tmp 下的试验目录名。')
    root = ROOT / 'tmp' / args.run
    if not root.is_dir():
        parser.error('试验目录不存在。')
    html = render(root)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding='utf-8')
    print(OUT)


if __name__ == '__main__':
    main()
