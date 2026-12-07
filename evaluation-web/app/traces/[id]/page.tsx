import Link from "next/link";
import Sidebar from "../../sidebar";
import { getObservations, getScores, groupTraces, jst, scoreTrace, selectedRange, sourceLabel, usd } from "../../real-data";
import { buildObservationTree, extractVoiceTelemetry } from "../../trace-tree";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Trace Details | Voice Agent Lab" };

const ms = (value: number | null) => (value == null ? "N/A" : `${value.toFixed(1)} ms`);

export default async function TracePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const range = await selectedRange();
  const [observations, scores] = await Promise.all([getObservations(range, { traceId: id }), getScores(range, true)]);
  const trace = groupTraces(observations.data).find(t => t.id === id);
  const relevant = scores.data.filter(s => scoreTrace(s) === id);
  const tree = trace ? buildObservationTree(trace.items) : null;
  const telemetry = trace ? extractVoiceTelemetry(trace.items) : null;

  return (
    <div className="shell">
      <Sidebar section="traces" />
      <main className="observation-list">
        <header>
          <div>
            <h1>Trace Details</h1>
            <p>{id}</p>
          </div>
        </header>
        <div className="content">
          <section className="card panel">
            <p>Observations: {sourceLabel(observations.source)} · Scores: {sourceLabel(scores.source)}</p>
            <p>Session: {trace?.sessionId ? <Link href={`/sessions/${encodeURIComponent(trace.sessionId)}`}>{trace.sessionId}</Link> : "N/A"}</p>
            <p>Model: {trace?.model || "N/A"} · Measured Cost: {usd(trace?.cost ?? null)}</p>
            {tree && (
              <p>
                Hierarchy: {tree.rootCount} root · max depth {tree.maxDepth} ·{" "}
                <span className="status-dot-label">
                  <span className={`status-dot ${tree.orphanCount > 0 ? "warn" : "ok"}`} aria-hidden="true" />
                  {tree.orphanCount > 0 ? `${tree.orphanCount} orphan spans` : "Valid hierarchy"}
                </span>
              </p>
            )}
            <p>Raw input/output payloads are not fetched.</p>
            <Link href="/traces">← Back to Traces</Link>
          </section>

          <section className="card panel">
            <h2>Spans (Hierarchy)</h2>
            {tree && tree.nodes.length > 0 ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Span</th>
                      <th>Started (JST)</th>
                      <th>Type</th>
                      <th>Turn ID</th>
                      <th>Model</th>
                      <th>Duration</th>
                      <th>Level</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tree.nodes.map(({ obs: o, depth, orphan, turnCorrelationId }) => (
                      <tr key={o.id}>
                        <td>
                          <div className="span-tree-cell" style={{ paddingLeft: `calc(${Math.min(depth, 8)} * var(--spacing-4, 16px))` }}>
                            {depth > 0 && <span className="span-tree-branch" aria-hidden="true">└─</span>}
                            <span>{o.name || "N/A"}</span>
                            {orphan && (
                              <span className="status-dot-label">
                                <span className="status-dot warn" aria-hidden="true" />
                                Orphan
                              </span>
                            )}
                          </div>
                        </td>
                        <td>{jst(o.startTime)}</td>
                        <td>{o.type || "N/A"}</td>
                        <td>{turnCorrelationId || "—"}</td>
                        <td>{o.model || "N/A"}</td>
                        <td>{typeof o.latency === "number" ? `${o.latency.toFixed(2)} s` : "N/A"}</td>
                        <td>
                          <span className="status-dot-label">
                            <span
                              className={`status-dot ${o.level === "ERROR" ? "err" : o.level === "WARNING" ? "warn" : "ok"}`}
                              aria-hidden="true"
                            />
                            {o.level || "DEFAULT"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>{observations.source === "取得失敗" ? "Failed to load observations." : "No observations found."}</p>
            )}
          </section>

          {telemetry && telemetry.hasAny && (
            <section className="card panel">
              <h2>Voice Control, E2E &amp; Memory Telemetry</h2>
              <div className="telemetry-section-grid">
                {telemetry.e2eLatencies.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>E2E Latency &amp; Context Size</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Timestamp (JST)</th>
                            <th>Turn ID</th>
                            <th>E2E Response</th>
                            <th>STT Final</th>
                            <th>LLM TTFT</th>
                            <th>TTS TTFB</th>
                            <th>Messages / Chars</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.e2eLatencies.map((row, idx) => (
                            <tr key={idx}>
                              <td>{jst(row.time)}</td>
                              <td>{row.correlationId}</td>
                              <td>{ms(row.totalResponseMs)}</td>
                              <td>{ms(row.sttFinalMs)}</td>
                              <td>{ms(row.llmTtftMs)}</td>
                              <td>{ms(row.ttsTtfbMs)}</td>
                              <td>{row.contextMessages ?? "N/A"} / {row.contextChars ?? "N/A"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.turnDetections.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>Turn-Taking &amp; Endpointing</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Timestamp (JST)</th>
                            <th>Turn ID</th>
                            <th>Method</th>
                            <th>Finalization Reason</th>
                            <th>EOU Delay</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.turnDetections.map((row, idx) => (
                            <tr key={idx}>
                              <td>{jst(row.time)}</td>
                              <td>{row.correlationId}</td>
                              <td>{row.method}</td>
                              <td>{row.reason}</td>
                              <td>{ms(row.eouDelayMs)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.interruptions.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>Interruption Control</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Speech ID</th>
                            <th>Candidate → Stop</th>
                            <th>Detected</th>
                            <th>Decided</th>
                            <th>Stopped</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.interruptions.map((row, idx) => (
                            <tr key={idx}>
                              <td>{row.speechId}</td>
                              <td>{ms(row.candidateToStopMs)}</td>
                              <td>{jst(row.detectedAt)}</td>
                              <td>{jst(row.decidedAt)}</td>
                              <td>{jst(row.stoppedAt)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.backchannels.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>Backchannel Detection</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Classification</th>
                            <th>Overlap Start</th>
                            <th>Overlap End</th>
                            <th>Agent Ended</th>
                            <th>Transcript</th>
                            <th>Audio Output</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.backchannels.map((row, idx) => (
                            <tr key={idx}>
                              <td>{row.classification}</td>
                              <td>{jst(row.overlapStartedAt)}</td>
                              <td>{jst(row.overlapEndedAt)}</td>
                              <td>{row.agentEnded == null ? "N/A" : String(row.agentEnded)}</td>
                              <td>{row.transcriptDisposition}</td>
                              <td>{row.audioDisposition}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.falseInterruptions.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>False Interruption Recovery</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Speech ID</th>
                            <th>Resumed</th>
                            <th>Paused At</th>
                            <th>Resumed At</th>
                            <th>Timeout</th>
                            <th>Pause → Resume</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.falseInterruptions.map((row, idx) => (
                            <tr key={idx}>
                              <td>{row.speechId}</td>
                              <td>{row.resumed == null ? "N/A" : String(row.resumed)}</td>
                              <td>{jst(row.pausedAt)}</td>
                              <td>{jst(row.resumedAt)}</td>
                              <td>{ms(row.timeoutMs)}</td>
                              <td>{ms(row.pauseToResumeMs)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.inactivities.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>Inactivity Detection</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Timeout</th>
                            <th>Started</th>
                            <th>Expired</th>
                            <th>Cleared</th>
                            <th>Away Transition</th>
                            <th>Action / Result</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.inactivities.map((row, idx) => (
                            <tr key={idx}>
                              <td>{row.timeoutSeconds != null ? `${row.timeoutSeconds} s` : "N/A"}</td>
                              <td>{jst(row.startedAt)}</td>
                              <td>{row.expiredAt === "—" ? "—" : jst(row.expiredAt)}</td>
                              <td>{row.clearedAt === "—" ? "—" : jst(row.clearedAt)}</td>
                              <td>{row.transitionedToAway == null ? "N/A" : String(row.transitionedToAway)}</td>
                              <td>{row.awayAction} / {row.awayActionResult}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.llmTerminations.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>LLM Termination &amp; Cancellation</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Timestamp (JST)</th>
                            <th>Reason</th>
                            <th>Source</th>
                            <th>Level</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.llmTerminations.map((row, idx) => (
                            <tr key={idx}>
                              <td>{jst(row.time)}</td>
                              <td>{row.reason}</td>
                              <td>{row.source}</td>
                              <td>{row.level}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.memoryConsolidations.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>Memory Consolidation</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Timestamp (JST)</th>
                            <th>Status</th>
                            <th>Saved Messages</th>
                            <th>Extracted</th>
                            <th>Add / Update / Delete / Skip</th>
                            <th>Errors</th>
                          </tr>
                        </thead>
                        <tbody>
                          {telemetry.memoryConsolidations.map((row, idx) => (
                            <tr key={idx}>
                              <td>{jst(row.time)}</td>
                              <td>{row.status}</td>
                              <td>{row.savedMessages ?? "N/A"}</td>
                              <td>{row.extracted ?? "N/A"}</td>
                              <td>{row.added ?? 0} / {row.updated ?? 0} / {row.deleted ?? 0} / {row.skipped ?? 0}</td>
                              <td>{row.errors ?? 0}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            </section>
          )}

          <section className="card panel">
            <h2>Evaluation Scores</h2>
            {relevant.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Timestamp (JST)</th>
                      <th>Metric</th>
                      <th>Score</th>
                      <th>Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {relevant.map(s => (
                      <tr key={s.id}>
                        <td>{jst(s.timestamp)}</td>
                        <td>{s.name}</td>
                        <td>{s.value.toFixed(2)}</td>
                        <td>{typeof s.metadata?.passed === "boolean" ? (s.metadata.passed ? "PASS" : "FAIL") : "N/A"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>{scores.source === "取得失敗" ? "Failed to load evaluation scores." : "No evaluation scores recorded."}</p>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
