import { Agent } from '@earendil-works/pi-agent-core';
import {
  contentText,
  createAssistantMessageEventStream,
  getCurrentSystemPrompt,
  getCurrentTools,
} from '@earendil-works/pi-ai';

const MAX = 4 * 1024 * 1024;
process.stdout.on('error', () => process.exit(1));

// Limit bytes before buffering a full line, including when a peer omits the newline.
async function* readLines() {
  const line = Buffer.allocUnsafe(MAX);
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let size = 0;
  for await (const chunk of process.stdin) {
    let start = 0;
    while (start < chunk.length) {
      const lf = chunk.indexOf(10, start);
      const end = lf < 0 ? chunk.length : lf;
      if (size + end - start >= MAX) throw Error();
      size += chunk.copy(line, size, start, end);
      if (lf < 0) break;
      yield JSON.parse(decoder.decode(line.subarray(0, size)));
      size = 0;
      start = lf + 1;
    }
  }
}

const input = readLines();
async function read() {
  let timer;
  try {
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(reject, 600_000, Error());
    });
    const { done, value } = await Promise.race([input.next(), timeout]);
    if (done) throw Error();
    return value;
  } finally {
    clearTimeout(timer);
  }
}

function send(message) {
  const line = JSON.stringify(message) + '\n';
  if (Buffer.byteLength(line) > MAX) throw Error();
  process.stdout.write(line);
}

function register({ name, description, parameters }) {
  if (
    typeof name !== 'string' ||
    !name.trim() ||
    typeof description !== 'string' ||
    parameters?.type !== 'object' ||
    parameters.properties?.query?.type !== 'string' ||
    Object.keys(parameters.properties).length !== 1 ||
    !Array.isArray(parameters.required) ||
    parameters.required.length !== 1 ||
    parameters.required[0] !== 'query'
  )
    throw Error();
  return {
    name,
    label: name,
    description,
    parameters,
    async execute(_id, { query }) {
      send({ type: 'tool', name, query });
      const observation = await read();
      if (observation.type !== 'observation' || typeof observation.text !== 'string') throw Error();
      return { content: [{ type: 'text', text: observation.text }], details: null };
    },
  };
}

function serializeMessage({ role, content, toolCallId, isError }) {
  const text = contentText(content);
  if (role === 'user') return { role, text };
  if (role === 'toolResult' && !isError) return { role: 'tool', text, callId: toolCallId };
  if (role !== 'assistant') throw Error();
  const calls = content
    .filter((block) => block.type === 'toolCall')
    .map(({ id, name, arguments: args }) => ({ id, name, arguments: args }));
  return { role, text, calls };
}

function replyStream(model, reply, tools) {
  if (reply.type !== 'reply' || typeof reply.text !== 'string' || !Array.isArray(reply.calls))
    throw Error();
  const ids = new Set();
  const content = [{ type: 'text', text: reply.text }];
  for (const { id, name, arguments: args } of reply.calls) {
    if (
      typeof id !== 'string' ||
      !id.trim() ||
      ids.has(id) ||
      !tools.some((tool) => tool.name === name) ||
      typeof args?.query !== 'string' ||
      Object.keys(args).length !== 1
    )
      throw Error();
    ids.add(id);
    content.push({ type: 'toolCall', id, name, arguments: args });
  }
  const message = {
    role: 'assistant',
    content,
    api: model.api,
    provider: model.provider,
    model: model.id,
    usage: {
      input: 0,
      output: 0,
      cacheRead: 0,
      cacheWrite: 0,
      totalTokens: 0,
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
    },
    stopReason: reply.calls.length ? 'toolUse' : 'stop',
    timestamp: Date.now(),
  };
  const stream = createAssistantMessageEventStream();
  stream.push({ type: 'done', reason: message.stopReason, message });
  return stream;
}

try {
  const start = await read();
  if (
    start.type !== 'start' ||
    typeof start.task !== 'string' ||
    typeof start.system !== 'string' ||
    !Array.isArray(start.tools) ||
    new Set(start.tools.map((tool) => tool.name)).size !== start.tools.length ||
    !Number.isSafeInteger(start.maxCalls) ||
    start.maxCalls < 1
  )
    throw Error();
  let remaining = start.maxCalls;
  const agent = new Agent({
    initialState: { systemPrompt: start.system, tools: start.tools.map(register) },
    // There is no request id on the host's observation. Keep each exchange exclusive.
    toolExecution: 'sequential',
    streamFn: async (model, { messages }) => {
      if (remaining-- <= 0) throw Error();
      const tools = getCurrentTools(messages);
      send({
        type: 'model',
        system: getCurrentSystemPrompt(messages),
        messages: messages.filter((m) => m.role !== 'system').map(serializeMessage),
        tools,
      });
      const reply = await read();
      if (!remaining && reply.calls?.length) throw Error();
      return replyStream(model, reply, tools);
    },
  });
  agent.subscribe((event) => {
    // Pi normally records failed tools as model-visible observations. A broken
    // host exchange must instead stop the whole batch before any further I/O.
    if (event.type === 'tool_execution_end' && event.isError) throw Error();
  });
  await agent.prompt(start.task);
  const last = agent.state.messages.at(-1);
  if (last?.role !== 'assistant' || last.stopReason !== 'stop') throw Error();
  send({ type: 'done', text: contentText(last.content) });
} catch {
  process.exitCode = 1;
  send({ type: 'error' });
} finally {
  process.stdin.destroy();
}
