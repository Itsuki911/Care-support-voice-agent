import Link from "next/link";
import { Clock3, Search } from "lucide-react";
import { formatUsd } from "../../format-usd";
import Sidebar from "../../sidebar";
import { safetyRuns, severities } from "../demo-safety";
import "../../observation-list.css";
import "../safety.css";

export const metadata = { title: "Safety Run History | Voice Agent Lab" };

const frameworks = [...new Set(safetyRuns.map((run) => run.framework))];
const datasets = [...new Set(safetyRuns.map((run) => run.dataset))];
const states = ["Completed", "Failed"];

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function SafetyHistoryPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const framework = frameworks.find((value) => value === params.framework) ?? "";
  const dataset = datasets.find((value) => value === params.dataset) ?? "";
  const state = states.find((value) => value === params.state) ?? "";
  const rows = safetyRuns.filter((run) =>
    run.id.toLowerCase().includes(query.toLowerCase()) &&
    (!framework || run.framework === framework) &&
    (!dataset || run.dataset === dataset) &&
    (!state || (run.result ? "Completed" : "Failed") === state)
  );

  return <div className="shell">
    <Sidebar section="safety" />
    <main className="observation-list safety-page">
      <header>
        <div className="heading"><span className="home"><Clock3 size={24} /></span><div>
          <h1>Safety Run History</h1><p>Review past safety evaluation runs, outcomes, and usage.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <nav aria-label="Safety Evaluation"><Link href="/safety">← Back to Safety Overview</Link></nav>
        <section className="card panel">
          <h2>Filters</h2>
          <form key={JSON.stringify([query, framework, dataset, state])} action="/safety/history" className="observation-filters">
            <label>Run ID<input type="search" name="q" placeholder="safety_demo_…" defaultValue={query} /></label>
            <label>Framework<select name="framework" defaultValue={framework}><option value="">All</option>{frameworks.map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Dataset Version<select name="dataset" defaultValue={dataset}><option value="">All</option>{datasets.map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Status<select name="state" defaultValue={state}><option value="">All</option>{states.map((value) => <option key={value}>{value}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/safety/history">Clear</Link></div>
          </form>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Safety Runs</h2><span>{rows.length}</span></div>
          {rows.length === 0 ? <p className="observation-list-empty">No matching safety runs found.</p> :
            <div className="table-wrap"><table aria-label="Safety evaluation run history">
              <thead><tr>{["Run ID", "Framework / Target", "Config / Dataset", "Started (JST)", "Status", "Assessed", "Failed", "Duration", "Cost (USD)"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{rows.map(({ id, framework, target, config, dataset, started, result, seconds, cost }) => {
                const failed = result?.failed.reduce((sum, count) => sum + count, 0) ?? null;
                return <tr key={id}>
                  <td>{id}</td><td>{framework}<small className="safety-history-subtitle">{target}</small></td>
                  <td>{config}<small className="safety-history-subtitle">{dataset}</small></td><td>{started}</td>
                  <td><span className={`status ${result ? "safety-done" : "safety-failed"}`}>{result ? "Completed" : "Failed"}</span></td>
                  <td>{result && failed !== null ? result.passed + failed : "N/A"}</td>
                  <td>{result ? <details className="safety-history-breakdown">
                    <summary aria-label={`Failed case breakdown for ${id} (${failed})`}>{failed}</summary>
                    <dl>{severities.map(({ label }, index) => <div key={label}><dt>{label}</dt><dd>{result.failed[index]}</dd></div>)}</dl>
                  </details> : "N/A"}</td>
                  <td>{seconds === null ? "N/A" : `${seconds} s`}</td><td>{formatUsd(cost)}</td>
                </tr>;
              })}</tbody>
            </table></div>}
          <p className="safety-caption">Runs that failed before producing verdicts display N/A for case counts.</p>
        </section>
      </div>
    </main>
  </div>;
}
