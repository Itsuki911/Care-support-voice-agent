import Link from "next/link";
import Sidebar from "../sidebar";
import { paginate, Pages } from "../pagination";
import { avg, jst, period, scoreTrace, selectedRange } from "../real-data";
import { getEvaluationGroups } from "./evaluation-data";
import "../observation-list.css";
import "./evaluations.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "評価結果 | Voice Agent Lab" };

export default async function EvaluationsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const range = await selectedRange();
  const result = await getEvaluationGroups(range);
  const q = typeof params.q === "string" ? params.q.trim().toLowerCase() : "";
  const rows = result.rows
    .filter(row => !q || [row.sessionId || "", ...row.scores.flatMap(s => [s.name, scoreTrace(s) || "", s.metadata?.judge_model_id || ""])].some(value => value.toLowerCase().includes(q)))
    .sort((a, b) => b.time.localeCompare(a.time));
  const paging = paginate(rows, params.page);
  return <div className="shell"><Sidebar section="evaluations" /><main className="observation-list"><header><div><h1>評価結果</h1><p>対象期間: {period(range)} · DeepEval スコア</p></div></header><div className="content">
    <section className="card panel"><p>取得元: {result.source}</p><form action="/evaluations" className="observation-filters"><label>セッションID・スコア名・トレースID・Judge<input name="q" type="search" defaultValue={q} /></label><div className="observation-filter-actions"><button type="submit">検索</button><Link href="/evaluations">条件を解除</Link><Link href="/evaluators/monitoring">評価モニタリング →</Link></div></form></section>
    <section className="card panel"><div className="panel-heading"><h2>セッション別の評価</h2><span>{rows.length} 件</span></div>{!rows.length ? <p>対象期間に取得できたスコアはありません。</p> : <div className="table-wrap"><table><thead><tr><th>セッション</th><th>最終評価日時（JST）</th><th>指標数</th><th>平均スコア</th><th>詳細</th></tr></thead><tbody>{paging.rows.map(row => <tr key={row.key}><td>{row.sessionId ? <Link href={`/sessions/${encodeURIComponent(row.sessionId)}`}>{row.sessionId}</Link> : "セッション未紐付け"}</td><td>{jst(row.time)}</td><td>{row.scores.length}</td><td>{avg(row.scores.map(s => s.value))?.toFixed(2) ?? "N/A"}</td><td><Link className="evaluation-detail-link" href={`/evaluations/${encodeURIComponent(row.key)}`}>詳細を確認</Link></td></tr>)}</tbody></table></div>}<Pages page={paging.page} total={paging.total} path="/evaluations" q={q} /><p>セッションとの対応が取得できない評価は、トレース単位で表示します。</p></section>
  </div></main></div>;
}
