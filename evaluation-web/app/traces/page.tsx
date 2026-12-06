import Link from "next/link";
import Sidebar from "../sidebar";
import ConditionFilterBar, { type ConditionSpec } from "../components/condition-filter-bar";
import { paginate, Pages } from "../pagination";
import { getObservations, groupTraces, jst, selectedRange, usd } from "../real-data";
import "../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "トレース一覧 | Voice Agent Lab" };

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

export default async function TracesPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const q = strParam(params.q);
  const term = q.toLowerCase();
  const from = strParam(params.from);
  const to = strParam(params.to);
  const model = strParam(params.model);
  const costMinStr = strParam(params.costMin);
  const costMaxStr = strParam(params.costMax);
  const errorFilter = strParam(params.error);

  const costMin = numParam(costMinStr);
  const costMax = numParam(costMaxStr);

  const range = await resolveFilterRange(from, to);
  const result = await getObservations(range);
  const allTraces = groupTraces(result.data);

  const modelOptions = [
    ...new Set(allTraces.flatMap(t => (t.model === "N/A" ? [] : t.model.split(", ")))),
  ].sort().map(m => ({ value: m, label: m }));

  const rows = allTraces.filter(t => {
    if (term && ![t.id, t.sessionId || "", t.model, ...t.items.map(o => o.name || "")].some(value => value.toLowerCase().includes(term))) {
      return false;
    }
    if (model) {
      const models = t.model === "N/A" ? [] : t.model.split(", ");
      if (!models.includes(model)) return false;
    }
    if (costMin !== null && (t.cost === null || t.cost < costMin)) return false;
    if (costMax !== null && (t.cost === null || t.cost > costMax)) return false;
    if (errorFilter === "yes" && t.errors <= 0) return false;
    if (errorFilter === "no" && t.errors > 0) return false;
    return true;
  });

  const paging = paginate(rows, params.page);
  const activeParams: Record<string, string> = {
    ...(q ? { q } : {}),
    ...(from ? { from } : {}),
    ...(to ? { to } : {}),
    ...(model ? { model } : {}),
    ...(costMinStr ? { costMin: costMinStr } : {}),
    ...(costMaxStr ? { costMax: costMaxStr } : {}),
    ...(errorFilter ? { error: errorFilter } : {}),
  };

  const conditions: ConditionSpec[] = [
    { type: "dateRange", key: "period", label: "期間", fromParam: "from", toParam: "to" },
    { type: "select", key: "model", label: "モデル", param: "model", options: modelOptions },
    { type: "numberRange", key: "cost", label: "計測コスト小計", minParam: "costMin", maxParam: "costMax", step: "0.0001", min: "0", unit: "$", placeholderMin: "例: 0.001", placeholderMax: "例: 0.05" },
    {
      type: "select",
      key: "error",
      label: "エラー",
      param: "error",
      options: [
        { value: "yes", label: "エラー有" },
        { value: "no", label: "エラー無" },
      ],
    },
  ];

  return (
    <div className="shell">
      <Sidebar section="traces" />
      <main className="observation-list">
        <header>
          <div>
            <h1>トレース一覧</h1>
          </div>
        </header>
        <div className="content">
          <section className="filter-toolbar" aria-label="検索条件">
            <ConditionFilterBar
              actionPath="/traces"
              searchPlaceholder="キーワードで検索..."
              initialValues={activeParams}
              conditions={conditions}
            />
          </section>
          <section className="section-flat">
            <div className="panel-heading">
              <h2>検索結果</h2>
              <span>{rows.length} 件</span>
            </div>
            {rows.length === 0 ? (
              <p>条件に一致するトレースはありません。</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>トレースID</th>
                      <th>セッションID</th>
                      <th>開始日時（JST）</th>
                      <th>モデル</th>
                      <th>スパン数</th>
                      <th>計測コスト小計</th>
                      <th>エラー</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paging.rows.map(row => (
                      <tr key={row.id}>
                        <td><Link href={`/traces/${encodeURIComponent(row.id)}`}>{row.id}</Link></td>
                        <td>{row.sessionId ? <Link href={`/sessions/${encodeURIComponent(row.sessionId)}`}>{row.sessionId}</Link> : "N/A"}</td>
                        <td>{jst(row.time)}</td>
                        <td>{row.model}</td>
                        <td>{row.items.length}</td>
                        <td>{usd(row.cost)}</td>
                        <td>{row.errors ? `${row.errors} 件` : "観測エラーなし"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Pages page={paging.page} total={paging.total} path="/traces" params={activeParams} />
          </section>
        </div>
      </main>
    </div>
  );
}
