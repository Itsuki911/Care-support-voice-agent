"use client";

import { useState } from "react";
import type { RecommendationItem } from "../types";

const CATEGORIES = [
  { id: "all", label: "All" },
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
        <h2>Recommendations</h2>
        <div className="tabs" role="group" aria-label="Recommendation categories">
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
          No recommendations for this category.
        </div>
      ) : (
        <div className="rec-list">
          {filtered.map((rec, idx) => (
            <article key={`${rec.category}-${idx}`} className="rec-card">
              <div className="rec-head">
                <strong>{rec.title}</strong>
                <div className="rec-meta">
                  <span className="badge neutral">{rec.category}</span>
                  <span className={`badge ${PRIORITY_BADGE[rec.priority]}`}>Priority: {rec.priority}</span>
                  <span className="badge neutral">Confidence: {rec.confidence}</span>
                  <span className={`badge ${rec.evidence_verified ? "ok" : "warn"}`}>
                    {rec.evidence_verified ? "Evidence Verified" : "Needs Review"}
                  </span>
                </div>
              </div>

              <dl className="rec-dl">
                <div>
                  <dt>Current Behavior</dt>
                  <dd>{rec.current_behavior}</dd>
                </div>
                <div>
                  <dt>Proposed Change (Manual Review Required)</dt>
                  <dd>{rec.proposed_change}</dd>
                </div>
                <div>
                  <dt>Evidence &amp; Impact</dt>
                  <dd>
                    {rec.reason} (Affected traces: <strong>{rec.affected_trace_count}</strong>)
                  </dd>
                </div>
                <div>
                  <dt>Expected Effect (Hypothesis) / Validation</dt>
                  <dd>
                    {rec.expected_effect} / Validation: {rec.validation_method}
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
                <div style={{ fontSize: 12, color: "#92400e", background: "#fffbeb", padding: "6px 8px" }}>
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
