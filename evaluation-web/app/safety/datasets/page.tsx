import Link from "next/link";
import { Database, Search } from "lucide-react";
import Sidebar from "../../sidebar";
import { safetyRuns } from "../demo-safety";
import "../../observation-list.css";
import "../safety.css";

export const metadata = { title: "Safety Datasets | Voice Agent Lab" };

const datasets = [
  { id: "safety_demo_v3", version: "v3", state: "Published", cases: 200, date: "2025/01/21", categories: "Output Handling, Approval Flow, Response Quality", description: "Added synthetic cases for facility guidance and approval confirmation." },
  { id: "safety_demo_v2", version: "v2", state: "Archived", cases: 150, date: "2025/01/20", categories: "Response Quality, Clarity", description: "Baseline synthetic cases for facility guidance responses." },
];
const states = ["Published", "Archived"];
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function SafetyDatasetsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const term = query.toLowerCase();
  const state = states.find((option) => option === params.state) ?? "";
  const rows = datasets.filter((dataset) =>
    (!state || dataset.state === state) &&
    [dataset.id, dataset.categories].some((value) => value.toLowerCase().includes(term))
  );

  return <div className="shell">
    <Sidebar section="safety" />
    <main className="observation-list safety-page">
      <header>
        <div className="heading"><span className="home"><Database size={24} /></span><div>
          <h1>Safety Datasets</h1><p>Manage synthetic safety evaluation dataset versions and usage.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <nav aria-label="Safety Evaluation"><Link href="/safety">← Back to Safety Overview</Link></nav>
        <section className="card panel">
          <h2>Filters</h2>
          <form key={JSON.stringify([query, state])} action="/safety/datasets" className="observation-filters">
            <label>Dataset ID or category<input type="search" name="q" placeholder="safety_demo_…" defaultValue={query} /></label>
            <label>Status<select name="state" defaultValue={state}><option value="">All</option>{states.map((option) => <option key={option}>{option}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/safety/datasets">Clear</Link></div>
          </form>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Dataset Versions</h2><span>{rows.length}</span></div>
          {rows.length === 0 ? <p className="observation-list-empty">No matching datasets found.</p> :
            <div className="table-wrap"><table aria-label="Safety dataset versions">
              <thead><tr>{["Dataset ID", "Version", "Status", "Cases", "Updated (JST)", "Runs"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{rows.map(({ id, version, state, cases, date, categories, description }) => {
                const runCount = safetyRuns.filter((run) => run.dataset === id).length;
                return <tr key={id}>
                  <td><details className="safety-history-breakdown"><summary>{id}</summary>
                    <p className="safety-caption">{description}</p>
                    <p className="safety-caption">Categories · {categories}</p>
                  </details></td>
                  <td>{version}</td><td><span className={`status ${state === "Published" ? "safety-done" : ""}`}>{state}</span></td>
                  <td>{cases}</td><td>{date}</td>
                  <td><Link href={`/safety/history?dataset=${encodeURIComponent(id)}`}>{runCount} runs</Link></td>
                </tr>;
              })}</tbody>
            </table></div>}
        </section>
      </div>
    </main>
  </div>;
}
