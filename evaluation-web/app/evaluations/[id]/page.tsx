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
export const metadata = { title: "Evaluation Details | Voice Agent Lab" };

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
            <Link href="/evaluations">← Back to Evaluations</Link>
            <h1>Evaluation Details</h1>
          </div>
        </header>
        <div className="content">
          {!group ? (
            <section className="card panel">
              <h2>Evaluation Not Found</h2>
              <p>Check the selected date range or telemetry connection status.</p>
            </section>
          ) : (
            <>
              <section className="card panel">
                <div className="panel-heading">
                  <h2>Overview</h2>
                  <span>{group.scores.length} metrics</span>
                </div>
                <p>Session: {group.sessionId ? <Link href={`/sessions/${encodeURIComponent(group.sessionId)}`}>{group.sessionId}</Link> : "Unlinked"}</p>
                <p>Last Evaluated: {jst(group.time)} JST · Avg Score: {avg(group.scores.map(s => s.value))?.toFixed(2) ?? "N/A"}</p>
                <p>Total Eval LLM Cost: {usd(evaluationCost(group.scores))}</p>
              </section>
              <section className="card panel">
                <div className="panel-heading">
                  <h2>Scores</h2>
                  <span>{group.scores.length}</span>
                </div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Metric</th>
                        <th>Recorded (JST)</th>
                        <th>Trace</th>
                        <th>Judge</th>
                        <th>Eval Config</th>
                        <th>Score</th>
                        <th>Result</th>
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
                  <h2>Annotations</h2>
                  <span>{annotations.length}</span>
                </div>
                <InlineAnnotationBox
                  targetType="evaluation"
                  targetId={id}
                  initialItems={annotations}
                  title="Add annotation to this evaluation"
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
