// DSH owns the session, turn loop and native tool dispatch. Only the host can
// reach a model or perform a research action. One process serves one session.
import { writeSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { Context } from '@deepseek-ai/cordis';
import AgentRegistry from '@deepseek-ai/dsh-agent';
import Loop from '@deepseek-ai/dsh-agent-loop';
import Llm, { LlmAdapter, createUserMessage } from '@deepseek-ai/dsh-llm';
import SessionStore from '@deepseek-ai/dsh-session';
import Projections from '@deepseek-ai/dsh-session-projection';
import Prompt from '@deepseek-ai/dsh-system-prompt';
import Tools, { assertObjectJsonSchema, validateJsonSchemaValue } from '@deepseek-ai/dsh-tools';

const lineLimit = 4 * 1024 * 1024;
function fail() {
  // DSH can return a thrown tool exception to the next model call. A broken
  // host protocol must instead stop the session without echoing its contents.
  writeSync(2, 'DSH open loop failed\n');
  process.exit(1);
}

async function* records() {
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let parts = [], size = 0;
  for await (const chunk of process.stdin) {
    let start = 0;
    while (start < chunk.length) {
      const end = chunk.indexOf(10, start);
      const part = chunk.subarray(start, end === -1 ? chunk.length : end);
      size += part.length;
      if (size > lineLimit) fail();
      parts.push(part);
      if (end === -1) break;
      const line = Buffer.concat(parts, size);
      parts = [];
      size = 0;
      start = end + 1;
      yield JSON.parse(decoder.decode(line));
    }
  }
}

const lines = records();
process.stdout.on('error', fail);
function send(value) {
  const line = JSON.stringify(value);
  if (Buffer.byteLength(line) > lineLimit) fail();
  process.stdout.write(line + '\n');
}

// Keep each request and its matching reply together, including across tools.
let channel = Promise.resolve();
function exchange(type, request) {
  channel = channel.then(async () => {
    const timer = setTimeout(fail, 600_000);
    try {
      if (request) send(request);
      const { value } = await lines.next();
      if (value?.type !== type) fail();
      return value;
    } finally {
      clearTimeout(timer);
    }
  }).catch(fail);
  return channel;
}

function modelRequest({ messages, toolHistory }) {
  const request = { type: 'model', system: '', messages: [], tools: toolHistory.tools };
  for (const { role, content, isError, toolCallId } of messages) {
    if (isError || !['system', 'user', 'assistant', 'tool'].includes(role)) fail();
    const entry = { role, text: '' };
    for (const block of content) {
      if (block.type === 'text') entry.text += block.text;
      else if (role === 'assistant' && block.type === 'tool-call') {
        (entry.calls ??= []).push({ id: block.id, name: block.name, arguments: JSON.parse(block.arguments) });
      } else fail();
    }
    if (role === 'system') request.system = entry.text;
    else {
      if (role === 'tool') entry.callId = toolCallId;
      request.messages.push(entry);
    }
  }
  return request;
}

async function main() {
  const { task, system, tools, maxCalls } = await exchange('start');
  if (
    typeof task !== 'string' || !task.trim() || typeof system !== 'string' ||
    !Array.isArray(tools) || !Number.isSafeInteger(maxCalls) || maxCalls < 1
  ) fail();

  const ctx = new Context();
  for (const [plugin, config] of [
    [AgentRegistry],
    [SessionStore],
    [Projections],
    [Prompt, { includeHarnessIdentity: false, includeRuntimeContext: false }],
    [Tools, { mode: 'native' }],
    [Llm],
    [Loop, { maxParallelToolCalls: 1 }],
  ])
    ctx.plugin(plugin, config ?? {});
  for (let i = 0; i < 200 && !ctx.get('agentLoop'); i++) await sleep(10);
  if (!ctx.get('agentLoop')) fail();
  ctx.systemPrompt.section({ name: 'host', order: 0, text: system, interpolate: false, complete: true });

  const schemas = new Map();
  for (const { name, description, parameters } of tools) {
    assertObjectJsonSchema(parameters);
    if (
      typeof name !== 'string' || !name.trim() || schemas.has(name) || typeof description !== 'string' ||
      parameters.properties?.query?.type !== 'string' || Object.keys(parameters.properties).length !== 1 ||
      parameters.required?.length !== 1 || parameters.required[0] !== 'query'
    ) fail();
    schemas.set(name, parameters);
    // Register raw JSON Schema so DSH keeps the host's additionalProperties
    // setting when assembling the model's native tool definitions.
    ctx.tools.register({
      name, description, parameters,
      output: {
        schema: { type: 'string' },
        render: (_args, text) => [{ type: 'text', text }],
      },
      isConcurrencySafe: () => false,
      async execute({ query }) {
        const { text } = await exchange('observation', { type: 'tool', name, query });
        if (typeof text !== 'string') fail();
        return text;
      },
    });
  }

  let requests = 0;
  class HostAdapter extends LlmAdapter {
    async *stream(options) {
      if (++requests > maxCalls) fail();
      const { text, calls } = await exchange('reply', modelRequest(options));
      if (typeof text !== 'string' || !Array.isArray(calls) || (calls.length && requests === maxCalls)) fail();
      // Validate the whole batch before allowing DSH to dispatch any of it.
      const ids = new Set();
      for (const { id, name, arguments: args } of calls) {
        if (
          typeof id !== 'string' || !id.trim() || ids.has(id) || !schemas.has(name) ||
          validateJsonSchemaValue(schemas.get(name), args).length || Object.keys(args).length !== 1
        ) fail();
        ids.add(id);
      }
      let index = 0;
      if (text || !calls.length) {
        yield { type: 'block-start', index, blockType: 'text' };
        yield { type: 'text-delta', index, text };
        yield { type: 'block-end', index, block: { type: 'text', text } };
        index++;
      }
      for (const { id, name, arguments: args } of calls) {
        const raw = JSON.stringify(args);
        yield { type: 'block-start', index, blockType: 'tool-call' };
        yield { type: 'tool-call-delta', index, id, name, argumentsDelta: raw };
        yield { type: 'block-end', index, block: { type: 'tool-call', id, name, arguments: raw } };
        index++;
      }
      yield { type: 'finish', reason: { kind: calls.length ? 'tool-calls' : 'stop' } };
    }
  }

  ctx.llm.registerAdapter(['host'], new HostAdapter());
  const handle = await ctx.agents.create({
    sessionId: 'open-research',
    agentOptions: { provider: 'host', model: 'host' },
  });
  handle.agent.followup(createUserMessage({ content: [{ type: 'text', text: task }], source: { kind: 'user' } }));
  await handle.agent.whenIdle();
  const last = handle.agent.session.deriveMessages().at(-1);
  if (last?.role !== 'assistant' || last.content.length !== 1 || last.content[0].type !== 'text') fail();
  await handle.dispose();
  send({ type: 'done', text: last.content[0].text });
  process.stdin.destroy();
}

main().catch(fail);
