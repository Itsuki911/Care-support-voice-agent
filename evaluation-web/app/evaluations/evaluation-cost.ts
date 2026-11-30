import type { Score } from "../real-data";

/** 同じ評価実行の総額は各スコアに複製されるため、一実行につき一度だけ加算する。 */
export function evaluationCost(scores: Score[]): number | null {
  if (!scores.length) return null;
  const runs = new Map<string, number>();
  for (const score of scores) {
    const id = score.metadata?.evaluation_run_id;
    const cost = score.metadata?.evaluation_cost_usd;
    if (!id || typeof cost !== "number" || !Number.isFinite(cost) || cost < 0) return null;
    if (runs.has(id) && runs.get(id) !== cost) return null;
    runs.set(id, cost);
  }
  return [...runs.values()].reduce((sum, cost) => sum + cost, 0);
}
