import Link from "next/link";
import Sidebar from "../sidebar";
import StudioRuns from "./studio-runs";
import ConditionFilterBar, { type ConditionSpec } from "../components/condition-filter-bar";
import { paginate, Pages } from "../pagination";
import { avg, jst, scoreTrace, selectedRange } from "../real-data";
import { getEvaluationGroups } from "./evaluation-data";
import "../observation-list.css";
import "./evaluations.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Evaluations | Voice Agent Lab" };

function strParam(value: string | string[] | undefined): string {
  return typeof value === "string" ? value.trim() : "";
}

function numParam(value: string): number | null {
  if (!value) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function resolveFilterRange(from: string, to: string) {
  const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(new Date());
  if (from && to) return selectedRange(from, to);
  if (from) return selectedRange(from, from > today ? from : today);
  if (to) {
    const base = Date.parse(`${to}T00:00:00+09:00`);
    const startStr = Number.isFinite(base)
      ? new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(new Date(base - 90 * 86400000))
      : to;
    return selectedRange(startStr, to);
  }
  return selectedRange();
}

export default async function EvaluationsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const q = strParam(params.q);
  const term = q.toLowerCase();
  const from = strParam(params.from);
  const to = strParam(params.to);
  const scoreMinStr = strParam(params.scoreMin);
  const scoreMaxStr = strParam(params.scoreMax);

  const scoreMin = numParam(scoreMinStr);
  const scoreMax = numParam(scoreMaxStr);

  const range = await resolveFilterRange(from, to);
  const result = await getEvaluationGroups(range);

  const rows = result.rows
    .map(row => ({
      ...row,
      averageScore: avg(row.scores.map(s => s.value)),
    }))
    .filter(row => {
      if (term && ![row.sessionId || "", ...row.scores.flatMap(s => [s.name, scoreTrace(s) || "", s.metadata?.judge_model_id || ""])].some(value => value.toLowerCase().includes(term))) {
        return false;
      }
      if (scoreMin !== null && (row.averageScore === null || row.averageScore < scoreMin)) return false;
      if (scoreMax !== null && (row.averageScore === null || row.averageScore > scoreMax)) return false;
      return true;
    })
    .sort((a, b) => b.time.localeCompare(a.time));

  const paging = paginate(rows, params.page);
  const activeParams: Record<string, string> = {
    ...(q ? { q } : {}),
    ...(from ? { from } : {}),
    ...(to ? { to } : {}),
    ...(scoreMinStr ? { scoreMin: scoreMinStr } : {}),
    ...(scoreMaxStr ? { scoreMax: scoreMaxStr } : {}),
  };

  const conditions: ConditionSpec[] = [
    { type: "dateRange", key: "evaluatedAt", label: "Evaluated At", fromParam: "from", toParam: "to" },
    { type: "numberRange", key: "avgScore", label: "Avg Score", minParam: "scoreMin", maxParam: "scoreMax", step: "0.01", min: "0", max: "1", placeholderMin: "e.g. 0.7", placeholderMax: "e.g. 1.0" },
  ];

  return (
    <div className="shell">
      <Sidebar section="evaluations" />
      <main className="observation-list">
        <header>
          <div>
            <h1>Evaluations</h1>
            <Link href="/evaluations/execute">Run Evaluation →</Link>
          </div>
        </header>
        <div className="content">
          <StudioRuns />
          <section className="filter-toolbar" aria-label="Search filters">
            <ConditionFilterBar
              actionPath="/evaluations"
              searchPlaceholder="Search session ID, metric, trace ID, or judge..."
              initialValues={activeParams}
              conditions={conditions}
              extraLinks={[{ href: "/evaluators/monitoring", label: "Eval Monitoring →" }]}
            />
          </section>
          <section className="section-flat">
            <div className="panel-heading">
              <h2>Evaluations by Session</h2>
              <span>{rows.length} sessions</span>
            </div>
            {!rows.length ? (
              <p>No scores match the selected filters.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Session</th>
                      <th>Last Evaluated (JST)</th>
                      <th>Metrics</th>
                      <th>Avg Score</th>
                      <th>Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paging.rows.map(row => (
                      <tr key={row.key}>
                        <td>{row.sessionId ? <Link href={`/sessions/${encodeURIComponent(row.sessionId)}`}>{row.sessionId}</Link> : "Unlinked Session"}</td>
                        <td>{jst(row.time)}</td>
                        <td>{row.scores.length}</td>
                        <td>{row.averageScore?.toFixed(2) ?? "N/A"}</td>
                        <td><Link className="evaluation-detail-link" href={`/evaluations/${encodeURIComponent(row.key)}`}>View Details</Link></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Pages page={paging.page} total={paging.total} path="/evaluations" params={activeParams} />
          </section>
        </div>
      </main>
    </div>
  );
}
