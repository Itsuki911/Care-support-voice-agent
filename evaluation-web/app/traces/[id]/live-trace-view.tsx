"use client";

import Link from "next/link";
import { useState } from "react";
import {
  ArrowLeft,
  Bot,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Coins,
  Database,
  Layers3,
  MessageCircle,
  Search,
  UserRound,
} from "lucide-react";
import InlineAnnotationBox from "../../annotations/inline-annotation-box";
import type { Observation, Score } from "../../real-data";
import { observationCost } from "../../observation-metrics";
import { conversationMetrics } from "../../conversation-metrics";
import type { AnnotationRecord, ConversationResponse } from "../../trace-session-data";

function formatJst(s?: string | null): string {
  if (!s || !Number.isFinite(Date.parse(s))) return "N/A";
  return new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(s));
}

function formatJstFull(s?: string | null): string {
  if (!s || !Number.isFinite(Date.parse(s))) return "N/A";
  return new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    dateStyle: "short",
    timeStyle: "medium",
  }).format(new Date(s));
}

function formatUsd(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "N/A";
  return `$${n.toFixed(n > 0 && n < 0.0001 ? 8 : 4)}`;
}

function spanTokens(o: Observation): number | null {
  if (typeof o.totalUsage === "number" && o.totalUsage > 0) return o.totalUsage;
  const i = typeof o.inputUsage === "number" ? o.inputUsage : 0;
  const out = typeof o.outputUsage === "number" ? o.outputUsage : 0;
  return i + out > 0 ? i + out : null;
}

type Props = {
  traceId: string;
  sessionId?: string;
  obsSource: string;
  scoreSource: string;
  model: string;
  totalCost: number | null;
  spans: Observation[];
  scores: Score[];
  conversation: ConversationResponse;
  annotations: AnnotationRecord[];
};

