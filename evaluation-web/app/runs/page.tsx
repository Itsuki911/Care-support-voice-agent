import Link from "next/link";
import { Clock3, Search } from "lucide-react";
import { runs } from "../evaluations/demo-runs";
import { safetyRuns } from "../safety/demo-safety";
import { formatUsd } from "../format-usd";
import Sidebar from "../sidebar";
import "../observation-list.css";

export const metadata = { title: "Run History | Voice Agent Lab" };

const statusMap: Record<string, string> = {
  "待機中": "Queued",
  "実行中": "Running",
  "完了": "Completed",
  "実行失敗": "Failed",
};

const entries = [
  ...runs.map((run) => ({
    id: run.id, kind: "Evaluation", target: run.target, version: run.version,
    time: run.time, timeType: "Queued", status: statusMap[run.status] ?? run.status, seconds: run.seconds, cost: run.cost,
    href: `/evaluations?q=${encodeURIComponent(run.id)}`,
  })),
  ...safetyRuns.map((run) => ({
    id: run.id, kind: "Safety", target: run.dataset, version: run.config,
    time: run.started, timeType: "Started", status: run.result ? "Completed" : "Failed",
    seconds: run.seconds, cost: run.cost, href: `/safety/history?q=${encodeURIComponent(run.id)}`,
  })),
].sort((a, b) => b.time.localeCompare(a.time) || a.id.localeCompare(b.id));
const kinds = ["Evaluation", "Safety"];
const states = ["Queued", "Running", "Completed", "Failed"];
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function RunsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const term = query.toLowerCase();
  const kind = kinds.find((option) => option === params.kind) ?? "";
  const status = states.find((option) => option === params.status) ?? "";
  const rows = entries.filter((run) =>
    (!kind || run.kind === kind) && (!status || run.status === status) &&
    [run.id, run.target].some((value) => value.toLowerCase().includes(term))
  );

  return <div className="shell">
    <Sidebar section="runs" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><Clock3 size={24} /></span><div>
          <h1>Run History</h1><p>Inspect evaluation and safety test runs.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <section className="card panel">
          <h2>Filters</h2>
          <form key={JSON.stringify([query, kind, status])} action="/runs" className="observation-filters">
            <label>Run ID or Target ID<input name="q" type="search" placeholder="eval_demo_… / safety_demo_…" defaultValue={query} /></label>
            <label>Type<select name="kind" defaultValue={kind}><option value="">All</option>{kinds.map((option) => <option key={option}>{option}</option>)}</select></label>
            <label>Status<select name="status" defaultValue={status}><option value="">All</option>{states.map((option) => <option key={option}>{option}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/runs">Clear</Link></div>
          </form>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Runs</h2><span>{rows.length}</span></div>
          {rows.length === 0 ? <p className="observation-list-empty">No matching runs found.</p> :
            <div className="table-wrap"><table aria-label="Evaluation run history">
              <thead><tr>{["Run ID", "Type", "Target", "Config", "Timestamp (JST)", "Status", "Duration", "Cost (USD)"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{rows.map((run) => <tr key={run.id}>
                <td><Link href={run.href}>{run.id}</Link></td><td>{run.kind}</td><td>{run.target}</td><td>{run.version}</td>
                <td>{run.time} <small>({run.timeType})</small></td>
                <td><span className="status" data-evaluation={run.status === "Completed" ? "評価完了" : run.status === "Failed" ? "評価失敗" : undefined}>{run.status}</span></td>
                <td>{run.seconds === null ? "N/A" : `${run.seconds.toFixed(2)} s`}</td><td>{formatUsd(run.cost)}</td>
              </tr>)}</tbody>
            </table></div>}
        </section>
      </div>
    </main>
  </div>;
}
