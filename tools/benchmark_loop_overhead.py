"""Offline, fixed-decision benchmark of the three installed research loops.

Run from the repository root with python tools/benchmark_loop_overhead.py --save.
Only the synthetic tool receipts below are replayed. There is no network, model,
browser, database or user workspace access.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import shutil
from statistics import mean, median
import subprocess
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import agent_loop, sdk_bridge


ENGINES = ('native', 'pi', 'dsh')
STEPS = (
    ('search', 'synthetic query', '候选 A、B、C'),
    ('select', 'B', '已选择 B'),
    ('extract', '', '合成摘要\n' + '仅供离线回放。' * 64),
    ('import', '', '已模拟收录 B'),
    ('ask', '', '模拟回答一'),
    ('followup', '', '模拟回答二'),
    ('catalog', '', '模拟分类记录'),
    ('audit', '', '模拟核对记录 ' + ','.join(str(i) for i in range(1, 27))),
)
ACTIONS = [name for name, _, _ in STEPS]
RECEIPTS = {(name, arg): text for name, arg, text in STEPS}
EXPECTED = [{'action': name, 'argument': arg, 'observation': text} for name, arg, text in STEPS]
END = {'action': 'finish', 'argument': '回放完成'}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def decide(history):
    if len(history) == len(STEPS):
        return END
    action, argument, _ = STEPS[len(history)]
    return {'action': action, 'argument': argument}


def execute(action, argument):
    return RECEIPTS[(action, argument)]


def replay(engine):
    start = perf_counter_ns()
    result = agent_loop.run(engine, '合成研究任务', ACTIONS, decide, execute, max_turns=9)
    elapsed = perf_counter_ns() - start
    require(
        result == {'history': EXPECTED, 'tools': 8, 'turns': 9, 'text': END['argument']},
        f'{engine}: replay diverged',
    )
    return elapsed / 1_000_000


def correction(engine):
    calls = []

    def policy(history):
        if not history:
            return {'action': 'search', 'argument': 'primary'}
        last = history[-1]['observation']
        if last == 'no_match':
            return {'action': 'search', 'argument': 'alternate'}
        if last == 'found':
            return {'action': 'import', 'argument': 'item'}
        require(last == 'saved', 'Unexpected observation')
        return END

    def tool(action, argument):
        calls.append((action, argument))
        return {
            ('search', 'primary'): 'no_match',
            ('search', 'alternate'): 'found',
            ('import', 'item'): 'saved',
        }[(action, argument)]

    result = agent_loop.run(engine, '合成纠错任务', ['search', 'import'], policy, tool, max_turns=4)
    require(
        calls == [('search', 'primary'), ('search', 'alternate'), ('import', 'item')]
        and result['text'] == END['argument']
        and result['turns'] == 4
        and result['tools'] == 3,
        f'{engine}: correction diverged',
    )
    return {'corrections': 1, 'simulatedWrites': 1, 'turns': result['turns']}


class WriteInterrupted(Exception):
    pass


def interruption(engine, fail_after_write):
    writes = []
    decisions = []

    def repeat(history):
        decisions.append(len(history))
        return {'action': 'import', 'argument': 'item'}

    def simulate(action, arg):
        writes.append((action, arg))
        if fail_after_write:
            raise WriteInterrupted
        return 'saved'

    try:
        agent_loop.run(engine, '合成中断任务', ['import'], repeat, simulate, max_turns=2)
    except WriteInterrupted:
        require(fail_after_write and decisions == [0], f'{engine}: unexpected error path')
    except RuntimeError as error:
        require(
            not fail_after_write and decisions == [0, 1] and '轮次上限' in str(error),
            f'{engine}: unexpected failure instead of budget exhaustion',
        )
    else:
        raise AssertionError(f'{engine}: task did not stop')
    require(writes == [('import', 'item')], f'{engine}: repeated simulated write')
    return {'decisions': len(decisions), 'simulatedWrites': len(writes), 'stopped': True}


def versions():
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is required for the SDK comparison')
    result = {
        'python': platform.python_version(),
        'platform': platform.system() + ' ' + platform.machine(),
        'node': subprocess.check_output(
            [node, '--version'], timeout=3, env=sdk_bridge.environment(), text=True
        ).strip(),
    }
    for engine, name in [('pi', '@earendil-works/pi-agent-core'), ('dsh', '@deepseek-ai/dsh-agent-loop')]:
        package = ROOT / f'{engine}-runtime' / 'node_modules' / name / 'package.json'
        result[name] = json.loads(package.read_bytes())['version']
    return result


def benchmark():
    environment = versions()
    durations = {engine: [] for engine in ENGINES}
    for engine in ENGINES:
        replay(engine)
    orders = []
    for i in range(9):
        shift = i % len(ENGINES)
        order = ENGINES[shift:] + ENGINES[:shift]
        orders.append(order)
        for engine in order:
            durations[engine].append(replay(engine))
    results = {}
    for engine, samples in durations.items():
        results[engine] = {
            'elapsedMs': {
                key: round(calc(samples), 4)
                for key, calc in [('min', min), ('median', median), ('mean', mean), ('max', max)]
            },
            'samplesMs': [round(value, 4) for value in samples],
            'correction': correction(engine),
            'afterWriteException': interruption(engine, True),
            'turnLimit': interruption(engine, False),
        }
    return {
        'environment': environment,
        'protocol': {
            'warmupsPerEngine': 1,
            'timedRunsPerEngine': 9,
            'orders': orders,
            'scriptedTools': ACTIONS,
            'turns': 9,
            'scope': 'agent_loop.run wall time including SDK dependency check, startup, callbacks and exit',
            'exclusions': 'No live model, network, browser or storage. Recovery and stop probes are untimed.',
        },
        'results': results,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--save', action='store_true', help='Also write tmp/loop-overhead.json')
    args = parser.parse_args()
    report = json.dumps(benchmark(), indent=2) + '\n'
    if args.save:
        path = ROOT / 'tmp' / 'loop-overhead.json'
        path.parent.mkdir(exist_ok=True)
        path.write_text(report, encoding='utf-8')
    sys.stdout.write(report)
