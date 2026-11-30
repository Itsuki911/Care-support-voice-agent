import Link from "next/link";
import { Search, Tag } from "lucide-react";
import Sidebar from "../sidebar";
import { jst } from "../real-data";
import { getAnnotations } from "../trace-session-data";
import "../observation-list.css";
import "./annotations.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "アノテーション一覧 | Voice Agent Lab" };

const kinds = ["session", "trace", "span", "finding", "metric_result", "evaluation"];
const states = ["未確認", "確認中", "対応済み", "再検証"];

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function AnnotationsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q.trim() : "";
  const term = query.toLowerCase();
  const kind = kinds.find((option) => option === params.kind) ?? "";
  const status = states.find((option) => option === params.status) ?? "";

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
            <span className="home"><Tag size={27} /></span>
            <div>
              <h1>アノテーション一覧</h1>
              <p>トレース・セッション・評価の詳細から登録されたレビューコメントを PostgreSQL で管理します。</p>
            </div>
          </div>
          <div className="environment">環境 <strong>Development</strong><span>Supabase 接続</span></div>
        </header>
        <div className="content">
          <section className="card panel">
            <h2>検索条件</h2>
            <form key={JSON.stringify([query, kind, status])} action="/annotations" className="observation-filters">
              <label>ID・コメント・ラベル<input type="search" name="q" placeholder="Trace ID / Session ID / コメント…" defaultValue={query} /></label>
              <label>対象種別<select name="kind" defaultValue={kind}><option value="">すべて</option>{kinds.map((option) => <option key={option}>{option}</option>)}</select></label>
              <label>レビュー状態<select name="status" defaultValue={status}><option value="">すべて</option>{states.map((option) => <option key={option}>{option}</option>)}</select></label>
              <div className="observation-filter-actions"><button type="submit"><Search size={16} /> 検索</button><Link href="/annotations">条件を解除</Link></div>
            </form>
          </section>
          <section className="card panel">
            <div className="panel-heading"><h2>レビューコメント</h2><span>{rows.length} 件</span></div>
            {rows.length === 0 ? (
              <p className="observation-list-empty">一致するアノテーションがありません。各詳細画面から直接追加できます。</p>
            ) : (
              <div className="table-wrap">
                <table className="annotations-table" aria-label="レビューコメント一覧">
                  <thead>
                    <tr>{["コメント", "対象", "ラベル", "レビュー状態", "手動スコア"].map((label) => <th key={label} scope="col">{label}</th>)}</tr>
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
                          <td><span className="status" data-review={a.state}>{a.state}</span></td>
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
