import { createInterface } from 'node:readline';
import { Context } from '@deepseek-ai/cordis';
import AgentRegistry from '@deepseek-ai/dsh-agent';
import SessionStore from '@deepseek-ai/dsh-session';
import Projections from '@deepseek-ai/dsh-session-projection';
import Prompt from '@deepseek-ai/dsh-system-prompt';
import Tools from '@deepseek-ai/dsh-tools';
import Llm, { LlmAdapter, createUserMessage } from '@deepseek-ai/dsh-llm';
import Loop from '@deepseek-ai/dsh-agent-loop';

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity })[Symbol.asyncIterator]();
const read = async () => {
  const x = await lines.next();
  if (x.done || x.value.length > 4 * 1024 * 1024) throw Error('input');
  return JSON.parse(x.value);
};
const send = (value) => process.stdout.write(JSON.stringify(value) + '\n');
try {
  const input = await read();
  if (input.type !== 'start' || typeof input.system !== 'string' || typeof input.user !== 'string')
    throw Error('input');
  const ctx = new Context();
  for (const [plugin, config] of [
    [AgentRegistry, {}],
    [SessionStore, {}],
    [Projections, {}],
    [Prompt, { includeHarnessIdentity: false, includeRuntimeContext: false }],
    [Tools, {}],
    [Llm, {}],
    [Loop, {}],
  ])
    ctx.plugin(plugin, config);
  for (let i = 0; i < 200 && !ctx.get('agentLoop'); i++) await new Promise((resolve) => setTimeout(resolve, 10));
  const prompt = ctx.get('systemPrompt'),
    llm = ctx.get('llm'),
    agents = ctx.get('agents');
  if (!prompt || !llm || !agents || !ctx.get('agentLoop')) throw Error('services');
  prompt.section({ name: 'host', order: 0, text: input.system, interpolate: false, complete: true });
  let calls = 0;
  class HostAdapter extends LlmAdapter {
    async *stream(options) {
      if (++calls !== 1 || options.toolHistory.tools.length !== 0) throw Error('unexpected call');
      const content = options.messages.filter((m) => m.role === 'user');
      const systems = options.messages.filter((m) => m.role === 'system');
      if (
        options.messages.length !== content.length + systems.length ||
        content.length !== 1 ||
        content[0].content.length !== 1 ||
        content[0].content[0].text !== input.user ||
        (input.system && (systems.length !== 1 || systems[0].content[0].text !== input.system)) ||
        (!input.system && systems.length)
      )
        throw Error('unexpected request');
      send({ type: 'invoke' });
      const result = await read();
      if (result.type !== 'result' || typeof result.text !== 'string') throw Error('result');
      yield { type: 'block-start', index: 0, blockType: 'text' };
      yield { type: 'text-delta', index: 0, text: result.text };
      yield { type: 'block-end', index: 0, block: { type: 'text', text: result.text } };
      yield { type: 'finish', reason: { kind: 'stop' } };
    }
  }
  llm.registerAdapter(['host'], new HostAdapter());
  const handle = await agents.create({
    sessionId: 'host-session',
    agentOptions: { provider: 'host', model: 'host' },
  });
  handle.agent.followup(
    createUserMessage({ content: [{ type: 'text', text: input.user }], source: { kind: 'user' } }),
  );
  await handle.agent.whenIdle();
  const messages = handle.agent.session.deriveMessages();
  const replies = messages.filter((m) => m.role === 'assistant');
  if (
    calls !== 1 ||
    replies.length !== 1 ||
    replies[0].content.length !== 1 ||
    replies[0].content[0].type !== 'text'
  )
    throw Error('turn');
  const text = replies[0].content[0].text;
  await handle.dispose();
  send({ type: 'done', text, event: 'agent_end' });
  process.stdin.destroy();
} catch {
  process.exitCode = 1;
  process.stdin.destroy();
}
