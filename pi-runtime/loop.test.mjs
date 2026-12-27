import { spawn } from 'node:child_process';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
test('real Pi tool loop and observations', async () => {
  const p = spawn(process.execPath, [fileURLToPath(new URL('./loop.mjs', import.meta.url))], {
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  const lines = createInterface({ input: p.stdout })[Symbol.asyncIterator]();
  const send = (x) => p.stdin.write(JSON.stringify(x) + '\n');
  const get = async () => JSON.parse((await lines.next()).value);
  send({ type: 'start', task: '问题', actions: ['search'], maxTurns: 2 });
  assert.deepEqual(await get(), { type: 'model' });
  send({ type: 'decision', action: 'search', argument: '多行\n文本' });
  assert.deepEqual(await get(), { type: 'tool', action: 'search', argument: '多行\n文本' });
  send({ type: 'observation', text: '观察' });
  assert.deepEqual(await get(), { type: 'model' });
  send({ type: 'decision', action: 'finish', argument: '完成' });
  assert.deepEqual(await get(), { type: 'done', text: '完成', turns: 2, tools: 1 });
  p.stdin.end();
  assert.equal(await new Promise((r) => p.on('close', r)), 0);
});
test('invalid action emits sanitized error', async () => {
  const p = spawn(process.execPath, [fileURLToPath(new URL('./loop.mjs', import.meta.url))], {
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  const lines = createInterface({ input: p.stdout })[Symbol.asyncIterator]();
  const send = (x) => p.stdin.write(JSON.stringify(x) + '\n');
  send({ type: 'start', task: 'secret', actions: ['search'], maxTurns: 1 });
  assert.equal(JSON.parse((await lines.next()).value).type, 'model');
  send({ type: 'decision', action: 'bad', argument: 'secret' });
  assert.deepEqual(JSON.parse((await lines.next()).value), { type: 'error' });
  assert.notEqual(await new Promise((r) => p.on('close', r)), 0);
});
