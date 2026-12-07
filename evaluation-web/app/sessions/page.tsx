import Link from "next/link";
import Sidebar from "../sidebar";
import ConditionFilterBar, { type ConditionSpec } from "../components/condition-filter-bar";
import { paginate, Pages } from "../pagination";
import { avg, getObservations, getScores, groupTraces, jst, scoreTrace, selectedRange, usd } from "../real-data";
import "../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Sessions | Voice Agent Lab" };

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

export default async function SessionsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const q = strParam(params.q);
  const term = q.toLowerCase();
  const from = strParam(params.from);
  const to = strParam(params.to);
  const model = strParam(params.model);
  const scoreMinStr = strParam(params.scoreMin);
  const scoreMaxStr = strParam(params.scoreMax);
  const costMinStr = strParam(params.costMin);
  const costMaxStr = strParam(params.costMax);

  const scoreMin = numParam(scoreMinStr);
  const scoreMax = numParam(scoreMaxStr);
  const costMin = numParam(costMinStr);
  const costMax = numParam(costMaxStr);

  const range = await resolveFilterRange(from, to);
  const [observations, scores] = await Promise.all([getObservations(range), getScores(range, true)]);

  const grouped = new Map<string, ReturnType<typeof groupTraces>>();
  for (const trace of groupTraces(observations.data)) {
    if (trace.sessionId) grouped.set(trace.sessionId, [...(grouped.get(trace.sessionId) || []), trace]);
  }

  const allRows = [...grouped].map(([id, traces]) => {
    const traceIds = new Set(traces.map(t => t.id));
    const numbers = scores.data
      .filter(s => (s.subject?.kind === "session" && s.subject.id === id) || traceIds.has(scoreTrace(s) || ""))
      .map(s => s.value);
    const costs = traces.flatMap(t => t.cost === null ? [] : [t.cost]);
    const modelList = [...new Set(traces.flatMap(t => t.model === "N/A" ? [] : t.model.split(", ")))];
    return {
      id,
      time: traces.map(t => t.time).sort()[0],
      modelList,
      models: modelList.join(", ") || "N/A",
      score: avg(numbers),
      cost: costs.length ? costs.reduce((a, b) => a + b, 0) : null,
      count: traces.length,
    };
  });

  const modelOptions = [...new Set(allRows.flatMap(r => r.modelList))].sort().map(m => ({ value: m, label: m }));

  const rows = allRows
    .filter(row => {
      if (term && !row.id.toLowerCase().includes(term) && !row.models.toLowerCase().includes(term)) return false;
      if (model && !row.modelList.includes(model)) return false;
      if (scoreMin !== null && (row.score === null || row.score < scoreMin)) return false;
      if (scoreMax !== null && (row.score === null || row.score > scoreMax)) return false;
      if (costMin !== null && (row.cost === null || row.cost < costMin)) return false;
      if (costMax !== null && (row.cost === null || row.cost > costMax)) return false;
      return true;
    })
    .sort((a, b) => b.time.localeCompare(a.time));

  const paging = paginate(rows, params.page);
  const activeParams: Record<string, string> = {
    ...(q ? { q } : {}),
    ...(from ? { from } : {}),
    ...(to ? { to } : {}),
    ...(model ? { model } : {}),
    ...(scoreMinStr ? { scoreMin: scoreMinStr } : {}),
    ...(scoreMaxStr ? { scoreMax: scoreMaxStr } : {}),
    ...(costMinStr ? { costMin: costMinStr } : {}),
    ...(costMaxStr ? { costMax: costMaxStr } : {}),
  };

  const conditions: ConditionSpec[] = [
    { type: "dateRange", key: "period", label: "Date Range", fromParam: "from", toParam: "to" },
    { type: "select", key: "model", label: "Model", param: "model", options: modelOptions },
    { type: "numberRange", key: "score", label: "Avg Score", minParam: "scoreMin", maxParam: "scoreMax", step: "0.01", min: "0", max: "1", placeholderMin: "e.g. 0.7", placeholderMax: "e.g. 1.0" },
    { type: "numberRange", key: "cost", label: "Cost", minParam: "costMin", maxParam: "costMax", step: "0.0001", min: "0", unit: "$", placeholderMin: "e.g. 0.001", placeholderMax: "e.g. 0.05" },
  ];

  return (
    <div className="shell">
      <Sidebar section="sessions" />
      <main className="observation-list">
        <header>
          <div>
            <h1>Sessions</h1>
          </div>
        </header>
        <div className="content">
          <section className="filter-toolbar" aria-label="Search filters">
            <ConditionFilterBar
              actionPath="/sessions"
              searchPlaceholder="Search sessions or models..."
              initialValues={activeParams}
              conditions={conditions}
            />
          </section>
          <section className="section-flat">
            <div className="panel-heading">
              <h2>Results</h2>
              <span>{rows.length} sessions</span>
            </div>
            {rows.length === 0 ? (
              <p>No sessions match the selected filters.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Session ID</th>
                      <th>Started (JST)</th>
                      <th>Model</th>
                      <th>Traces</th>
                      <th>Avg Score</th>
                      <th>Measured Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paging.rows.map(row => (
                      <tr key={row.id}>
                        <td><Link href={`/sessions/${encodeURIComponent(row.id)}`}>{row.id}</Link></td>
                        <td>{jst(row.time)}</td>
                        <td>{row.models}</td>
                        <td>{row.count}</td>
                        <td>{row.score?.toFixed(2) ?? "N/A"}</td>
                        <td>{usd(row.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Pages page={paging.page} total={paging.total} path="/sessions" params={activeParams} />
          </section>
        </div>
      </main>
    </div>
  );
}
