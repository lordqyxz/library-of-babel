import { Agent } from '@earendil-works/pi-agent-core';
import { createAssistantMessageEventStream } from '@earendil-works/pi-ai';
import { createInterface } from 'node:readline';
const MAX = 4 * 1024 * 1024;
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const iterator = lines[Symbol.asyncIterator]();
let timer;
function arm() {
  clearTimeout(timer);
  timer = setTimeout(() => fail(), 600000);
  timer.unref();
}
function fail() {
  process.stdout.write('{"type":"error"}\n', () => process.exit(1));
}
function send(value) {
  const s = JSON.stringify(value);
  if (Buffer.byteLength(s) > MAX) throw Error();
  process.stdout.write(s + '\n');
}
async function read() {
  arm();
  const v = await iterator.next();
  clearTimeout(timer);
  if (v.done || Buffer.byteLength(v.value) > MAX) throw Error();
  return JSON.parse(v.value);
}
try {
  const req = await read();
  if (
    req.type !== 'start' ||
    typeof req.task !== 'string' ||
    !Array.isArray(req.actions) ||
    !req.actions.length ||
    req.actions.some((x) => typeof x !== 'string' || !x || x === 'finish') ||
    new Set(req.actions).size !== req.actions.length ||
    !Number.isInteger(req.maxTurns) ||
    req.maxTurns < 1 ||
    req.maxTurns > 64
  )
    throw Error();
  let turns = 0,
    tools = 0,
    lastObservation,
    final,
    ended = false,
    failed = false;
  const step = {
    name: 'step',
    label: 'Step',
    description: 'Execute one approved action',
    parameters: {
      type: 'object',
      properties: { action: { type: 'string' }, argument: { type: 'string' } },
      required: ['action', 'argument'],
      additionalProperties: false,
    },
    execute: async (_id, p) => {
      if (!req.actions.includes(p.action) || typeof p.argument !== 'string') {
        failed = true;
        throw Error();
      }
      send({ type: 'tool', action: p.action, argument: p.argument });
      const obs = await read();
      if (obs.type !== 'observation' || typeof obs.text !== 'string') {
        failed = true;
        throw Error();
      }
      tools++;
      lastObservation = obs.text;
      return { content: [{ type: 'text', text: obs.text }], details: null };
    },
  };
  const agent = new Agent({
    initialState: { tools: [step] },
    streamFn: async (_model, context) => {
      if (++turns > req.maxTurns) {
        failed = true;
        throw Error();
      }
      if (lastObservation !== undefined) {
        const result = context.messages.at(-1);
        if (
          result?.role !== 'toolResult' ||
          result.isError ||
          result.content?.length !== 1 ||
          result.content[0].type !== 'text' ||
          result.content[0].text !== lastObservation
        ) {
          failed = true;
          throw Error();
        }
        lastObservation = undefined;
      }
      send({ type: 'model' });
      const decision = await read();
      if (
        decision.type !== 'decision' ||
        typeof decision.action !== 'string' ||
        typeof decision.argument !== 'string' ||
        (decision.action !== 'finish' && !req.actions.includes(decision.action))
      ) {
        failed = true;
        throw Error();
      }
      const finish = decision.action === 'finish';
      if (finish) final = decision.argument;
      const content = finish
        ? [{ type: 'text', text: final }]
        : [
            {
              type: 'toolCall',
              id: `step-${turns}`,
              name: 'step',
              arguments: { action: decision.action, argument: decision.argument },
            },
          ];
      const message = {
        role: 'assistant',
        content,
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
        stopReason: finish ? 'stop' : 'toolUse',
        timestamp: Date.now(),
      };
      const stream = createAssistantMessageEventStream();
      stream.push({ type: 'done', reason: message.stopReason, message });
      return stream;
    },
  });
  agent.subscribe((event) => {
    if (event.type === 'agent_end') {
      ended = true;
      const last = event.messages.at(-1);
      if (
        last?.role !== 'assistant' ||
        last.stopReason !== 'stop' ||
        last.content.length !== 1 ||
        last.content[0].type !== 'text' ||
        last.content[0].text !== final
      )
        failed = true;
    }
  });
  await agent.prompt(req.task);
  if (failed || !ended || typeof final !== 'string' || turns !== tools + 1) throw Error();
  send({ type: 'done', text: final, turns, tools });
  lines.close();
  clearTimeout(timer);
} catch {
  lines.close();
  clearTimeout(timer);
  fail();
}
