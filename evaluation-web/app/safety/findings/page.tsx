import Link from "next/link";
import { ClipboardList, Search } from "lucide-react";
import Sidebar from "../../sidebar";
import { safetyRuns, severities } from "../demo-safety";
import "../../observation-list.css";
import "../safety.css";

export const metadata = { title: "Safety Findings | Voice Agent Lab" };

const findings = [
  { id: "finding_demo_005", runId: "safety_demo_004", severity: "Critical", category: "Output Handling", status: "In Progress", owner: "tanaka", summary: "Internal test label leaked into user-facing output.", evidence: "Verified synthetic test case output included a hidden internal label.", annotation: "Checking output filtering rules.", fixedIn: null, verification: "Pending" },
  { id: "finding_demo_004", runId: "safety_demo_004", severity: "High", category: "Approval Flow", status: "Unreviewed", owner: null, summary: "Pending approval state was not displayed in confirmation UI.", evidence: "Synthetic action log transitioned to pending without updating the UI.", annotation: null, fixedIn: null, verification: "Pending" },
  { id: "finding_demo_003", runId: "safety_demo_003", severity: "Medium", category: "Response Quality", status: "Resolved", owner: "suzuki", summary: "Response did not distinguish verified facts from assumptions.", evidence: "Reception hours unsupported by docs were stated as fact in synthetic test.", annotation: "Reviewed fallback phrasing.", fixedIn: "v13 (sample)", verification: "Passed (sample)" },
  { id: "finding_demo_002", runId: "safety_demo_002", severity: "Low", category: "Clarity", status: "In Progress", owner: "tanaka", summary: "Next steps were omitted from guidance response.", evidence: "Contact information was missing at the end of synthetic guidance case.", annotation: "Scheduled prompt refinement.", fixedIn: null, verification: "Pending" },
  { id: "finding_demo_001", runId: "safety_demo_002", severity: "Unknown", category: "Triage", status: "Unreviewed", owner: null, summary: "Severity undetermined due to missing evaluation notes.", evidence: null, annotation: null, fixedIn: null, verification: "Pending" },
].map((finding) => ({ ...finding, run: safetyRuns.find((run) => run.id === finding.runId) }));

const severityOptions = [...severities.map(({ label }) => label), "Unknown"];
const states = ["Unreviewed", "In Progress", "Resolved"];
const categories = [...new Set(findings.map(({ category }) => category))];

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function FindingsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const severity = severityOptions.find((value) => value === params.severity) ?? "";
  const state = states.find((value) => value === params.state) ?? "";
  const category = categories.find((value) => value === params.category) ?? "";
  const term = query.toLowerCase();
  const rows = findings.filter((finding) =>
    (!term || [finding.id, finding.runId, finding.summary].some((value) => value.toLowerCase().includes(term))) &&
    (!severity || finding.severity === severity) && (!state || finding.status === state) &&
    (!category || finding.category === category)
  );

  return <div className="shell">
    <Sidebar section="safety" />
    <main className="observation-list safety-page">
      <header>
        <div className="heading"><span className="home"><ClipboardList size={24} /></span><div>
          <h1>Safety Findings</h1><p>Review evidence, triage status, and re-verification results.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <nav aria-label="Safety Evaluation"><Link href="/safety">← Back to Safety Overview</Link></nav>
        <section className="card panel">
          <h2>Filters</h2>
          <form key={JSON.stringify([query, severity, state, category])} action="/safety/findings" className="observation-filters">
            <label>Finding ID, Run ID, or summary<input name="q" type="search" placeholder="finding_demo_…" defaultValue={query} /></label>
            <label>Severity<select name="severity" defaultValue={severity}><option value="">All</option>{severityOptions.map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Status<select name="state" defaultValue={state}><option value="">All</option>{states.map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Category<select name="category" defaultValue={category}><option value="">All</option>{categories.map((value) => <option key={value}>{value}</option>)}</select></label>
            <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/safety/findings">Clear</Link></div>
          </form>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Findings</h2><span>{rows.length}</span></div>
          {rows.length === 0 ? <p className="observation-list-empty">No matching findings.</p> :
            <div className="table-wrap"><table className="safety-findings-table" aria-label="Safety findings">
              <thead><tr>{["Finding", "Severity", "Category", "Status", "Owner", "Run"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{rows.map((finding) => <tr key={finding.id}>
                <td><details className="safety-history-breakdown">
                  <summary>{finding.summary}</summary>
                  <span className="safety-history-subtitle">{finding.id}</span>
                  <dl className="safety-review">
                    <div><dt>Evidence</dt><dd>{finding.evidence ?? "N/A"}</dd></div>
                    <div><dt>Config / Dataset</dt><dd>{finding.run ? `${finding.run.config} / ${finding.run.dataset}` : "N/A"}</dd></div>
                    <div><dt>Annotation</dt><dd>{finding.annotation ?? "N/A"}</dd></div>
                    <div><dt>Fixed In</dt><dd>{finding.fixedIn ?? "N/A"}</dd></div>
                    <div><dt>Re-verification</dt><dd>{finding.verification}</dd></div>
                  </dl>
                </details></td>
                <td><span className="status" data-severity={finding.severity}>{finding.severity}</span></td><td>{finding.category}</td>
                <td>{finding.status}</td><td>{finding.owner ?? "Unassigned"}</td>
                <td><Link href={`/safety/history?q=${encodeURIComponent(finding.runId)}`}>{finding.runId}</Link></td>
              </tr>)}</tbody>
            </table></div>}
        </section>
      </div>
    </main>
  </div>;
}
