import Link from "next/link";
import { Database, Search } from "lucide-react";
import { runs } from "../evaluations/demo-runs";
import { session } from "../sessions/demo-session";
import Sidebar from "../sidebar";
import "../observation-list.css";
import "./datasets.css";

export const metadata = { title: "Datasets | Voice Agent Lab" };

const datasets = [
  { id: "dataset_demo_voice_v2", name: "Facility Guidance Voice Conversations", version: "v2", state: "Published", category: "Voice", cases: 24, complete: 18, requirements: "Transcript, expected outcome, audio", source: "Synthetic Sessions", expected: "Provide reception hours and tour reservation requirements.", failure: "Reception hours or reservation rules contradict docs.", sessionId: session.id },
  { id: "dataset_demo_text_v1", name: "Reception FAQ", version: "v1", state: "Published", category: "Text", cases: 12, complete: 12, requirements: "Transcript, expected outcome", source: "Synthetic Cases", expected: "State clearly when information is not supported by docs.", failure: "Hallucinate unverified facts.", sessionId: null },
  { id: "dataset_demo_voice_v1", name: "Facility Guidance Voice Conversations", version: "v1", state: "Archived", category: "Voice", cases: 16, complete: null, requirements: "Transcript, expected outcome, audio", source: "Synthetic Sessions", expected: "Provide facility reception hours.", failure: "Reception hours contradict docs.", sessionId: null },
];
const states = [...new Set(datasets.map((dataset) => dataset.state))];
const categories = [...new Set(datasets.map((dataset) => dataset.category))];
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function DatasetsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const term = query.toLowerCase();
  const state = states.find((option) => option === params.state) ?? "";
  const category = categories.find((option) => option === params.category) ?? "";
  const rows = datasets.filter((dataset) =>
    (!state || dataset.state === state) && (!category || dataset.category === category) &&
    [dataset.id, dataset.name].some((value) => value.toLowerCase().includes(term))
  );

  return <div className="shell">
    <Sidebar section="datasets" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><Database size={24} /></span><div>
          <h1>Datasets</h1><p>Manage evaluation dataset versions, cases, and input completeness.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <section className="card panel">
          <h2>Filters</h2>
          <form key={JSON.stringify([query, state, category])} action="/datasets" className="observation-filters">
            <label>Name or ID<input type="search" name="q" placeholder="dataset_demo_…" defaultValue={query} /></label>
            <label>Category<select name="category" defaultValue={category}><option value="">All</option>{categories.map((option) => <option key={option}>{option}</option>)}</select></label>
            <label>Status<select name="state" defaultValue={state}><option value="">All</option>{states.map((option) => <option key={option}>{option}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/datasets">Clear</Link></div>
          </form>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Dataset Versions</h2><span>{rows.length}</span></div>
          {rows.length === 0 ? <p className="observation-list-empty">No matching datasets found.</p> :
            <div className="table-wrap"><table className="dataset-table" aria-label="Evaluation dataset versions">
              <thead><tr>{["Dataset", "Version", "Category", "Status", "Cases", "Completeness", "Source", "Eval Runs"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{rows.map(({ id, name, version, category, state, cases, complete, requirements, source, expected, failure, sessionId }) => {
                const runCount = runs.filter((run) => run.target === id).length;
                return <tr key={id}>
                  <td><details className="dataset-case">
                    <summary>{name}</summary><small>{id}</small>
                    <dl><div><dt>Required Inputs</dt><dd>{requirements}</dd></div><div><dt>Expected Outcome</dt><dd>{expected}</dd></div><div><dt>Failure Condition</dt><dd>{failure}</dd></div></dl>
                    {sessionId && <Link href={`/sessions/${sessionId}`}>Open sample session</Link>}
                  </details></td>
                  <td>{version}</td><td>{category}</td><td><span className="status">{state}</span></td><td>{cases}</td>
                  <td>{complete === null ? "N/A" : `${complete} / ${cases} (${Math.round(complete / cases * 100)}%)`}</td><td>{source}</td>
                  <td>{runCount ? <Link href={`/evaluations?q=${encodeURIComponent(id)}`}>{runCount}</Link> : "0"}</td>
                </tr>;
              })}</tbody>
            </table></div>}
          <p className="dataset-caption">Completeness shows the share of cases with all required inputs populated.</p>
        </section>
      </div>
    </main>
  </div>;
}
