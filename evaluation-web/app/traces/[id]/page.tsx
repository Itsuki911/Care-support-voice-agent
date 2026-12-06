import Link from "next/link";
import Sidebar from "../../sidebar";
import { getObservations, getScores, groupTraces, jst, scoreTrace, selectedRange, usd } from "../../real-data";
import { buildObservationTree, extractVoiceTelemetry } from "../../trace-tree";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "トレース詳細 | Voice Agent Lab" };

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
            <h1>トレース詳細</h1>
            <p>{id}</p>
          </div>
        </header>
        <div className="content">
          <section className="card panel">
            <p>観測: {observations.source} · 評価: {scores.source}</p>
            <p>セッション: {trace?.sessionId ? <Link href={`/sessions/${encodeURIComponent(trace.sessionId)}`}>{trace.sessionId}</Link> : "N/A"}</p>
            <p>モデル: {trace?.model || "N/A"} · 計測コスト小計: {usd(trace?.cost ?? null)}</p>
            {tree && (
              <p>
                親子構造: ルート {tree.rootCount} 件 · 最大階層 {tree.maxDepth} ·{" "}
                <span className="status-dot-label">
                  <span className={`status-dot ${tree.orphanCount > 0 ? "warn" : "ok"}`} aria-hidden="true" />
                  {tree.orphanCount > 0 ? `親欠損スパン ${tree.orphanCount} 件` : "親子リンク正常"}
                </span>
              </p>
            )}
            <p>入出力・会話本文は取得していません。</p>
            <Link href="/traces">← トレース一覧</Link>
          </section>

          <section className="card panel">
            <h2>スパン（親子ツリー）</h2>
            {tree && tree.nodes.length > 0 ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>名前（階層）</th>
                      <th>開始日時（JST）</th>
                      <th>種類</th>
                      <th>相関ターンID</th>
                      <th>モデル</th>
                      <th>所要時間</th>
                      <th>状態</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tree.nodes.map(({ obs: o, depth, orphan }) => (
                      <tr key={o.id}>
                        <td>
                          <div className="span-tree-cell" style={{ paddingLeft: `calc(${Math.min(depth, 8)} * var(--spacing-4, 16px))` }}>
                            {depth > 0 && <span className="span-tree-branch" aria-hidden="true">└─</span>}
                            <span>{o.name || "N/A"}</span>
                            {orphan && (
                              <span className="status-dot-label">
                                <span className="status-dot warn" aria-hidden="true" />
                                親欠損
                              </span>
                            )}
                          </div>
                        </td>
                        <td>{jst(o.startTime)}</td>
                        <td>{o.type || "N/A"}</td>
                        <td>{o.metadata && typeof o.metadata["turn.correlation_id"] === "string" ? String(o.metadata["turn.correlation_id"]) : (o.metadata && typeof o.metadata["turn_id"] === "string" ? String(o.metadata["turn_id"]) : "—")}</td>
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
              <p>{observations.source === "取得失敗" ? "観測データを取得できません。" : "観測データがありません。"}</p>
            )}
          </section>

          {telemetry && telemetry.hasAny && (
            <section className="card panel">
              <h2>音声制御・E2E・Memory テレメトリ</h2>
              <div className="telemetry-section-grid">
                {telemetry.e2eLatencies.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>E2E レイテンシ・コンテキスト規模</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>日時（JST）</th>
                            <th>相関ターンID</th>
                            <th>E2E総応答</th>
                            <th>STT確定</th>
                            <th>LLM TTFT</th>
                            <th>TTS TTFB</th>
                            <th>履歴件数 / 文字数</th>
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
                              <td>{row.contextMessages ?? "N/A"} 件 / {row.contextChars ?? "N/A"} 文字</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {telemetry.turnDetections.length > 0 && (
                  <div className="telemetry-subpanel">
                    <h3>発話交代・終了判定</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>日時（JST）</th>
                            <th>相関ターンID</th>
                            <th>判定方式</th>
                            <th>最終確定理由</th>
                            <th>EOU遅延</th>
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
                    <h3>割り込み制御</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>speech_id</th>
                            <th>検知→停止経過</th>
                            <th>検知時刻</th>
                            <th>判定時刻</th>
                            <th>停止時刻</th>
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
                    <h3>相槌検出</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>区分</th>
                            <th>重なり開始</th>
                            <th>重なり終了</th>
                            <th>agent_ended</th>
                            <th>文字起こし扱い</th>
                            <th>音声出力扱い</th>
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
                    <h3>誤割り込みからの復帰</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>speech_id</th>
                            <th>resumed</th>
                            <th>一時停止時刻</th>
                            <th>再開時刻</th>
                            <th>適用タイムアウト</th>
                            <th>停止→再開時間</th>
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
                    <h3>長時間の沈黙検出</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>設定秒数</th>
                            <th>タイマー起点</th>
                            <th>満了時刻</th>
                            <th>解除時刻</th>
                            <th>away遷移</th>
                            <th>アクション / 結果</th>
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
                    <h3>LLM 異常終了・キャンセル分類</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>日時（JST）</th>
                            <th>理由分類</th>
                            <th>発生元</th>
                            <th>レベル</th>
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
                    <h3>Memory 保存・統合結果</h3>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>日時（JST）</th>
                            <th>状態</th>
                            <th>保存発言数</th>
                            <th>抽出</th>
                            <th>新規 / 更新 / 削除 / スキップ</th>
                            <th>エラー数</th>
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
            <h2>記録済み評価</h2>
            {relevant.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>日時（JST）</th>
                      <th>指標</th>
                      <th>スコア</th>
                      <th>判定</th>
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
              <p>{scores.source === "取得失敗" ? "評価データを取得できません。" : "記録済み評価がありません。"}</p>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
