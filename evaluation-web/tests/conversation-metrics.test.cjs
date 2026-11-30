const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const vm = require('node:vm');

function load(file, dependencies = {}) {
  const source = fs.readFileSync(path.join(__dirname, '../app', file), 'utf8');
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
  const exports = {};
  vm.runInNewContext(js, { exports, require: name => dependencies[name] || require(name), Map, Set, Number, Object });
  return exports;
}
const metrics = load('observation-metrics.ts');
const { conversationMetrics } = load('conversation-metrics.ts', { './observation-metrics': metrics });
const spans = [
  { id: 'turn', name: 'agent_turn', latency: 2 },
  { id: 'node', name: 'llm_node', parentObservationId: 'turn' },
  { id: 'request', name: 'llm_request', type: 'GENERATION', parentObservationId: 'node', outputUsage: 20, inputCost: .01, outputCost: .02 },
];
const message = { id: 'row', role: 'assistant', trace_id: 'trace', trace_span_id: 'turn' };

test('保存された親スパンと生成リクエストを対応付ける', () => {
  const result = conversationMetrics(message, [message], spans, 'trace');
  assert.equal(result.tokens, 20);
  assert.equal(result.cost, .03);
  assert.equal(result.duration, 2);
});

test('別トレースや複数発言にまたがる曖昧な計測値は紐付けない', () => {
  assert.equal(conversationMetrics(message, [message], spans, 'other'), null);
  assert.equal(conversationMetrics(message, [message, { ...message, id: 'another' }], spans, 'trace'), null);
  assert.equal(conversationMetrics({ ...message, role: 'user' }, [message], spans, 'trace'), null);
});
