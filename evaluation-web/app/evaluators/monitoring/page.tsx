import Link from "next/link";
import Sidebar from "../../sidebar";
import { avg, getScores, period, selectedRange } from "../../real-data";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "評価モニタリング | Voice Agent Lab" };
export default async function MonitoringPage() {
  const range = await selectedRange();
  const result = await getScores(range);
  const rows = result.data;
  const average = avg(rows.map(s => s.value));
  const passed = rows.filter(s => s.metadata?.passed === true).length;
  const failed = rows.filter(s => s.metadata?.passed === false).length;
  const names = [...new Set(rows.map(s => s.name))].sort();
  return <div className="shell"><Sidebar section="evaluator-monitoring" /><main className="observation-list"><header><div><h1>評価モニタリング</h1><p>対象期間: {period(range)} · スコアの集計</p></div></header><div className="content">
    <section className="card panel"><div className="panel-heading"><h2>集計</h2><Link href="/evaluations">評価結果 →</Link></div><p>取得元: {result.source}</p><div className="table-wrap"><table><thead><tr><th>スコア数</th><th>平均スコア</th><th>判定済み PASS / FAIL</th><th>評価ジョブ成功率</th><th>評価時間・コスト</th></tr></thead><tbody><tr><td>{result.source === "取得失敗" ? "N/A" : rows.length}</td><td>{average?.toFixed(2) ?? "N/A"}</td><td>{passed + failed ? `${passed} / ${failed}` : "N/A"}</td><td>N/A</td><td>N/A</td></tr></tbody></table></div><p>スコアは評価ジョブの実行状態を表しません。実行時間・ジョブ失敗などは未記録のため N/A です。</p></section>
    <section className="card panel"><h2>指標別</h2>{names.length ? <div className="table-wrap"><table><thead><tr><th>指標</th><th>件数</th><th>平均</th></tr></thead><tbody>{names.map(name => { const values = rows.filter(s => s.name === name).map(s => s.value); return <tr key={name}><td>{name}</td><td>{values.length}</td><td>{avg(values)?.toFixed(2)}</td></tr>; })}</tbody></table></div> : <p>対象期間に取得できたスコアはありません。</p>}</section>
  </div></main></div>;
}
