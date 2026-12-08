import "server-only";
import { readdir, readFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { getLangfuseConnection } from "../dashboard-data";
import { observationCost } from "../observation-metrics";
import type { Observation, Score } from "../real-data";
import {
  aggregateMonthlyCosts,
  DEFAULT_PRICES,
  estimateCostFromTokens,
  type CostCategory,
  type CostEntry,
  type ModelPrice,
  type MonthlyCostOverview,
  type SourceStatus,
} from "./cost-calc";

const EXPORT_ROOT = resolve(process.cwd(), "../export");
const PRICES_PATH = resolve(process.cwd(), "../Test-LiveKit/prices.json");
const INSIGHTS_API_BASE = (process.env.INSIGHTS_API_BASE_URL || "http://127.0.0.1:8010").replace(/\/+$/, "");

type RawObservation = Observation & {
  calculatedTotalCost?: number | null;
  calculatedInputCost?: number | null;
  calculatedOutputCost?: number | null;
  usage?: {
    input?: number | null;
    output?: number | null;
    total?: number | null;
    promptTokens?: number | null;
    completionTokens?: number | null;
  } | null;
  usageDetails?: Record<string, number> | null;
};

type InsightsCostEntry = {
  run_id?: string;
  generated_at?: string;
  model?: string;
  status?: string;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number | null;
};

async function loadPrices(): Promise<Record<string, ModelPrice>> {
  try {
    const raw = JSON.parse(await readFile(PRICES_PATH, "utf8")) as Record<string, ModelPrice>;
    if (raw && typeof raw === "object" && !Array.isArray(raw)) {
      return { ...DEFAULT_PRICES, ...raw };
    }
  } catch {
    // Fallback to built-in prices
  }
  return DEFAULT_PRICES;
}

async function fetchLangfusePages<T>(path: string, params: Record<string, string>, maxPages = 20): Promise<T[]> {
  const connection = getLangfuseConnection();
  if (!connection) throw new Error("Langfuse not configured");
  const all: T[] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;
  let count = 0;
  do {
    const url = new URL(path, connection.base);
    for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
    if (cursor) url.searchParams.set("cursor", cursor);
    const response = await fetch(url, {
      headers: connection.headers,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) throw new Error(`Langfuse request failed (${response.status})`);
    const page = (await response.json()) as { data?: T[]; meta?: { cursor?: string | null } };
    if (!Array.isArray(page.data)) throw new Error("Invalid Langfuse response");
    all.push(...page.data);
    cursor = page.meta?.cursor || undefined;
    if (cursor && (seen.has(cursor) || !page.data.length)) break;
    if (cursor) seen.add(cursor);
    count += 1;
  } while (cursor && count < maxPages);
  return all;
}

function toFiniteNonNeg(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
}

function extractTokens(o: RawObservation): { inputTokens: number; outputTokens: number } {
  const meta = (o.metadata && typeof o.metadata === "object" ? o.metadata : {}) as Record<string, unknown>;
  const usage = o.usage || {};
  const details = o.usageDetails || {};

  const input =
    toFiniteNonNeg(o.inputUsage) ??
    toFiniteNonNeg(usage.input) ??
    toFiniteNonNeg(usage.promptTokens) ??
    toFiniteNonNeg(details.input) ??
    toFiniteNonNeg(meta["attributes.gen_ai.usage.input_tokens"]) ??
    0;

  const output =
    toFiniteNonNeg(o.outputUsage) ??
    toFiniteNonNeg(usage.output) ??
    toFiniteNonNeg(usage.completionTokens) ??
    toFiniteNonNeg(details.output) ??
    toFiniteNonNeg(meta["attributes.gen_ai.usage.output_tokens"]) ??
    0;

  return { inputTokens: Math.round(input), outputTokens: Math.round(output) };
}

function extractMeasuredCost(o: RawObservation): number | null {
  const base = observationCost(o);
  if (base !== null && base > 0) return base;
  const calcTotal = toFiniteNonNeg(o.calculatedTotalCost);
  if (calcTotal !== null && calcTotal > 0) return calcTotal;
  const calcIn = toFiniteNonNeg(o.calculatedInputCost);
  const calcOut = toFiniteNonNeg(o.calculatedOutputCost);
  if ((calcIn ?? 0) + (calcOut ?? 0) > 0) return (calcIn ?? 0) + (calcOut ?? 0);
  return null;
}

function classifyVoiceCategory(o: RawObservation): CostCategory {
  const name = (o.name || "").toLowerCase();
  if (name.startsWith("memory.")) return "voice_memory";
  return "voice_llm";
}

function observationToCostEntry(o: RawObservation, prices: Record<string, ModelPrice>): CostEntry | null {
  if (!o || typeof o.id !== "string" || typeof o.startTime !== "string" || !Number.isFinite(Date.parse(o.startTime))) {
    return null;
  }
  const name = o.name || "";
  const isGeneration =
    o.type === "GENERATION" ||
    name === "llm_request" ||
    name.startsWith("memory.llm.");

  const measured = extractMeasuredCost(o);
  const { inputTokens, outputTokens } = extractTokens(o);

  if (!isGeneration && measured === null) return null;

  if (measured !== null && measured > 0) {
    return {
      id: `obs:${o.id}`,
      timestamp: o.startTime,
      category: classifyVoiceCategory(o),
      model: o.model || "unknown",
      costUsd: measured,
      inputTokens,
      outputTokens,
      source: "measured",
      referenceId: o.sessionId || o.traceId,
    };
  }

  const estimated = estimateCostFromTokens(o.model, inputTokens, outputTokens, prices);
  if (estimated !== null && estimated > 0) {
    return {
      id: `obs:${o.id}`,
      timestamp: o.startTime,
      category: classifyVoiceCategory(o),
      model: o.model || "unknown",
      costUsd: estimated,
      inputTokens,
      outputTokens,
      source: "estimated",
      referenceId: o.sessionId || o.traceId,
    };
  }

  return null;
}

async function readJsonFiles(directory: string, pattern: RegExp): Promise<Record<string, unknown>[]> {
  try {
    const names = (await readdir(directory)).filter((name) => pattern.test(name)).sort().reverse();
    const records: Record<string, unknown>[] = [];
    for (const name of names) {
      try {
        const parsed: unknown = JSON.parse(await readFile(join(directory, name), "utf8"));
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          records.push(parsed as Record<string, unknown>);
        }
      } catch {
        // skip unreadable or invalid JSON
      }
    }
    return records;
  } catch {
    return [];
  }
}

async function readPipelineSummaries(): Promise<Record<string, unknown>[]> {
  const reportsDir = join(EXPORT_ROOT, "evaluation_reports");
  try {
    const entries = await readdir(reportsDir, { withFileTypes: true });
    const summaries: Record<string, unknown>[] = [];
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      try {
        const parsed: unknown = JSON.parse(await readFile(join(reportsDir, entry.name, "pipeline_summary.json"), "utf8"));
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          summaries.push(parsed as Record<string, unknown>);
        }
      } catch {
        // skip folders without pipeline_summary.json
      }
    }
    return summaries;
  } catch {
    return [];
  }
}

