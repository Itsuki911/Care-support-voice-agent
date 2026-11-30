import Link from "next/link";
import Sidebar from "../sidebar";
import { paginate, Pages } from "../pagination";
import { getObservations, groupTraces, jst, period, selectedRange, usd } from "../real-data";
import "../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "トレース一覧 | Voice Agent Lab" };
export default async function TracesPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const range = await selectedRange();
  const result = await getObservations(range);
  const q = typeof params.q === "string" ? params.q.trim().toLowerCase() : "";
  const rows = groupTraces(result.data).filter(t => !q || [t.id, t.sessionId || "", t.model, ...t.items.map(o => o.name || "")].some(value => value.toLowerCase().includes(q)));
  const paging = paginate(rows, params.page);
  return <div className="shell"><Sidebar section="traces" /><main className="observation-list"><header><div><h1>トレース一覧</h1><p>対象期間: {period(range)}</p></div></header><div className="content">
    <section className="card panel"><p>取得元: {result.source}</p><form action="/traces" className="observation-filters"><label>ID・モデル・スパン名<input type="search" name="q" defaultValue={q} /></label><div className="observation-filter-actions"><button type="submit">検索</button><Link href="/traces">条件を解除</Link></div></form></section>
    <section className="card panel"><div className="panel-heading"><h2>検索結果</h2><span>{rows.length} 件</span></div>{rows.length === 0 ? <p>対象期間に取得できたトレースはありません。</p> : <div className="table-wrap"><table><thead><tr><th>トレースID</th><th>セッションID</th><th>開始日時（JST）</th><th>モデル</th><th>スパン数</th><th>計測コスト小計</th><th>エラー</th></tr></thead><tbody>{paging.rows.map(row => <tr key={row.id}><td><Link href={`/traces/${encodeURIComponent(row.id)}`}>{row.id}</Link></td><td>{row.sessionId ? <Link href={`/sessions/${encodeURIComponent(row.sessionId)}`}>{row.sessionId}</Link> : "N/A"}</td><td>{jst(row.time)}</td><td>{row.model}</td><td>{row.items.length}</td><td>{usd(row.cost)}</td><td>{row.errors ? `${row.errors} 件` : "観測エラーなし"}</td></tr>)}</tbody></table></div>}<Pages page={paging.page} total={paging.total} path="/traces" q={q} /><p>同じ生成の重複計上を避け、計測済み llm_request のコストを表示します。</p></section>
  </div></main></div>;
}
