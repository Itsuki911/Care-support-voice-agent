import "server-only";
import { observationCost } from "./observation-metrics";
import { readdir, readFile } from "node:fs/promises";
import { resolve, join } from "node:path";
import { cookies } from "next/headers";
import { dateRange, getLangfuseConnection } from "./dashboard-data";

export type Source = "Langfuse Cloud" | "ローカル export" | "取得失敗";
export type Observation = {
  id: string;
  traceId: string;
  sessionId?: string;
  startTime: string;
  endTime?: string | null;
  parentObservationId?: string | null;
  type?: string;
  name?: string;
  level?: string;
  model?: string | null;
  totalCost?: number | null;
  inputCost?: number | null;
  outputCost?: number | null;
  costDetails?: Record<string, number> | null;
  latency?: number | null;
  inputUsage?: number | null;
  outputUsage?: number | null;
  totalUsage?: number | null;
  statusMessage?: string | null;
  metadata?: Record<string, unknown> | null;
};
export type Score = { id: string; name: string; value: number; timestamp: string; dataType?: string; subject?: { kind: string; id: string; traceId?: string }; metadata?: { eval_config_version?: string; judge_model_id?: string; passed?: boolean; evaluation_run_id?: string; evaluation_cost_usd?: number } };
type Result<T> = { source: Source; data: T[] };
type Range = { start: Date; end: Date };
const root = resolve(process.cwd(), "../export");
const validObs = (o: Observation) => !!o && typeof o === "object" && typeof o.id === "string" && typeof o.traceId === "string" && typeof o.startTime === "string" && Number.isFinite(Date.parse(o.startTime));
const validScore = (s: Score) => !!s && typeof s === "object" && typeof s.id === "string" && typeof s.name === "string" && ["secretary.", "text.conv.", "voice.conv."].some(prefix => s.name.startsWith(prefix)) && s.dataType === "NUMERIC" && typeof s.value === "number" && Number.isFinite(s.value) && s.value >= 0 && s.value <= 1 && Number.isFinite(Date.parse(s.timestamp));
const inRange = (date: string, range: Range) => { const time = Date.parse(date); return Number.isFinite(time) && time >= +range.start && time < +range.end; };

export async function selectedRange(from?: string, to?: string): Promise<Range> {
  const jar = await cookies();
  if (from || to) return dateRange(from, to);
  return dateRange(jar.get("dashboard_from")?.value, jar.get("dashboard_to")?.value);
}

async function fetchPages<T>(path: string, params: Record<string, string>): Promise<T[]> {
  const connection = getLangfuseConnection();
  if (!connection) throw new Error("not configured");
  const all: T[] = []; const seen = new Set<string>(); let cursor: string | undefined;
  do {
    const url = new URL(path, connection.base);
    for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
    if (cursor) url.searchParams.set("cursor", cursor);
    const response = await fetch(url, { headers: connection.headers, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15000) });
    if (!response.ok) throw new Error("request failed");
    const page = await response.json() as { data?: T[]; meta?: { cursor?: string | null } };
    if (!Array.isArray(page.data)) throw new Error("invalid response");
    all.push(...page.data); cursor = page.meta?.cursor || undefined;
    if (cursor && (seen.has(cursor) || !page.data.length)) throw new Error("invalid cursor");
    if (cursor) seen.add(cursor);
  } while (cursor);
  return all;
}

async function readExports(directory: string, pattern: RegExp): Promise<Record<string, unknown>[]> {
  try {
    const names = (await readdir(directory)).filter(name => pattern.test(name)).sort().reverse();
    const records: Record<string, unknown>[] = [];
    for (const name of names) {
      try { const value: unknown = JSON.parse(await readFile(join(directory, name), "utf8")); if (value && typeof value === "object" && !Array.isArray(value)) records.push(value as Record<string, unknown>); } catch { /* skip invalid or unreadable snapshots */ }
    }
    return records;
  } catch { return []; }
}

