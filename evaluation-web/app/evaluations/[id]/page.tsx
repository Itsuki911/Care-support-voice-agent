import Link from "next/link";
import Sidebar from "../../sidebar";
import InlineAnnotationBox from "../../annotations/inline-annotation-box";
import { avg, jst, scoreTrace, selectedRange, usd } from "../../real-data";
import { getAnnotations } from "../../trace-session-data";
import { getEvaluationDetail, normalizeEvaluationKey } from "../evaluation-data";
import { evaluationCost } from "../evaluation-cost";
import "../../observation-list.css";
import "../evaluations.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "評価詳細 | Voice Agent Lab" };

export default async function EvaluationDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id: encodedId } = await params;
  const id = normalizeEvaluationKey(encodedId);
  const range = await selectedRange();
  const [group, annotations] = await Promise.all([
    getEvaluationDetail(range, id),
    getAnnotations({ targetType: "evaluation", targetId: id }),
  ]);
  return (
    <div className="shell">
      <Sidebar section="evaluations" />
      <main className="observation-list">
        <header>
          <div>
            <Link href="/evaluations">← 評価結果一覧</Link>
            <h1>評価詳細</h1>
          </div>
        </header>
        <div className="content">
          {!group ? (
            <section className="card panel">
              <h2>評価が見つかりません</h2>
              <p>対象期間またはデータの取得状態を確認してください。</p>
            </section>
          ) : (
            <>
              <section className="card panel">
                <div className="panel-heading">
                  <h2>評価の概要</h2>
                  <span>{group.scores.length} 指標</span>
                </div>
                <p>セッション: {group.sessionId ? <Link href={`/sessions/${encodeURIComponent(group.sessionId)}`}>{group.sessionId}</Link> : "未紐付け"}</p>
                <p>最終評価日時: {jst(group.time)} JST · 平均スコア: {avg(group.scores.map(s => s.value))?.toFixed(2) ?? "N/A"}</p>
                <p>評価 LLM の合計コスト: {usd(evaluationCost(group.scores))}</p>
              </section>
              <section className="card panel">
                <div className="panel-heading">
                  <h2>評価結果</h2>
                  <span>{group.scores.length} 件</span>
                </div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>評価指標</th>
                        <th>記録日時（JST）</th>
                        <th>トレース</th>
                        <th>Judge</th>
                        <th>評価設定</th>
                        <th>スコア</th>
                        <th>判定</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...group.scores].sort((a, b) => b.timestamp.localeCompare(a.timestamp)).map(score => {
                        const trace = scoreTrace(score);
                        return (
                          <tr key={score.id}>
                            <td>{score.name}</td>
                            <td>{jst(score.timestamp)}</td>
                            <td>{trace ? <Link href={`/traces/${encodeURIComponent(trace)}`}>{trace}</Link> : "N/A"}</td>
                            <td>{score.metadata?.judge_model_id || "N/A"}</td>
                            <td>{score.metadata?.eval_config_version || "N/A"}</td>
                            <td>{score.value.toFixed(2)}</td>
                            <td>{typeof score.metadata?.passed === "boolean" ? (score.metadata.passed ? "PASS" : "FAIL") : "N/A"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
              <section className="card panel" id="annotations">
                <div className="panel-heading">
                  <h2>アノテーション（この評価）</h2>
                  <span>{annotations.length} 件</span>
                </div>
                <InlineAnnotationBox
                  targetType="evaluation"
                  targetId={id}
                  initialItems={annotations}
                  title="この評価にアノテーションを追加"
                  hideTargetMeta
                />
              </section>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
