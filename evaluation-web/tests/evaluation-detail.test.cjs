const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const vm = require('node:vm');

function load() {
  const scores = [
    { id: 'a', name: 'text.conv.quality', value: .8, timestamp: '2026-11-29T00:00:00Z', subject: { kind: 'trace', id: 't1' }, metadata: { passed: true } },
    { id: 'b', name: 'text.conv.quality', value: .2, timestamp: '2026-11-30T00:00:00Z', subject: { kind: 'trace', id: 't2' }, metadata: { passed: false } },
  ];
  const observations = [{ traceId: 't1', sessionId: 's1' }, { traceId: 't2', sessionId: 's2' }];
  const fake = {
    scoreTrace: s => s.subject?.kind === 'trace' ? s.subject.id : undefined,
    getScores: async () => ({ source: 'test', data: scores }),
    getObservations: async (_, filter) => ({ data: observations.filter(o => !filter || (filter.sessionId ? o.sessionId === filter.sessionId : o.traceId === filter.traceId)) }),
  };
  const source = fs.readFileSync(path.join(__dirname, '../app/evaluations/evaluation-data.ts'), 'utf8').replace('import "server-only";', '');
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const exports = {};
  vm.runInNewContext(js, { exports, require: name => name === '../real-data' ? fake : require(name), Map, Set, Promise });
  return exports;
}

test('一覧と詳細は同じセッションのスコアだけを表示する', async () => {
  const api = load(), range = {};
  const groups = await api.getEvaluationGroups(range);
  assert.equal(groups.rows.length, 2);
  const detail = await api.getEvaluationDetail(range, 'session:s1');
  assert.equal(detail.scores.length, 1);
  assert.equal(detail.scores[0].id, 'a');
  assert.equal(detail.scores[0].metadata.passed, true);
  assert.equal(await api.getEvaluationDetail(range, 'session:missing'), null);
});

test('セッション未紐付けのトレース詳細も開ける', async () => {
  const detail = await load().getEvaluationDetail({}, 'trace:t2');
  assert.equal(detail.scores.length, 1);
  assert.equal(detail.scores[0].metadata.passed, false);
});

test('Next.js が URL エンコード済みパラメーターを渡しても正しい評価を取得する', async () => {
  const api = load();
  const key = api.normalizeEvaluationKey('session%3As1');
  assert.equal(key, 'session:s1');
  assert.equal((await api.getEvaluationDetail({}, key)).scores[0].id, 'a');
  assert.equal(api.normalizeEvaluationKey('session:s1'), 'session:s1');
  assert.equal(api.normalizeEvaluationKey('session%3A%zz'), 'session%3A%zz');
});
