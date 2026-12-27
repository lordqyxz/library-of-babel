// DSH owns the turn loop, session projection and tool dispatch. The host owns
// the model connection, permissions and all effects, including browser actions.
import { writeSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { Context } from '@deepseek-ai/cordis';
import AgentRegistry from '@deepseek-ai/dsh-agent';
import Loop from '@deepseek-ai/dsh-agent-loop';
import Llm, { LlmAdapter, createUserMessage } from '@deepseek-ai/dsh-llm';
import SessionStore from '@deepseek-ai/dsh-session';
import Projections from '@deepseek-ai/dsh-session-projection';
import Prompt from '@deepseek-ai/dsh-system-prompt';
import Tools, { defineTool } from '@deepseek-ai/dsh-tools';

function fail() {
  // Protocol failures cannot be recovered as normal tool output or retried.
  writeSync(2, 'DSH loop failed\n');
  process.exit(1);
}

async function* records() {
  let pending = Buffer.alloc(0);
  const decoder = new TextDecoder('utf-8', { fatal: true });
  for await (const chunk of process.stdin) {
    pending = Buffer.concat([pending, chunk]);
    for (;;) {
      const end = pending.indexOf(10);
      if ((end < 0 ? pending.length : end) > 4 * 1024 * 1024) fail();
      if (end < 0) break;
      yield JSON.parse(decoder.decode(pending.subarray(0, end)));
      pending = pending.subarray(end + 1);
    }
  }
}

const lines = records();
const send = (value) => process.stdout.write(JSON.stringify(value) + '\n');
async function read(type) {
  const timer = setTimeout(fail, 600_000);
  try {
    const { value } = await lines.next();
    if (value?.type !== type) fail();
    return value;
  } catch {
    fail();
  } finally {
    clearTimeout(timer);
  }
}

function hasText(message, text) {
  return message.content.length === 1 && message.content[0].type === 'text' && message.content[0].text === text;
}

async function main() {
  const { task, actions, maxTurns } = await read('start');
  if (
    typeof task !== 'string' ||
    !task.trim() ||
    !Array.isArray(actions) ||
    !actions.length ||
    actions.some((a) => typeof a !== 'string' || !a.trim() || a === 'finish') ||
    new Set(actions).size !== actions.length ||
    !Number.isInteger(maxTurns) ||
    maxTurns < 1 ||
    maxTurns > 64
  )
    fail();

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

  let turns = 0,
    tools = 0;
  let expected, lastResult, final;
  ctx.tools.register(
    defineTool({
      name: 'step',
      description: 'Run one authorized research action.',
      parameters: {
        action: { type: 'string', required: true },
        argument: { type: 'string', required: true },
      },
      output: {
        schema: { type: 'string' },
        render: (_args, value) => [{ type: 'text', text: value }],
      },
      isConcurrencySafe: () => false,
      async execute({ action, argument }) {
        if (!expected || action !== expected.action || argument !== expected.argument || tools + 1 !== turns)
          fail();
        expected = undefined;
        send({ type: 'tool', action, argument });
        const { text } = await read('observation');
        if (typeof text !== 'string') fail();
        lastResult = text;
        tools++;
        return text;
      },
    }),
  );

  class HostAdapter extends LlmAdapter {
    async *stream({ messages, toolHistory }) {
      if (
        turns >= maxTurns ||
        expected ||
        tools !== turns ||
        final !== undefined ||
        toolHistory.tools.length !== 1 ||
        toolHistory.tools[0].name !== 'step'
      )
        fail();
      const input = messages.filter((m) => m.role === 'user');
      const results = messages.filter((m) => m.role === 'tool');
      if (input.length !== 1 || !hasText(input[0], task) || results.length !== tools) fail();
      if (
        tools &&
        (results.at(-1).isError ||
          results.at(-1).toolCallId !== 'step-' + tools ||
          !hasText(results.at(-1), lastResult))
      )
        fail();
      turns++;
      send({ type: 'model' });
      const { action, argument } = await read('decision');
      if (typeof argument !== 'string') fail();
      if (action === 'finish') {
        final = argument;
        yield { type: 'block-start', index: 0, blockType: 'text' };
        yield { type: 'text-delta', index: 0, text: final };
        yield { type: 'block-end', index: 0, block: { type: 'text', text: final } };
        yield { type: 'finish', reason: { kind: 'stop' } };
        return;
      }
      if (!actions.includes(action) || turns === maxTurns) fail();
      expected = { action, argument };
      const id = 'step-' + turns;
      const raw = JSON.stringify(expected);
      yield { type: 'block-start', index: 0, blockType: 'tool-call' };
      yield { type: 'tool-call-delta', index: 0, id, name: 'step', argumentsDelta: raw };
      yield { type: 'block-end', index: 0, block: { type: 'tool-call', id, name: 'step', arguments: raw } };
      yield { type: 'finish', reason: { kind: 'tool-calls' } };
    }
  }

  ctx.llm.registerAdapter(['host'], new HostAdapter());
  const handle = await ctx.agents.create({
    sessionId: 'research',
    agentOptions: { provider: 'host', model: 'host' },
  });
  handle.agent.followup(createUserMessage({ content: [{ type: 'text', text: task }], source: { kind: 'user' } }));
  await handle.agent.whenIdle();
  const replies = handle.agent.session.deriveMessages().filter((m) => m.role === 'assistant');
  if (final === undefined || turns !== tools + 1 || replies.length !== turns || !hasText(replies.at(-1), final))
    fail();
  await handle.dispose();
  send({ type: 'done', text: final, turns, tools });
  process.stdin.destroy();
}

main().catch(fail);
