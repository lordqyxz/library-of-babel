import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./open.mjs', import.meta.url));
const parameters = {
  type: 'object',
  properties: { query: { type: 'string' } },
  required: ['query'],
  additionalProperties: false,
};
const start = {
  type: 'start',
  task: '比较两份资料\n保留区别',
  system: '仅使用已授权的工具。',
  tools: [
    { name: 'search', description: '查找资料', parameters },
    { name: 'read', description: '读取某条资料', parameters },
  ],
  maxCalls: 3,
};
const user = { role: 'user', text: start.task };
const model = (...history) => ({
  type: 'model',
  system: start.system,
  messages: [user, ...history],
  tools: start.tools,
});
const call = (id, name, query) => ({ id, name, arguments: { query } });

function host(t) {
  const child = spawn(process.execPath, [script], { stdio: 'pipe', timeout: 15_000 });
  t.after(() => {
    if (child.exitCode === null) child.kill();
  });
  const closed = once(child, 'close');
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  let stderr = '';
  child.stderr.setEncoding('utf8').on('data', (chunk) => (stderr += chunk));
  const expect = async (expected) => assert.deepEqual(JSON.parse((await lines.next()).value), expected);
  return {
    send: (value) => child.stdin.write(JSON.stringify(value) + '\n'),
    write: (bytes) => child.stdin.write(bytes),
    expect,
    async finish(result) {
      await expect(result ?? { type: 'error' });
      child.stdin.end();
      assert.deepEqual(await closed, [result ? 0 : 1, null]);
      assert.equal((await lines.next()).done, true);
      assert.equal(stderr, '');
    },
  };
}

test('Pi keeps assistant text, multiple calls, and paired observations across turns', async (t) => {
  const h = host(t);
  h.send(start);
  await h.expect(model());
  const first = {
    text: '先读甲，再找乙。',
    calls: [call('a', 'read', '甲\n📄'), call('b', 'search', '乙')],
  };
  h.send({ type: 'reply', ...first });
  await h.expect({ type: 'tool', name: 'read', query: '甲\n📄' });
  h.send({ type: 'observation', text: '甲的原文\n第二行' });
  await h.expect({ type: 'tool', name: 'search', query: '乙' });
  h.send({ type: 'observation', text: '找到乙' });
  const history = [
    { role: 'assistant', ...first },
    { role: 'tool', text: '甲的原文\n第二行', callId: 'a' },
    { role: 'tool', text: '找到乙', callId: 'b' },
  ];
  await h.expect(model(...history));
  const second = { text: '', calls: [call('c', 'read', '乙')] };
  h.send({ type: 'reply', ...second });
  await h.expect({ type: 'tool', name: 'read', query: '乙' });
  h.send({ type: 'observation', text: '乙的原文' });
  await h.expect(
    model(...history, { role: 'assistant', ...second }, { role: 'tool', text: '乙的原文', callId: 'c' }),
  );
  h.send({ type: 'reply', text: '对照完成。', calls: [] });
  await h.finish({ type: 'done', text: '对照完成。' });
});

test('a direct final response requires no tool calls', async (t) => {
  const h = host(t);
  h.send({ ...start, maxCalls: 1 });
  await h.expect(model());
  h.send({ type: 'reply', text: '资料不足。', calls: [] });
  await h.finish({ type: 'done', text: '资料不足。' });
});

test('invalid observation aborts the batch before a second tool request', async (t) => {
  const h = host(t);
  h.send(start);
  await h.expect(model());
  h.send({ type: 'reply', text: '', calls: [call('a', 'read', '甲'), call('b', 'read', '乙')] });
  await h.expect({ type: 'tool', name: 'read', query: '甲' });
  h.send({ type: 'wrong', text: 'private' });
  await h.finish();
});

for (const [reason, calls, maxCalls] of [
  ['unregistered tool', [call('a', 'read', '甲'), call('b', 'unknown', 'private')], 3],
  ['duplicate call id', [call('a', 'search', '甲'), call('a', 'read', '乙')], 3],
  ['non-string query', [call('a', 'search', 1)], 3],
  ['extra argument', [{ id: 'a', name: 'read', arguments: { query: '甲', url: 'private' } }], 3],
  ['no remaining model request', [call('a', 'search', '甲')], 1],
]) {
  test(`rejects a batch without executing any tools: ${reason}`, async (t) => {
    const h = host(t);
    h.send({ ...start, maxCalls });
    await h.expect(model());
    h.send({ type: 'reply', text: 'private', calls });
    await h.finish();
  });
}

test('oversize bytes are rejected before waiting for a newline', async (t) => {
  const h = host(t);
  h.write(Buffer.alloc(4 * 1024 * 1024, 0x20));
  await h.finish();
});

test('a valid observation that makes the next transcript too large is never echoed', async (t) => {
  const h = host(t);
  h.send(start);
  await h.expect(model());
  h.send({ type: 'reply', text: '', calls: [call('a', 'read', '甲')] });
  await h.expect({ type: 'tool', name: 'read', query: '甲' });
  h.send({ type: 'observation', text: '界'.repeat(Math.floor((4 * 1024 * 1024 - 100) / 3)) });
  await h.finish();
});
