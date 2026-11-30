import Link from "next/link";
import Sidebar from "../../sidebar";
import { getObservations, getScores, groupTraces, jst, scoreTrace, selectedRange, usd } from "../../real-data";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "トレース詳細 | Voice Agent Lab" };
export default async function TracePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const range = await selectedRange();
  const [observations, scores] = await Promise.all([getObservations(range, { traceId: id }), getScores(range, true)]);
  const trace = groupTraces(observations.data).find(t => t.id === id);
  const relevant = scores.data.filter(s => scoreTrace(s) === id);
  return <div className="shell"><Sidebar section="traces" /><main className="observation-list"><header><div><h1>トレース詳細</h1><p>{id}</p></div></header><div className="content">
    <section className="card panel"><p>観測: {observations.source} · 評価: {scores.source}</p><p>セッション: {trace?.sessionId ? <Link href={`/sessions/${encodeURIComponent(trace.sessionId)}`}>{trace.sessionId}</Link> : "N/A"}</p><p>モデル: {trace?.model || "N/A"} · 計測コスト小計: {usd(trace?.cost ?? null)}</p><p>入出力・会話本文は取得していません。</p><Link href="/traces">← トレース一覧</Link></section>
    <section className="card panel"><h2>スパン</h2>{trace ? <div className="table-wrap"><table><thead><tr><th>開始日時（JST）</th><th>名前</th><th>種類</th><th>モデル</th><th>所要時間</th><th>状態</th></tr></thead><tbody>{trace.items.map(o => <tr key={o.id}><td>{jst(o.startTime)}</td><td>{o.name || "N/A"}</td><td>{o.type || "N/A"}</td><td>{o.model || "N/A"}</td><td>{typeof o.latency === "number" ? `${o.latency.toFixed(2)} s` : "N/A"}</td><td>{o.level || "N/A"}</td></tr>)}</tbody></table></div> : <p>{observations.source === "取得失敗" ? "観測データを取得できません。" : "観測データがありません。"}</p>}</section>
    <section className="card panel"><h2>記録済み評価</h2>{relevant.length ? <div className="table-wrap"><table><thead><tr><th>日時（JST）</th><th>指標</th><th>スコア</th><th>判定</th></tr></thead><tbody>{relevant.map(s => <tr key={s.id}><td>{jst(s.timestamp)}</td><td>{s.name}</td><td>{s.value.toFixed(2)}</td><td>{typeof s.metadata?.passed === "boolean" ? (s.metadata.passed ? "PASS" : "FAIL") : "N/A"}</td></tr>)}</tbody></table></div> : <p>{scores.source === "取得失敗" ? "評価データを取得できません。" : "記録済み評価がありません。"}</p>}</section>
  </div></main></div>;
}
