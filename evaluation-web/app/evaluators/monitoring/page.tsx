import Link from "next/link";
import Sidebar from "../../sidebar";
import { avg, getScores, period, selectedRange, sourceLabel } from "../../real-data";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Eval Monitoring | Voice Agent Lab" };
export default async function MonitoringPage() {
  const range = await selectedRange();
  const result = await getScores(range);
  const rows = result.data;
  const average = avg(rows.map(s => s.value));
  const passed = rows.filter(s => s.metadata?.passed === true).length;
  const failed = rows.filter(s => s.metadata?.passed === false).length;
  const names = [...new Set(rows.map(s => s.name))].sort();
  return <div className="shell"><Sidebar section="evaluator-monitoring" /><main className="observation-list"><header><div><h1>Eval Monitoring</h1><p>Range: {period(range)} · Score Summary</p></div></header><div className="content">
    <section className="card panel"><div className="panel-heading"><h2>Summary</h2><Link href="/evaluations">Evaluations →</Link></div><p>Source: {sourceLabel(result.source)}</p><div className="table-wrap"><table><thead><tr><th>Scores</th><th>Avg Score</th><th>Pass / Fail</th><th>Job Success Rate</th><th>Eval Latency &amp; Cost</th></tr></thead><tbody><tr><td>{result.source === "取得失敗" ? "N/A" : rows.length}</td><td>{average?.toFixed(2) ?? "N/A"}</td><td>{passed + failed ? `${passed} / ${failed}` : "N/A"}</td><td>N/A</td><td>N/A</td></tr></tbody></table></div><p>Scores reflect metric outputs only; job runtime and failure rates are not recorded.</p></section>
    <section className="card panel"><h2>By Metric</h2>{names.length ? <div className="table-wrap"><table><thead><tr><th>Metric</th><th>Count</th><th>Average</th></tr></thead><tbody>{names.map(name => { const values = rows.filter(s => s.name === name).map(s => s.value); return <tr key={name}><td>{name}</td><td>{values.length}</td><td>{avg(values)?.toFixed(2)}</td></tr>; })}</tbody></table></div> : <p>No scores recorded in this date range.</p>}</section>
  </div></main></div>;
}
