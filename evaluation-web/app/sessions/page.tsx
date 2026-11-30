import Link from "next/link";
import Sidebar from "../sidebar";
import { paginate, Pages } from "../pagination";
import { avg, getObservations, getScores, groupTraces, jst, period, scoreTrace, selectedRange, usd } from "../real-data";
import "../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "セッション一覧 | Voice Agent Lab" };
export default async function SessionsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const range = await selectedRange();
  const [observations, scores] = await Promise.all([getObservations(range), getScores(range, true)]);
  const term = typeof params.q === "string" ? params.q.trim().toLowerCase() : "";
  const grouped = new Map<string, ReturnType<typeof groupTraces>>();
  for (const trace of groupTraces(observations.data)) if (trace.sessionId) grouped.set(trace.sessionId, [...(grouped.get(trace.sessionId) || []), trace]);
  const rows = [...grouped].map(([id, traces]) => {
    const traceIds = new Set(traces.map(t => t.id));
    const numbers = scores.data.filter(s => (s.subject?.kind === "session" && s.subject.id === id) || traceIds.has(scoreTrace(s) || "")).map(s => s.value);
    const costs = traces.flatMap(t => t.cost === null ? [] : [t.cost]);
    return { id, time: traces.map(t => t.time).sort()[0], models: [...new Set(traces.flatMap(t => t.model === "N/A" ? [] : t.model.split(", ")))].join(", ") || "N/A", score: avg(numbers), cost: costs.length ? costs.reduce((a, b) => a + b, 0) : null, count: traces.length };
  }).filter(row => !term || row.id.toLowerCase().includes(term) || row.models.toLowerCase().includes(term)).sort((a,b) => b.time.localeCompare(a.time));
  const paging = paginate(rows, params.page);
  return <div className="shell"><Sidebar section="sessions" /><main className="observation-list"><header><div><h1>セッション一覧</h1><p>対象期間: {period(range)}</p></div></header><div className="content">
    <section className="card panel"><p>観測: {observations.source} · 評価: {scores.source}</p><form action="/sessions" className="observation-filters"><label>セッションID・モデル<input type="search" name="q" defaultValue={term} /></label><div className="observation-filter-actions"><button type="submit">検索</button><Link href="/sessions">条件を解除</Link></div></form></section>
    <section className="card panel"><div className="panel-heading"><h2>検索結果</h2><span>{rows.length} 件</span></div>{rows.length === 0 ? <p>対象期間に取得できたセッションはありません。</p> : <div className="table-wrap"><table><thead><tr><th>セッションID</th><th>期間内の観測開始（JST）</th><th>モデル</th><th>トレース</th><th>評価平均</th><th>計測コスト小計</th></tr></thead><tbody>{paging.rows.map(row => <tr key={row.id}><td><Link href={`/sessions/${encodeURIComponent(row.id)}`}>{row.id}</Link></td><td>{jst(row.time)}</td><td>{row.models}</td><td>{row.count}</td><td>{row.score?.toFixed(2) ?? "N/A"}</td><td>{usd(row.cost)}</td></tr>)}</tbody></table></div>}<Pages page={paging.page} total={paging.total} path="/sessions" q={term} /><p>評価は該当トレースの記録済みスコアです。期間外に評価された結果も含みます。</p></section>
  </div></main></div>;
}