export default function LiveTraceView({
  traceId,
  sessionId,
  obsSource,
  scoreSource,
  model,
  totalCost,
  spans,
  scores,
  conversation,
  annotations,
}: Props) {
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [query, setQuery] = useState("");
  const [knownCostOnly, setKnownCostOnly] = useState(false);

  const term = query.trim().toLowerCase();
  const filtered = spans.filter((sp) => {
    const matchesQuery =
      !term ||
      `${sp.name ?? ""} ${sp.type ?? ""} ${sp.model ?? ""} ${sp.id}`.toLowerCase().includes(term);
    const matchesCost = !knownCostOnly || observationCost(sp) !== null;
    return matchesQuery && matchesCost;
  });

  const safeIdx = Math.min(selectedIdx, Math.max(0, spans.length - 1));
  const selectedSpan = spans[safeIdx] ?? null;

  const hasTraceIds = conversation.messages.some(m => m.trace_id);
  const traceMessages = hasTraceIds ? conversation.messages.filter(m => m.trace_id === traceId) : conversation.messages;

  const totalTokens = spans.reduce((sum, sp) => sum + (spanTokens(sp) ?? 0), 0);
  const totalDurationSec =
    spans.length >= 2
      ? Math.max(
          0,
          (Math.max(...spans.map((s) => Date.parse(s.endTime || s.startTime))) -
            Math.min(...spans.map((s) => Date.parse(s.startTime)))) /
            1000
        )
      : spans[0]?.latency ?? null;

  return (
    <main className="trace-main">
      <header className="trace-header">
        <div>
          <Link href="/traces" className="trace-back">
            <ArrowLeft size={16} /> トレース一覧
          </Link>
          <div className="trace-title">
            <h1>Trace: {traceId}</h1>
            <span className="trace-done">
              <Check size={15} /> {obsSource}
            </span>
          </div>
          <p>
            モデル: {model} ・ 評価: {scoreSource}
            {sessionId ? (
              <>
                {" "}
                ・ セッション:{" "}
                <Link href={`/sessions/${encodeURIComponent(sessionId)}`}>{sessionId}</Link>
              </>
            ) : null}
          </p>
        </div>
        {sessionId && (
          <Link href={`/sessions/${encodeURIComponent(sessionId)}`} className="trace-demo">
            関連セッションを開く →
          </Link>
        )}
      </header>

      <div className="trace-grid">
        <div className="trace-left">
          <section className="trace-metrics" aria-label="トレースの主要指標">
            <article className="card trace-metric">
              <Clock3 size={21} />
              <div>
                <h2>合計実行時間</h2>
                <strong>{totalDurationSec !== null ? `${totalDurationSec.toFixed(2)} s` : "N/A"}</strong>
              </div>
            </article>
            <article className="card trace-metric">
              <Layers3 size={21} />
              <div>
                <h2>スパン数</h2>
                <strong>{spans.length}</strong>
              </div>
            </article>
            <article className="card trace-metric">
              <Database size={21} />
              <div>
                <h2>トークン数（合計）</h2>
                <strong>{totalTokens > 0 ? totalTokens.toLocaleString("ja-JP") : "N/A"}</strong>
              </div>
            </article>
            <article className="card trace-metric">
              <Coins size={21} />
              <div>
                <h2>計測コスト（小計）</h2>
                <strong>{formatUsd(totalCost)}</strong>
              </div>
            </article>
          </section>

          {/* 必須列順: スパン / 処理 → 開始時刻 → 所要時間 → トークン → コスト ($) → 状態 */}
          <section className="card trace-panel">
            <details>
            <summary style={{ cursor: "pointer", fontWeight: 600, marginBottom: 12 }}>スパン / 処理（{spans.length} 件）</summary>
            <div className="trace-controls">
              <label className="trace-search">
                <Search size={17} />
                <input
                  type="search"
                  aria-label="スパンを検索"
                  placeholder="スパン名・種類・モデル・IDで検索"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <label className="trace-filter">
                <input
                  type="checkbox"
                  checked={knownCostOnly}
                  onChange={(e) => setKnownCostOnly(e.target.checked)}
                />{" "}
                コスト計測済みのみ
              </label>
            </div>
            <p className="trace-help">行をクリックすると右ペインに詳細を表示します。時刻は JST。</p>
            <div className="table-wrap">
              <table className="trace-table">
                <thead>
                  <tr>
                    {["スパン / 処理", "開始時刻", "所要時間", "トークン", "コスト ($)", "状態"].map((label) => (
                      <th key={label} scope="col">{label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filtered.length === 0 ? (
                    <tr>
                      <td colSpan={6}>一致するスパンがありません。</td>
                    </tr>
                  ) : (
                    filtered.map((sp) => {
                      const idx = spans.findIndex((s) => s.id === sp.id);
                      const isSel = selectedSpan?.id === sp.id;
                      const tok = spanTokens(sp);
                      return (
                        <tr
                          key={sp.id}
                          className={isSel ? "trace-selected" : undefined}
                          style={{ cursor: "pointer" }}
                          onClick={() => setSelectedIdx(idx)}
                        >
                          <td>
                            <strong>{sp.name || sp.type || "span"}</strong>
                            <div style={{ fontSize: "0.78rem", color: "#5f7088" }}>
                              {sp.type || "SPAN"}
                              {sp.model ? ` · ${sp.model}` : ""}
                            </div>
                          </td>
                          <td>{formatJst(sp.startTime)}</td>
                          <td>{typeof sp.latency === "number" ? `${sp.latency.toFixed(2)} s` : "N/A"}</td>
                          <td>{tok !== null ? tok.toLocaleString("ja-JP") : "N/A"}</td>
                            <td>{formatUsd(observationCost(sp))}</td>
                          <td>
                            <span className="trace-done">{sp.level || "DEFAULT"}</span>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
            </details>
          </section>

          {/* 実際の会話ログ確認 */}
          <section className="card trace-panel" style={{ marginTop: "16px" }}>
            <details>
            <summary style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px", flexWrap: "wrap", gap: "8px", cursor: "pointer" }}>
              <h2 style={{ display: "inline-flex", alignItems: "center", gap: "6px", margin: 0 }}>
                <MessageCircle size={18} /> 実際の会話ログ
              </h2>
              <small style={{ color: "#5f7088" }}>ユーザー {traceMessages.filter(m => m.role === "user").length} · アシスタント {traceMessages.filter(m => m.role === "assistant").length}</small>
            </summary>
            <p className="trace-help">{hasTraceIds ? "このトレースに対応する会話を表示しています。" : "以前の会話はセッション全体を表示しています。"} 計測値を特定できない場合は N/A と表示します。</p>
            {traceMessages.length > 0 ? (
              <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "10px" }}>
                {traceMessages.map((m) => {
                  const isUser = m.role === "user";
                  const metrics = conversationMetrics(m, traceMessages, spans, traceId);
                  return (
                    <li
                      key={m.id}
                      style={{
                        padding: "10px 12px",
                        borderRadius: "10px",
                        background: isUser ? "#f0f6ff" : "#f8fafc",
                        border: "1px solid #e2eaf4",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem", color: "#4d6078", marginBottom: "4px" }}>
                        <strong style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                          {isUser ? <UserRound size={14} /> : <Bot size={14} />}
                          {isUser ? "ユーザー" : m.role === "assistant" ? "アシスタント" : m.role}
                        </strong>
                      </div>
                      <p style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: "0.92rem", lineHeight: 1.5 }}>{m.content}</p>
                      <p style={{ margin: "8px 0 0", fontSize: "0.8rem", color: "#5f7088" }}>生成トークン: {metrics?.tokens?.toLocaleString("ja-JP") ?? "N/A"} · コスト: {formatUsd(metrics?.cost)} · 所要時間: {metrics?.duration != null ? `${metrics.duration.toFixed(2)} s` : "N/A"}</p>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p style={{ margin: 0, fontSize: "0.88rem", color: "#5f7088" }}>
                このトレースに対応する会話ログが見つかりませんでした。
              </p>
            )}
            </details>
          </section>

          {/* インライン・アノテーション */}
          <section className="card trace-panel" style={{ marginTop: "16px" }} id="annotations">
            <h2 style={{ marginBottom: "10px" }}>アノテーション（このトレース）</h2>
            <InlineAnnotationBox
              targetType="trace"
              targetId={traceId}
              initialItems={annotations}
              title="このトレースにアノテーションを追加"
            />
          </section>
        </div>

        {/* 右カラム：選択スパン詳細＋記録済み評価 */}
        <div style={{ display: "grid", gap: "16px", alignContent: "start" }}>
          <section className="card trace-panel" aria-label="選択したスパン">
            <details>
            <summary style={{ cursor: "pointer", fontWeight: 600 }}>選択したスパンの詳細</summary>
            {selectedSpan ? (
              <>
                <div className="trace-detail-head">
                  <div>
                    <h2>{selectedSpan.name || selectedSpan.type || "span"}</h2>
                    <p>{selectedSpan.type || "SPAN"} · ID: {selectedSpan.id}</p>
                  </div>
                  <div className="trace-pager">
                    <button type="button" aria-label="前のスパン" disabled={safeIdx === 0} onClick={() => setSelectedIdx(safeIdx - 1)}>
                      <ChevronLeft size={16} />
                    </button>
                    <span>{safeIdx + 1} / {spans.length}</span>
                    <button type="button" aria-label="次のスパン" disabled={safeIdx >= spans.length - 1} onClick={() => setSelectedIdx(safeIdx + 1)}>
                      <ChevronRight size={16} />
                    </button>
                  </div>
                </div>
                <div className="trace-block">
                  <h3>基本情報</h3>
                  <dl>
                    <div><dt>開始時刻</dt><dd>{formatJstFull(selectedSpan.startTime)} JST</dd></div>
                    <div><dt>所要時間</dt><dd>{typeof selectedSpan.latency === "number" ? `${selectedSpan.latency.toFixed(3)} s` : "N/A"}</dd></div>
                    <div><dt>モデル</dt><dd>{selectedSpan.model || "N/A"}</dd></div>
                    <div><dt>トークン数</dt><dd>{spanTokens(selectedSpan)?.toLocaleString("ja-JP") ?? "N/A"}</dd></div>
                    <div><dt>計測コスト</dt><dd>{formatUsd(observationCost(selectedSpan))}</dd></div>
                    <div><dt>レベル / 状態</dt><dd>{selectedSpan.level || "DEFAULT"}</dd></div>
                    {selectedSpan.statusMessage && <div><dt>メッセージ</dt><dd>{selectedSpan.statusMessage}</dd></div>}
                  </dl>
                </div>
              </>
            ) : (
              <p>スパンデータがありません。</p>
            )}
            </details>
          </section>

          <section className="card trace-panel">
            <h2>記録済み評価（{scores.length} 件）</h2>
            {scores.length > 0 ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>指標</th><th>スコア</th><th>判定</th></tr>
                  </thead>
                  <tbody>
                    {scores.map((s) => (
                      <tr key={s.id}>
                        <td><code>{s.name}</code></td>
                        <td>{s.value.toFixed(2)}</td>
                        <td>{typeof s.metadata?.passed === "boolean" ? (s.metadata.passed ? "PASS" : "FAIL") : "N/A"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p style={{ fontSize: "0.86rem", color: "#5f7088" }}>記録済み評価はありません。</p>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}
