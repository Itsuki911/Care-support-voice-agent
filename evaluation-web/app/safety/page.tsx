import Link from "next/link";
import { CheckCircle2, CircleAlert, ClipboardList, Shield } from "lucide-react";
import Sidebar from "../sidebar";
import { safetyRuns, severities } from "./demo-safety";
import "../observation-list.css";
import "./safety.css";

export const metadata = { title: "Safety Evaluation | Voice Agent Lab" };

const frameworks = [...new Set(safetyRuns.map((run) => run.framework))];

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function SafetyPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const framework = frameworks.find((option) => option === params.framework) ?? "";
  const runs = safetyRuns.filter((run) => !framework || run.framework === framework);
  const results = runs.flatMap(({ result }) => result ? [result] : []);
  const failedBySeverity = severities.map(({ label, color }, index) => ({
    label, color, count: results.reduce((sum, result) => sum + result.failed[index], 0),
  }));
  const failed = failedBySeverity.reduce((sum, entry) => sum + entry.count, 0);
  const assessed = results.reduce((sum, result) => sum + result.passed, failed);
  const metrics = [
    { label: "Total Runs", value: runs.length, icon: ClipboardList, detail: "Synthetic safety runs" },
    { label: "Completed", value: results.length, icon: CheckCircle2, detail: "With case verdicts" },
    { label: "Failed Runs", value: runs.length - results.length, icon: CircleAlert, detail: "No verdicts recorded" },
    { label: "Assessed Cases", value: assessed, icon: Shield, detail: `${failed} failed` },
  ];

  return <div className="shell">
    <Sidebar section="safety" />
    <main className="observation-list safety-page">
      <header>
        <div className="heading"><span className="home"><Shield size={24} /></span><div>
          <h1>Safety Evaluation</h1><p>Track independent safety evaluation runs and case outcomes.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <section className="card panel">
          <div className="panel-heading"><h2>Filters</h2><span className="safety-view-links"><Link href="/safety/datasets">Datasets →</Link><Link href="/safety/new">New Run →</Link></span></div>
          <form key={framework} className="observation-filters" action="/safety">
            <label>Framework<select name="framework" defaultValue={framework}><option value="">All</option>{frameworks.map((option) => <option key={option}>{option}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit">Apply</button><Link href="/safety">Clear</Link></div>
          </form>
          <p className="safety-caption">2025/01/20–01/21 JST · Live execution is not connected yet.</p>
        </section>
        <section className="metrics" aria-label="Safety metrics">
          {metrics.map(({ label, value, icon: Icon, detail }) => <article key={label} className="card metric">
            <span className="icon blue"><Icon size={21} /></span><div><h2>{label}</h2><div className="metric-value">{value}</div><p>{detail}</p></div>
          </article>)}
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Failed Cases by Severity</h2><span>{failed} / {assessed} · <Link href="/safety/findings">View Findings →</Link></span></div>
          <dl className="safety-severity">
            {failedBySeverity.map(({ label, color, count }) => <div key={label}>
              <dt><span style={{ backgroundColor: color }} />{label}</dt><dd>{count}</dd>
            </div>)}
          </dl>
          <p className="safety-caption">Counts reflect completed runs. Cases executed across multiple runs are counted per run.</p>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Recent Safety Runs</h2><Link href="/safety/history">Run History →</Link></div>
          <div className="table-wrap"><table aria-label="Recent safety runs">
            <thead><tr>{["Run ID", "Framework", "Dataset", "Started (JST)", "Status", "Passed", "Failed"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{runs.map(({ id, framework, dataset, started, result }) => <tr key={id}>
              <td>{id}</td><td>{framework}</td><td>{dataset}</td><td>{started}</td>
              <td><span className={`status ${result ? "safety-done" : "safety-failed"}`}>{result ? "Completed" : "Failed"}</span></td>
              <td>{result?.passed ?? "N/A"}</td><td>{result ? result.failed.reduce((sum, count) => sum + count, 0) : "N/A"}</td>
            </tr>)}</tbody>
          </table></div>
        </section>
      </div>
    </main>
  </div>;
}
