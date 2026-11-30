import "server-only";
import { getObservations, getScores, scoreTrace, type Score } from "../real-data";

type Range = { start: Date; end: Date };
export type EvaluationGroup = { key: string; sessionId?: string; scores: Score[]; time: string };

export function normalizeEvaluationKey(key: string): string {
  if (!/^(session|trace|score)%3a/i.test(key)) return key;
  try { return decodeURIComponent(key); } catch { return key; }
}

export async function getEvaluationGroups(range: Range) {
  const [result, observations] = await Promise.all([getScores(range), getObservations(range)]);
  const sessionsByTrace = new Map<string, string>();
  for (const o of observations.data) if (o.sessionId) sessionsByTrace.set(o.traceId, o.sessionId);
  const missing = [...new Set(result.data.map(scoreTrace).filter((id): id is string => !!id && !sessionsByTrace.has(id)))];
  for (let i = 0; i < missing.length; i += 8) {
    const fetched = await Promise.all(missing.slice(i, i + 8).map(id => getObservations(range, { traceId: id })));
    for (const response of fetched) for (const o of response.data) if (o.sessionId) sessionsByTrace.set(o.traceId, o.sessionId);
  }
  const groups = new Map<string, { sessionId?: string; scores: Score[] }>();
  for (const score of result.data) {
    const trace = scoreTrace(score);
    const sessionId = score.subject?.kind === "session" ? score.subject.id : trace ? sessionsByTrace.get(trace) : undefined;
    const key = sessionId ? `session:${sessionId}` : trace ? `trace:${trace}` : `score:${score.id}`;
    const group = groups.get(key) || { sessionId, scores: [] };
    group.scores.push(score);
    groups.set(key, group);
  }
  const rows: EvaluationGroup[] = [...groups].map(([key, group]) => ({ key, ...group, time: group.scores.map(s => s.timestamp).sort().at(-1)! }));
  return { source: result.source, rows };
}

export async function getEvaluationDetail(range: Range, key: string): Promise<EvaluationGroup | null> {
  const split = key.indexOf(":");
  if (split < 1) return null;
  const kind = key.slice(0, split), id = key.slice(split + 1);
  if (!id || !["session", "trace", "score"].includes(kind)) return null;
  const [result, observations] = await Promise.all([
    getScores(range, true),
    kind === "session" ? getObservations(range, { sessionId: id }) : kind === "trace" ? getObservations(range, { traceId: id }) : Promise.resolve(null),
  ]);
  const traceIds = new Set(observations?.data.map(o => o.traceId) || []);
  const scores = result.data.filter(score => kind === "session"
    ? (score.subject?.kind === "session" && score.subject.id === id) || traceIds.has(scoreTrace(score) || "")
    : kind === "trace" ? scoreTrace(score) === id : score.id === id);
  if (!scores.length) return null;
  return { key, sessionId: kind === "session" ? id : observations?.data.find(o => o.sessionId)?.sessionId,
    scores, time: scores.map(score => score.timestamp).sort().at(-1)! };
}