async function fetchInsightsCosts(): Promise<{ connected: boolean; entries: InsightsCostEntry[] }> {
  try {
    const res = await fetch(`${INSIGHTS_API_BASE}/insights/costs?limit=500`, {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return { connected: false, entries: [] };
    const payload = (await res.json()) as { entries?: InsightsCostEntry[] };
    return { connected: true, entries: Array.isArray(payload.entries) ? payload.entries : [] };
  } catch {
    return { connected: false, entries: [] };
  }
}

export async function getMonthlyCostOverview(requestedMonth?: string | null): Promise<MonthlyCostOverview> {
  const now = new Date();
  const prices = await loadPrices();

  const fromDate = new Date(now.getTime() - 365 * 86400000);
  const [cloudObsResult, cloudScoresResult, localSessions, localTraces, pipelineSummaries, insightsResult] = await Promise.all([
    fetchLangfusePages<RawObservation>("/api/public/v2/observations", {
      type: "GENERATION",
      fields: "core,basic,model,usage,metrics,metadata",
      fromStartTime: fromDate.toISOString(),
      toStartTime: now.toISOString(),
      limit: "1000",
    }).then((data) => ({ ok: true as const, data })).catch(() => ({ ok: false as const, data: [] as RawObservation[] })),
    fetchLangfusePages<Score>("/api/public/v3/scores", {
      fields: "subject,details",
      limit: "100",
    }).then((data) => ({ ok: true as const, data })).catch(() => ({ ok: false as const, data: [] as Score[] })),
    readJsonFiles(EXPORT_ROOT, /_langfuse_session_.*\.json$/),
    readJsonFiles(join(EXPORT_ROOT, "trace_evals"), /_langfuse_trace_.*\.json$/),
    readPipelineSummaries(),
    fetchInsightsCosts(),
  ]);

  // 1. Voice Agent observations (Cloud prioritized, merged with local exports by observation ID)
  const obsById = new Map<string, RawObservation>();
  for (const obs of cloudObsResult.data) {
    if (obs && typeof obs.id === "string") obsById.set(obs.id, obs);
  }
  const addLocalObs = (obs: RawObservation, sessionId?: string) => {
    if (!obs || typeof obs.id !== "string" || obsById.has(obs.id)) return;
    obsById.set(obs.id, { ...obs, sessionId: obs.sessionId || sessionId });
  };
  for (const session of localSessions) {
    const sid = typeof session.session_id === "string" ? session.session_id : undefined;
    const traces = Array.isArray(session.traces) ? session.traces : [];
    for (const trace of traces) {
      if (!trace || typeof trace !== "object") continue;
      const observations = Array.isArray((trace as { observations?: unknown }).observations)
        ? ((trace as { observations: RawObservation[] }).observations)
        : [];
      for (const obs of observations) addLocalObs(obs, sid);
    }
  }
  for (const trace of localTraces) {
    const sid = typeof trace.session_id === "string" ? trace.session_id : undefined;
    const observations = Array.isArray(trace.observations) ? (trace.observations as RawObservation[]) : [];
    for (const obs of observations) addLocalObs(obs, sid);
  }

  const entries: CostEntry[] = [];
  for (const obs of obsById.values()) {
    const entry = observationToCostEntry(obs, prices);
    if (entry) entries.push(entry);
  }

  // 2. DeepEval costs (deduplicated by evaluation_run_id across Cloud scores, local trace scores, and pipeline_summary.json)
  const deepevalRuns = new Map<string, CostEntry>();
  const recordDeepEvalScore = (score: Score) => {
    const cost = toFiniteNonNeg(score.metadata?.evaluation_cost_usd);
    if (cost === null || cost <= 0) return;
    const ts = typeof score.timestamp === "string" && Number.isFinite(Date.parse(score.timestamp)) ? score.timestamp : null;
    if (!ts) return;
    const runId = score.metadata?.evaluation_run_id || `score:${score.id}`;
    if (deepevalRuns.has(runId)) return;
    deepevalRuns.set(runId, {
      id: `deepeval:${runId}`,
      timestamp: ts,
      category: "deepeval",
      model: score.metadata?.judge_model_id || "deepeval-judge",
      costUsd: cost,
      inputTokens: 0,
      outputTokens: 0,
      source: "measured",
      referenceId: score.subject?.id || runId,
    });
  };
  for (const score of cloudScoresResult.data) recordDeepEvalScore(score);
  for (const trace of localTraces) {
    const scores = Array.isArray(trace.scores) ? (trace.scores as Score[]) : [];
    for (const score of scores) recordDeepEvalScore(score);
  }
  for (const summary of pipelineSummaries) {
    const cost = toFiniteNonNeg(summary.evaluation_cost_usd);
    if (cost === null || cost <= 0) continue;
    const rawTs = typeof summary.completed_at === "string" ? summary.completed_at : null;
    if (!rawTs) continue;
    // pipeline_summary.json completed_at is local JST ISO without offset if no timezone suffix
    const normalizedTs = /[zZ]|[+-]\d{2}:?\d{2}$/.test(rawTs) ? rawTs : `${rawTs}+09:00`;
    if (!Number.isFinite(Date.parse(normalizedTs))) continue;
    const runId = typeof summary.evaluation_run_id === "string" && summary.evaluation_run_id
      ? summary.evaluation_run_id
      : `summary:${String(summary.session_id || normalizedTs)}`;
    if (deepevalRuns.has(runId)) continue;
    const judgeModel = typeof summary.judge_model === "string" && summary.judge_model ? summary.judge_model : "deepeval-judge";
    deepevalRuns.set(runId, {
      id: `deepeval:${runId}`,
      timestamp: new Date(normalizedTs).toISOString(),
      category: "deepeval",
      model: judgeModel,
      costUsd: cost,
      inputTokens: 0,
      outputTokens: 0,
      source: "measured",
      referenceId: typeof summary.session_id === "string" ? summary.session_id : runId,
    });
  }
  entries.push(...deepevalRuns.values());

  // 3. Insights Engine costs
  for (const item of insightsResult.entries) {
    if (!item.run_id || !item.generated_at || !Number.isFinite(Date.parse(item.generated_at))) continue;
    const inputTokens = Math.max(0, Math.round(toFiniteNonNeg(item.input_tokens) ?? 0));
    const outputTokens = Math.max(0, Math.round(toFiniteNonNeg(item.output_tokens) ?? 0));
    const measured = toFiniteNonNeg(item.cost_usd);
    if (measured !== null && measured > 0) {
      entries.push({
        id: `insights:${item.run_id}`,
        timestamp: item.generated_at,
        category: "insights",
        model: item.model || "insights-llm",
        costUsd: measured,
        inputTokens,
        outputTokens,
        source: "measured",
        referenceId: item.run_id,
      });
      continue;
    }
    const estimated = estimateCostFromTokens(item.model, inputTokens, outputTokens, prices);
    if (estimated !== null && estimated > 0) {
      entries.push({
        id: `insights:${item.run_id}`,
        timestamp: item.generated_at,
        category: "insights",
        model: item.model || "insights-llm",
        costUsd: estimated,
        inputTokens,
        outputTokens,
        source: "estimated",
        referenceId: item.run_id,
      });
    }
  }

  const localExportCount = localSessions.length + localTraces.length + pipelineSummaries.length;
  const sources: SourceStatus = {
    langfuse: cloudObsResult.ok ? "connected" : localExportCount > 0 ? "fallback" : "unavailable",
    localExports: localExportCount,
    insights: insightsResult.connected ? "connected" : "unavailable",
  };

  return aggregateMonthlyCosts(entries, {
    requestedMonth,
    now,
    sources,
  });
}
