import Link from "next/link";
import { Clock3, Search } from "lucide-react";
import Sidebar from "../../sidebar";
import { active, versions } from "../agent/demo-settings";
import "../../observation-list.css";
import "../evaluator/evaluator.css";

export const metadata = { title: "Config History | Voice Agent Lab" };

const entries = [
  ...versions.map((version) => ({
    id: version.id, type: "Agent", href: "/config/agent", date: version.date,
    author: version.author, state: version.id === active.id ? "Active" : "Previous",
    summary: version.description,
  })),
  { id: "v5", type: "Evaluator", href: "/config/evaluator", date: "2025/01/21 10:10", author: "suzuki", state: "Active", summary: "Updated judge model and DeepEval metric set." },
  { id: "v3", type: "Safety", href: "/config/safety", date: "2025/01/20 11:00", author: "tanaka", state: "Active", summary: "Configured default reviewer and redacted report retention." },
  { id: "v2", type: "Observability", href: "/config/observability", date: "2025/01/20 09:45", author: "suzuki", state: "Active", summary: "Configured trace sampling rate and log retention." },
].sort((a, b) => b.date.localeCompare(a.date));

const types = [...new Set(entries.map((entry) => entry.type))];
const states = ["Active", "Previous"];
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function ConfigHistoryPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const type = types.find((option) => option === params.type) ?? "";
  const state = states.find((option) => option === params.state) ?? "";
  const term = query.toLowerCase();
  const rows = entries.filter((entry) =>
    (!type || entry.type === type) && (!state || entry.state === state) &&
    [entry.id, entry.author, entry.summary].some((value) => value.toLowerCase().includes(term))
  );

  return <div className="shell">
    <Sidebar section="config-history" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><Clock3 size={24} /></span><div>
          <h1>Config History</h1><p>Track configuration versions and active states across modules.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <section className="card panel">
          <h2>Filters</h2>
          <form key={JSON.stringify([query, type, state])} action="/config/history" className="observation-filters">
            <label>Version, author, or summary<input type="search" name="q" placeholder="v12, tanaka..." defaultValue={query} /></label>
            <label>Category<select name="type" defaultValue={type}><option value="">All</option>{types.map((option) => <option key={option}>{option}</option>)}</select></label>
            <label>Status<select name="state" defaultValue={state}><option value="">All</option>{states.map((option) => <option key={option}>{option}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/config/history">Clear</Link></div>
          </form>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Versions</h2><span>{rows.length}</span></div>
          {rows.length === 0 ? <p className="observation-list-empty">No matching configuration versions found.</p> :
            <div className="table-wrap"><table aria-label="Configuration version history">
              <thead><tr>{["Category", "Version", "Status", "Updated (JST)", "Author", "Summary", "Config"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{rows.map(({ id, type, href, date, author, state, summary }) => <tr key={`${type}-${id}`}>
                <td>{type}</td><td><strong>{id}</strong></td><td><span className="status" data-evaluation={state === "Active" ? "評価完了" : undefined}>{state}</span></td>
                <td>{date}</td><td>{author}</td><td style={{ whiteSpace: "normal", minWidth: 190 }}>{summary}</td><td><Link href={href}>Open {type}</Link></td>
              </tr>)}</tbody>
            </table></div>}
          <p className="evaluator-caption">Open links navigate to current settings. Rollback is not connected yet.</p>
        </section>
      </div>
    </main>
  </div>;
}
