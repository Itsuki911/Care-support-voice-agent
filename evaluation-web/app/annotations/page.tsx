import Link from "next/link";
import { Search, Tag } from "lucide-react";
import Sidebar from "../sidebar";
import { jst } from "../real-data";
import { getAnnotations } from "../trace-session-data";
import "../observation-list.css";
import "./annotations.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Annotations | Voice Agent Lab" };

const kinds = ["session", "trace", "span", "finding", "metric_result", "evaluation"];
const stateOptions = [
  { value: "未確認", label: "Unreviewed" },
  { value: "確認中", label: "In Review" },
  { value: "対応済み", label: "Resolved" },
  { value: "再検証", label: "Re-verify" },
];
const stateLabel = (s: string) => stateOptions.find((o) => o.value === s)?.label ?? s;

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function AnnotationsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const term = query.toLowerCase();
  const kind = kinds.find((option) => option === params.kind) ?? "";
  const status = stateOptions.find((option) => option.value === params.status)?.value ?? "";

  const all = await getAnnotations();
  const rows = all.filter(
    (a) =>
      (!kind || a.target_type === kind) &&
      (!status || a.state === status) &&
      [a.id, a.target_id, a.comment, a.label].some((v) => v.toLowerCase().includes(term))
  );

  return (
    <div className="shell">
      <Sidebar section="annotations" />
      <main className="observation-list">
        <header>
          <div className="heading">
            <span className="home"><Tag size={24} /></span>
            <div>
              <h1>Annotations</h1>
              <p>Review comments attached to sessions, traces, and evaluations.</p>
            </div>
          </div>
          <div className="environment">Environment <strong>Development</strong><span>PostgreSQL</span></div>
        </header>
        <div className="content">
          <section className="card panel">
            <h2>Filters</h2>
            <form key={JSON.stringify([query, kind, status])} action="/annotations" className="observation-filters">
              <label>ID, comment, or label<input type="search" name="q" placeholder="Trace ID, Session ID, comment…" defaultValue={query} /></label>
              <label>Target Type<select name="kind" defaultValue={kind}><option value="">All</option>{kinds.map((option) => <option key={option}>{option}</option>)}</select></label>
              <label>Review Status<select name="status" defaultValue={status}><option value="">All</option>{stateOptions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
              <div className="observation-filter-actions"><button type="submit"><Search size={16} /> Search</button><Link href="/annotations">Clear</Link></div>
            </form>
          </section>
          <section className="card panel">
            <div className="panel-heading"><h2>Review Comments</h2><span>{rows.length}</span></div>
            {rows.length === 0 ? (
              <p className="observation-list-empty">No matching annotations found. Add one directly from any session, trace, or evaluation page.</p>
            ) : (
              <div className="table-wrap">
                <table className="annotations-table" aria-label="Review comments">
                  <thead>
                    <tr>{["Comment", "Target", "Label", "Status", "Manual Score"].map((label) => <th key={label} scope="col">{label}</th>)}</tr>
                  </thead>
                  <tbody>
                    {rows.map((a) => {
                      const href =
                        a.target_type === "session"
                          ? `/sessions/${encodeURIComponent(a.target_id)}#annotations`
                          : a.target_type === "trace"
                            ? `/traces/${encodeURIComponent(a.target_id)}#annotations`
                            : a.target_type === "evaluation"
                              ? `/evaluations/${encodeURIComponent(a.target_id)}#annotations`
                            : null;
                      return (
                        <tr key={a.id}>
                          <td>
                            <p>{a.comment}</p>
                            <small>{a.id.slice(0, 8)} · {a.actor} · {jst(a.created_at)} JST</small>
                          </td>
                          <td>
                            <small>{a.target_type}</small>
                            {href ? <Link href={href}>{a.target_id}</Link> : a.target_id}
                          </td>
                          <td><div className="annotation-labels">{a.label && <span>{a.label}</span>}</div></td>
                          <td><span className="status" data-review={a.state}>{stateLabel(a.state)}</span></td>
                          <td>{a.manual_score !== null ? a.manual_score.toFixed(2) : "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