async function localObservations(): Promise<Observation[]> {
  const [sessions, traces] = await Promise.all([readExports(root, /_langfuse_session_.*\.json$/), readExports(join(root, "trace_evals"), /_langfuse_trace_.*\.json$/)]);
  const result = new Map<string, Observation>();
  const add = (o: Observation, sessionId?: string) => { if (validObs(o) && !result.has(o.id)) result.set(o.id, { ...o, sessionId: o.sessionId || sessionId }); };
  for (const s of sessions) for (const t of Array.isArray(s.traces) ? s.traces : []) for (const o of t && typeof t === "object" && Array.isArray(t.observations) ? t.observations : []) add(o, typeof s.session_id === "string" ? s.session_id : undefined);
  for (const t of traces) for (const o of Array.isArray(t.observations) ? t.observations : []) add(o, typeof t.session_id === "string" ? t.session_id : undefined);
  return [...result.values()];
}
async function localScores(): Promise<Score[]> {
  const traces = await readExports(join(root, "trace_evals"), /_langfuse_trace_.*\.json$/);
  const result = new Map<string, Score>();
  for (const trace of traces) for (const score of Array.isArray(trace.scores) ? trace.scores : []) {
    const s = score as Score;
    if (validScore(s) && !result.has(s.id)) result.set(s.id, { ...s, subject: s.subject || (typeof trace.trace_id === "string" ? { kind: "trace", id: trace.trace_id } : undefined) });
  }
  return [...result.values()];
}

export async function getObservations(range: Range, filter?: { sessionId?: string; traceId?: string }): Promise<Result<Observation>> {
  try {
    const fields = filter?.traceId ? "core,basic,model,usage,metrics,metadata" : "core,basic,model,usage,metrics";
    const params: Record<string, string> = { fields, limit: "1000" };
    if (filter?.sessionId) params.sessionId = filter.sessionId;
    if (filter?.traceId) params.traceId = filter.traceId;
    if (!filter?.sessionId && !filter?.traceId) { params.fromStartTime = range.start.toISOString(); params.toStartTime = range.end.toISOString(); }
    return { source: "Langfuse Cloud", data: (await fetchPages<Observation>("/api/public/v2/observations", params)).filter(o => validObs(o) && (!filter?.sessionId || o.sessionId === filter.sessionId) && (!filter?.traceId || o.traceId === filter.traceId)) };
  } catch {
    const all = await localObservations();
    return { source: all.length ? "ローカル export" : "取得失敗", data: all.filter(o => filter?.sessionId ? o.sessionId === filter.sessionId : filter?.traceId ? o.traceId === filter.traceId : inRange(o.startTime, range)) };
  }
}
export async function getScores(range: Range, allTime = false): Promise<Result<Score>> {
  try {
    const data = await fetchPages<Score>("/api/public/v3/scores", { fields: "subject,details", limit: "100" });
    return { source: "Langfuse Cloud", data: data.filter(s => validScore(s) && (allTime || inRange(s.timestamp, range))) };
  } catch {
    const all = await localScores();
    return { source: all.length ? "ローカル export" : "取得失敗", data: all.filter(s => allTime || inRange(s.timestamp, range)) };
  }
}
export const scoreTrace = (s: Score) => s.subject?.kind === "trace" ? s.subject.id : s.subject?.kind === "observation" ? s.subject.traceId : undefined;
export const sourceLabel = (s: Source) => s === "ローカル export" ? "Local Export" : s === "取得失敗" ? "Unavailable" : s;
export const avg = (numbers: number[]) => numbers.length ? numbers.reduce((a, b) => a + b, 0) / numbers.length : null;
export const jst = (s?: string | null) => s && Number.isFinite(Date.parse(s)) ? new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Tokyo", dateStyle: "short", timeStyle: "medium" }).format(new Date(s)) : "N/A";
export const period = (range: Range) => {
  const format = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" });
  return `${format.format(range.start)} – ${format.format(new Date(+range.end - 1))} JST`;
};
export const usd = (n: number | null) => n === null ? "N/A" : `$${n.toFixed(n > 0 && n < 0.0001 ? 8 : 4)}`;
export function groupTraces(obs: Observation[]) {
  const groups = new Map<string, Observation[]>();
  for (const o of obs) { const items = groups.get(o.traceId) || []; items.push(o); groups.set(o.traceId, items); }
  return [...groups].map(([id, items]) => {
    items.sort((a, b) => a.startTime.localeCompare(b.startTime));
    const costs = items.filter(o => o.type === "GENERATION" && o.name === "llm_request").map(observationCost).filter((cost): cost is number => cost !== null);
    return { id, sessionId: items.find(o => o.sessionId)?.sessionId, time: items[0].startTime, model: [...new Set(items.filter(o => o.type === "GENERATION" && o.model).map(o => o.model))].join(", ") || "N/A", cost: costs.length ? costs.reduce((a,b) => a+b, 0) : null, errors: items.filter(o => o.level === "ERROR").length, items };
  }).sort((a, b) => b.time.localeCompare(a.time));
}
