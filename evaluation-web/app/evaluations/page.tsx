import Link from "next/link";
import Sidebar from "../sidebar";
import { paginate, Pages } from "../pagination";
import { getScores, jst, period, scoreTrace, selectedRange } from "../real-data";
import "../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "評価結果 | Voice Agent Lab" };
export default async function EvaluationsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const range = await selectedRange();
  const result = await getScores(range);
  const q = typeof params.q === "string" ? params.q.trim().toLowerCase() : "";
  const rows = result.data.filter(s => !q || [s.id, s.name, scoreTrace(s) || "", s.metadata?.judge_model_id || ""].some(value => value.toLowerCase().includes(q))).sort((a,b) => b.timestamp.localeCompare(a.timestamp));
  const paging = paginate(rows, params.page);
  return <div className="shell"><Sidebar section="evaluations" /><main className="observation-list"><header><div><h1>評価結果</h1><p>対象期間: {period(range)} · DeepEval スコア</p></div></header><div className="content">
    <section className="card panel"><p>取得元: {result.source}</p><form action="/evaluations" className="observation-filters"><label>スコア名・トレースID・Judge<input name="q" type="search" defaultValue={q} /></label><div className="observation-filter-actions"><button type="submit">検索</button><Link href="/evaluations">条件を解除</Link><Link href="/evaluators/monitoring">評価モニタリング →</Link></div></form></section>
    <section className="card panel"><div className="panel-heading"><h2>評価スコア</h2><span>{rows.length} 件</span></div>{rows.length === 0 ? <p>対象期間に取得できたスコアはありません。</p> : <div className="table-wrap"><table><thead><tr><th>記録日時（JST）</th><th>評価指標</th><th>対象</th><th>Judge</th><th>評価設定</th><th>スコア</th><th>判定</th></tr></thead><tbody>{paging.rows.map(row => { const trace = scoreTrace(row); return <tr key={row.id}><td>{jst(row.timestamp)}</td><td>{row.name}</td><td>{trace ? <Link href={`/traces/${encodeURIComponent(trace)}`}>{trace}</Link> : row.subject?.kind === "session" ? <Link href={`/sessions/${encodeURIComponent(row.subject.id)}`}>{row.subject.id}</Link> : "N/A"}</td><td>{row.metadata?.judge_model_id || "N/A"}</td><td>{row.metadata?.eval_config_version || "N/A"}</td><td>{row.value.toFixed(2)}</td><td>{typeof row.metadata?.passed === "boolean" ? (row.metadata.passed ? "PASS" : "FAIL") : "N/A"}</td></tr>; })}</tbody></table></div>}<Pages page={paging.page} total={paging.total} path="/evaluations" q={q} /><p>1行は評価 Run ではなく1つのスコアです。記録されなかった評価は表示できません。</p></section>
  </div></main></div>;
}
