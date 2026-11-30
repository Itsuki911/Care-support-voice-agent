"use client";

import { useState } from "react";
import type { RecommendationItem } from "../types";

const CATEGORIES = [
  { id: "all", label: "すべて" },
  { id: "system_prompt", label: "System Prompt" },
  { id: "new_tool", label: "New Tool" },
  { id: "harness", label: "Agent Harness" },
] as const;

const PRIORITY_BADGE: Record<RecommendationItem["priority"], string> = {
  high: "err",
  medium: "warn",
  low: "neutral",
};

export default function Recommendations({
  items,
  onSelectTrace,
}: {
  items: RecommendationItem[];
  onSelectTrace: (traceId: string) => void;
}) {
  const [category, setCategory] = useState<(typeof CATEGORIES)[number]["id"]>("all");
  const filtered = category === "all" ? items : items.filter((item) => item.category === category);

  return (
    <section className="card panel">
      <div className="viz-header">
        <h2>改善提案（Recommendations）</h2>
        <div className="tabs" role="group" aria-label="改善案カテゴリ">
          {CATEGORIES.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-pressed={category === c.id}
              onClick={() => setCategory(c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state">
          該当カテゴリの改善提案はありません（根拠が十分な場合のみ提案を生成します）。
        </div>
      ) : (
        <div className="rec-list">
          {filtered.map((rec, idx) => (
            <article key={`${rec.category}-${idx}`} className="rec-card">
              <div className="rec-head">
                <strong>{rec.title}</strong>
                <div className="rec-meta">
                  <span className="badge neutral">{rec.category}</span>
                  <span className={`badge ${PRIORITY_BADGE[rec.priority]}`}>優先度: {rec.priority}</span>
                  <span className="badge neutral">信頼度: {rec.confidence}</span>
                  <span className={`badge ${rec.evidence_verified ? "ok" : "warn"}`}>
                    {rec.evidence_verified ? "根拠ID照合済" : "根拠要確認"}
                  </span>
                </div>
              </div>

              <dl className="rec-dl">
                <div>
                  <dt>現行挙動</dt>
                  <dd>{rec.current_behavior}</dd>
                </div>
                <div>
                  <dt>提案する変更（手動レビュー後に適用）</dt>
                  <dd>{rec.proposed_change}</dd>
                </div>
                <div>
                  <dt>根拠・影響件数</dt>
                  <dd>
                    {rec.reason}（影響Trace数: <strong>{rec.affected_trace_count}件</strong>）
                  </dd>
                </div>
                <div>
                  <dt>期待効果（仮説） / 検証方法</dt>
                  <dd>
                    {rec.expected_effect} / 検証: {rec.validation_method}
                  </dd>
                </div>
              </dl>

              {(rec.evidence_topic_ids.length > 0 || rec.evidence_trace_ids.length > 0) && (
                <div className="meta-strip" style={{ marginTop: 2 }}>
                  {rec.evidence_topic_ids.map((tid) => (
                    <span key={tid} className="badge neutral">Topic: {tid}</span>
                  ))}
                  {rec.evidence_trace_ids.map((trId) => (
                    <button
                      key={trId}
                      type="button"
                      className="btn-secondary"
                      style={{ padding: "2px 8px", fontSize: 11 }}
                      onClick={() => onSelectTrace(trId)}
                    >
                      Trace: {trId}
                    </button>
                  ))}
                </div>
              )}

              {rec.verification_notes.length > 0 && (
                <div style={{ fontSize: 12, color: "#92400e", background: "#fffbeb", padding: "6px 8px", borderRadius: 6 }}>
                  {rec.verification_notes.join(" / ")}
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
