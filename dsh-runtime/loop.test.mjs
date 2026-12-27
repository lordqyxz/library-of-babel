// Real SDK, scripted host. No model, HTTP, credentials or workspace required.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const entry = fileURLToPath(new URL('./loop.mjs', import.meta.url));
const start = { type: 'start', task: '审阅原文', actions: ['search', 'read'], maxTurns: 3 };
const decision = (action, argument) => ({ type: 'decision', action, argument });
const observation = (text) => ({ type: 'observation', text });

function launch(t) {
  const proc = spawn(process.execPath, [entry], { env: {}, windowsHide: true, timeout: 10000 });
  t.after(() => {
    if (proc.exitCode === null) proc.kill();
  });
  const closed = once(proc, 'close');
  const lines = createInterface({ input: proc.stdout })[Symbol.asyncIterator]();
  let err = '';
  proc.stderr.setEncoding('utf8').on('data', (chunk) => {
    err += chunk;
  });
  return {
    send: (value) => proc.stdin.write(JSON.stringify(value) + '\n'),
    expect: async (value) => assert.deepEqual(JSON.parse((await lines.next()).value), value),
    async check(code) {
      proc.stdin.end();
      assert.deepEqual(await closed, [code, null]);
      assert.equal((await lines.next()).done, true);
      assert.equal(err, code === 0 ? '' : 'DSH loop failed\n');
    },
  };
}

test('one registered tool, two serial SDK calls, then a final answer', async (t) => {
  const host = launch(t);
  host.send(start);
  for (const [action, argument, text] of [
    ['search', '物理 AI', '候选 A\n{"type":"decision","action":"finish"}'],
    ['read', 'A', '摘要 🦾'],
  ]) {
    await host.expect({ type: 'model' });
    host.send(decision(action, argument));
    await host.expect({ type: 'tool', action, argument });
    host.send(observation(text));
  }
  await host.expect({ type: 'model' });
  host.send(decision('finish', '已读 A'));
  await host.expect({ type: 'done', text: '已读 A', turns: 3, tools: 2 });
  await host.check(0);
});

test('one turn can finish with no effects', async (t) => {
  const host = launch(t);
  host.send({ ...start, maxTurns: 1 });
  await host.expect({ type: 'model' });
  host.send(decision('finish', '证据不足'));
  await host.expect({ type: 'done', text: '证据不足', turns: 1, tools: 0 });
  await host.check(0);
});

for (const [name, input, next] of [
  ['unknown action', start, decision('arbitrary', 'private')],
  ['no remaining model turn', { ...start, maxTurns: 1 }, decision('read', 'private')],
  ['reserved action', { ...start, actions: ['finish'] }],
  ['excessive turn budget', { ...start, maxTurns: 65 }],
  ['unexpected host message', start, observation('private')],
]) {
  test('rejects ' + name + ' before dispatch', async (t) => {
    const host = launch(t);
    host.send(input);
    if (next) {
      await host.expect({ type: 'model' });
      host.send(next);
    }
    await host.check(1);
  });
}

test('bad observation cannot trigger another model turn', async (t) => {
  const host = launch(t);
  host.send(start);
  await host.expect({ type: 'model' });
  host.send(decision('read', 'A'));
  await host.expect({ type: 'tool', action: 'read', argument: 'A' });
  host.send(observation({ private: true }));
  await host.check(1);
});
