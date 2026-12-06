import Link from "next/link";
import Sidebar from "../sidebar";
import ConditionFilterBar, { type ConditionSpec } from "../components/condition-filter-bar";
import { paginate, Pages } from "../pagination";
import { avg, jst, scoreTrace, selectedRange } from "../real-data";
import { getEvaluationGroups } from "./evaluation-data";
import "../observation-list.css";
import "./evaluations.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "評価結果 | Voice Agent Lab" };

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
    { type: "dateRange", key: "evaluatedAt", label: "最終評価日時", fromParam: "from", toParam: "to" },
    { type: "numberRange", key: "avgScore", label: "平均スコア", minParam: "scoreMin", maxParam: "scoreMax", step: "0.01", min: "0", max: "1", placeholderMin: "例: 0.7", placeholderMax: "例: 1.0" },
  ];

  return (
    <div className="shell">
      <Sidebar section="evaluations" />
      <main className="observation-list">
        <header>
          <div>
            <h1>評価結果</h1>
          </div>
        </header>
        <div className="content">
          <section className="filter-toolbar" aria-label="検索条件">
            <ConditionFilterBar
              actionPath="/evaluations"
              searchPlaceholder="セッションID・スコア名・トレースID・Judgeで検索..."
              initialValues={activeParams}
              conditions={conditions}
              extraLinks={[{ href: "/evaluators/monitoring", label: "評価モニタリング →" }]}
            />
          </section>
          <section className="section-flat">
            <div className="panel-heading">
              <h2>セッション別の評価</h2>
              <span>{rows.length} 件</span>
            </div>
            {!rows.length ? (
              <p>条件に一致するスコアはありません。</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>セッション</th>
                      <th>最終評価日時（JST）</th>
                      <th>指標数</th>
                      <th>平均スコア</th>
                      <th>詳細</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paging.rows.map(row => (
                      <tr key={row.key}>
                        <td>{row.sessionId ? <Link href={`/sessions/${encodeURIComponent(row.sessionId)}`}>{row.sessionId}</Link> : "セッション未紐付け"}</td>
                        <td>{jst(row.time)}</td>
                        <td>{row.scores.length}</td>
                        <td>{row.averageScore?.toFixed(2) ?? "N/A"}</td>
                        <td><Link className="evaluation-detail-link" href={`/evaluations/${encodeURIComponent(row.key)}`}>詳細を確認</Link></td>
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
