const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const vm = require('node:vm');

function load({ fetch, exportsByDirectory = {} }) {
  const source = fs.readFileSync(path.join(__dirname, '../app/real-data.ts'), 'utf8').replace('import "server-only";', '');
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
  const exports = {};
  const virtualFs = {
    readdir: async directory => Object.keys(exportsByDirectory[directory] || {}),
    readFile: async file => JSON.stringify(exportsByDirectory[path.dirname(file)][path.basename(file)]),
  };
  const metricsSource = fs.readFileSync(path.join(__dirname, '../app/observation-metrics.ts'), 'utf8');
  const metrics = {};
  vm.runInNewContext(ts.transpileModule(metricsSource, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText, { exports: metrics, require, Number, Object });
  const customRequire = name => name === './observation-metrics' ? metrics : name === 'node:path' ? path.posix : name === 'node:fs/promises' ? virtualFs : name === 'next/headers' ? { cookies: async () => ({ get: () => undefined }) } : name === './dashboard-data' ? { getLangfuseConnection: () => ({ base: new URL('https://example.test'), headers: {} }), dateRange: () => ({}) } : require(name);
  vm.runInNewContext(js, { exports, require: customRequire, process: { cwd: () => '/workspace/evaluation-web' }, fetch, URL, AbortSignal, Date, Intl, Map, Set, Number, Array, JSON });
  return exports;
}
const range = { start: new Date('2026-11-20T00:00:00Z'), end: new Date('2026-11-30T00:00:00Z') };
const obs = { id: 'o1', traceId: 't1', sessionId: 's1', startTime: '2026-11-22T00:00:00Z', type: 'GENERATION', name: 'llm_request', model: 'model', totalCost: 0.1 };

test('Cloud のページングを読み、会話内容を要求しない', async () => {
  const calls = [];
  const lib = load({ fetch: async url => { calls.push(url); return { ok: true, json: async () => ({ data: url.searchParams.has('cursor') ? [] : [obs], meta: url.searchParams.has('cursor') ? {} : { cursor: 'next' } }) }; } });
  const result = await lib.getObservations(range);
  assert.equal(result.source, 'Langfuse Cloud');
  assert.equal(result.data.length, 1);
  assert.equal(calls.length, 2);
  assert.equal(calls[0].searchParams.get('fields').includes('io'), false);
  assert.equal(lib.groupTraces(result.data)[0].cost, 0.1);
});

test('接続失敗時は export の重複を除いて使用する', async () => {
  const { sessionId, ...withoutSession } = obs;
  const session = { session_id: 's1', traces: [{ observations: [withoutSession] }] };
  const trace = { trace_id: 't1', session_id: 's1', observations: [obs], scores: [{ id: 'sc1', name: 'text.conv.task_completion', value: 0.8, dataType: 'NUMERIC', timestamp: obs.startTime }] };
  const lib = load({ fetch: async () => { throw Error('offline'); }, exportsByDirectory: {
    '/workspace/export': { '2026_langfuse_session_s1.json': session },
    '/workspace/export/trace_evals': { '2026_langfuse_trace_t1.json': trace },
  } });
  const result = await lib.getObservations(range);
  assert.equal(result.source, 'ローカル export');
  assert.equal(result.data.length, 1);
  assert.equal(result.data[0].sessionId, 's1');
  const scores = await lib.getScores(range);
  assert.equal(scores.source, 'ローカル export');
  assert.equal(lib.scoreTrace(scores.data[0]), 't1');
  assert.equal((await lib.getObservations(range, { traceId: 'missing' })).data.length, 0);
});

test('Cloud が空でもローカルの古いデータに切り替えない', async () => {
  const lib = load({ fetch: async () => ({ ok: true, json: async () => ({ data: [], meta: {} }) }), exportsByDirectory: { '/workspace/export': { '2026_langfuse_session_s1.json': { session_id: 's1', traces: [{ observations: [obs] }] } } } });
  const result = await lib.getObservations(range);
  assert.equal(result.source, 'Langfuse Cloud');
  assert.equal(result.data.length, 0);
});

test('入力・出力コストを補完し、別セッションは除外する', async () => {
  const data = [{ ...obs, totalCost: null, inputCost: 0.003, outputCost: 0.002 }, { ...obs, id: 'o2', sessionId: 'other', traceId: 'other', totalCost: 9 }];
  const lib = load({ fetch: async () => ({ ok: true, json: async () => ({ data, meta: {} }) }) });
  const result = await lib.getObservations(range, { sessionId: 's1' });
  assert.equal(result.data.length, 1);
  assert.equal(lib.groupTraces(result.data)[0].cost, 0.005);
});
