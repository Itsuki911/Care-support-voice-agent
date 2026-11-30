const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../app/evaluations/evaluation-cost.ts'), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
const exportsObject = {};
vm.runInNewContext(js, { exports: exportsObject, require, Map, Number });
const cost = exportsObject.evaluationCost;
const score = (id, value) => ({ metadata: { evaluation_run_id: id, evaluation_cost_usd: value } });

test('各評価実行の費用を重複せず集計する', () => {
  assert.equal(cost([score('one', .01), score('one', .01), score('two', .02)]), .03);
  assert.equal(cost([score('free', 0)]), 0);
});
test('未計測や矛盾した費用は合計を表示しない', () => {
  assert.equal(cost([score('one', .01), { metadata: {} }]), null);
  assert.equal(cost([score('one', .01), score('one', .02)]), null);
  assert.equal(cost([]), null);
});
