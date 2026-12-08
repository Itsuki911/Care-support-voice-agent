const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../app/costs/cost-calc.ts"), "utf8");
const js = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const exportsObject = {};
vm.runInNewContext(js, { exports: exportsObject, require, Map, Set, Number, Date, Intl, Math });

const { aggregateMonthlyCosts, estimateCostFromTokens, DEFAULT_PRICES } = exportsObject;

test("月単位で Voice Agent / DeepEval / Insights のコストを合算・内訳集計する", () => {
  const entries = [
    {
      id: "obs:1",
      timestamp: "2026-12-07T13:15:00Z", // 2026-12-07 22:15 JST
      category: "voice_llm",
      model: "anthropic/claude-haiku-5.5",
      costUsd: 0.05,
      inputTokens: 40000,
      outputTokens: 2000,
      source: "estimated",
    },
    {
      id: "obs:2",
      timestamp: "2026-12-07T13:18:00Z",
      category: "voice_memory",
      model: "anthropic/claude-haiku-5.5",
      costUsd: 0.01,
      inputTokens: 1000,
      outputTokens: 200,
      source: "measured",
    },
    {
      id: "deepeval:run1",
      timestamp: "2026-12-07T13:20:00Z",
      category: "deepeval",
      model: "openai/gpt-4.1-mini",
      costUsd: 0.006,
      inputTokens: 0,
      outputTokens: 0,
      source: "measured",
    },
    {
      id: "insights:ins1",
      timestamp: "2026-12-07T14:00:00Z",
      category: "insights",
      model: "anthropic/claude-sonnet-4.5",
      costUsd: 0.02,
      inputTokens: 3000,
      outputTokens: 800,
      source: "measured",
    },
    {
      id: "obs:nov",
      timestamp: "2026-11-30T11:51:00Z", // 2026-11-30 20:51 JST
      category: "voice_llm",
      model: "anthropic/claude-haiku-5.5",
      costUsd: 0.1,
      inputTokens: 80000,
      outputTokens: 4000,
      source: "estimated",
    },
  ];

  const dec = aggregateMonthlyCosts(entries, { now: new Date("2026-12-08T01:00:00Z") });
  assert.equal(dec.currentMonth, "2026-12");
  assert.equal(dec.selectedMonth, "2026-12");
  assert.deepEqual([...dec.availableMonths], ["2026-12", "2026-11"]);
  assert.ok(Math.abs(dec.totalCost - 0.086) < 1e-9);
  assert.ok(Math.abs(dec.voiceAgentCost - 0.06) < 1e-9);
  assert.ok(Math.abs(dec.deepevalCost - 0.006) < 1e-9);
  assert.ok(Math.abs(dec.insightsCost - 0.02) < 1e-9);
  assert.ok(Math.abs(dec.previousMonthTotalCost - 0.1) < 1e-9);
  assert.ok(Math.abs(dec.allTimeTotalCost - 0.186) < 1e-9);
  assert.equal(dec.dailyTrend.length, 31);

  const nov = aggregateMonthlyCosts(entries, {
    requestedMonth: "2026-11",
    now: new Date("2026-12-08T01:00:00Z"),
  });
  assert.equal(nov.selectedMonth, "2026-11");
  assert.ok(Math.abs(nov.totalCost - 0.1) < 1e-9);
  assert.equal(nov.previousMonthTotalCost, null);
  assert.equal(nov.dailyTrend.length, 30);
});

test("prices.json 定義からトークン単価推定コストを計算する", () => {
  const est = estimateCostFromTokens("anthropic/claude-haiku-5.5", 100000, 10000, DEFAULT_PRICES);
  // 100k * $1/1M + 10k * $5/1M = $0.10 + $0.05 = $0.15
  assert.ok(Math.abs(est - 0.15) < 1e-9);
  assert.equal(estimateCostFromTokens("unknown/model", 1000, 500, DEFAULT_PRICES), null);
});
