import { Agent } from '@earendil-works/pi-agent-core';
import { createAssistantMessageEventStream } from '@earendil-works/pi-ai';
import { createInterface } from 'node:readline';
const MAX = 4 * 1024 * 1024;
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const iterator = lines[Symbol.asyncIterator]();
async function read() {
  const { value, done } = await iterator.next();
  if (done || Buffer.byteLength(value) > MAX) throw Error('protocol');
  return JSON.parse(value);
}
function send(value) {
  const line = JSON.stringify(value);
  if (Buffer.byteLength(line) > MAX) throw Error('protocol');
  process.stdout.write(line + '\n');
}
try {
  const req = await read();
  if (req.type !== 'start' || typeof req.system !== 'string' || typeof req.user !== 'string')
    throw Error('protocol');
  let count = 0,
    ended = false,
    answer;
  const agent = new Agent({
    initialState: { systemPrompt: req.system, tools: [] },
    streamFn: async (_model, context) => {
      const expected = req.system ? 2 : 1;
      const messages = context.messages;
      const system = req.system ? messages[0] : null;
      const user = messages[expected - 1];
      if (
        messages.length !== expected ||
        (system &&
          (system.role !== 'system' ||
            system.content !== req.system ||
            system.toolsAdded?.length ||
            system.toolsRemoved?.length ||
            system.sections)) ||
        user?.role !== 'user' ||
        !Array.isArray(user.content) ||
        user.content.length !== 1 ||
        user.content[0].type !== 'text' ||
        user.content[0].text !== req.user
      )
        throw Error('protocol');
      if (++count !== 1) throw Error('protocol');
      send({ type: 'invoke' });
      const result = await read();
      if (result.type !== 'result' || typeof result.text !== 'string') throw Error('protocol');
      answer = result.text;
      const stream = createAssistantMessageEventStream();
      const message = {
        role: 'assistant',
        content: [{ type: 'text', text: answer }],
        api: 'unknown',
        provider: 'unknown',
        model: 'unknown',
        usage: {
          input: 0,
          output: 0,
          cacheRead: 0,
          cacheWrite: 0,
          totalTokens: 0,
          cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
        },
        stopReason: 'stop',
        timestamp: Date.now(),
      };
      stream.push({ type: 'done', reason: 'stop', message });
      return stream;
    },
  });
  agent.subscribe((event) => {
    if (event.type === 'agent_end') {
      if (ended) throw Error('protocol');
      ended = true;
      const replies = event.messages.filter((m) => m.role === 'assistant');
      if (
        replies.length !== 1 ||
        replies[0].stopReason !== 'stop' ||
        replies[0].content.length !== 1 ||
        replies[0].content[0].type !== 'text' ||
        replies[0].content[0].text !== answer
      )
        throw Error('protocol');
    }
  });
  await agent.prompt(req.user);
  if (!ended || count !== 1 || typeof answer !== 'string') throw Error('protocol');
  send({ type: 'done', text: answer, event: 'agent_end' });
  lines.close();
} catch {
  try {
    send({ type: 'error' });
  } catch {}
  process.exitCode = 1;
  lines.close();
}
