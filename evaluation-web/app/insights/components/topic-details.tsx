"use client";

import Link from "next/link";
import type { FacetResult, PaginatedTopicTraces, TopicItem, TraceDetail } from "../types";

export default function TopicDetails({
  facetResult,
  selectedTopicId,
  onSelectTopic,
  tracesPage,
  loadingTraces,
  onChangePage,
  selectedTrace,
  onSelectTrace,
  onCloseTrace,
}: {
  facetResult: FacetResult | null;
  selectedTopicId: string | null;
  onSelectTopic: (topicId: string | null) => void;
  tracesPage: PaginatedTopicTraces | null;
  loadingTraces: boolean;
  onChangePage: (page: number) => void;
  selectedTrace: TraceDetail | null;
  onSelectTrace: (traceId: string) => void;
  onCloseTrace: () => void;
}) {
  if (!facetResult) {
    return (
      <section className="card panel">
        <h2>Topic Details &amp; Traces</h2>
        <div className="empty-state">Select a run to view topics and representative traces.</div>
      </section>
    );
  }

  const selectedTopic: TopicItem | undefined = facetResult.topics.find((t) => t.topic_id === selectedTopicId);
  const totalPages = tracesPage ? Math.max(1, Math.ceil(tracesPage.total / tracesPage.limit)) : 1;

  return (
    <section className="card panel">
      <div className="panel-heading" style={{ marginBottom: 10 }}>
        <h2>Topic Details &amp; Traces</h2>
        {selectedTopicId && (
          <button type="button" className="btn-secondary" onClick={() => onSelectTopic(null)}>
            Clear Selection
          </button>
        )}
      </div>

      {facetResult.topics.length === 0 ? (
        <div className="empty-state">{facetResult.scope_note || "No topics available."}</div>
      ) : (
        <ul className="topic-list" aria-label="Topics">
          {facetResult.topics.map((topic) => (
            <li key={topic.topic_id}>
              <button
                type="button"
                className={`topic-row ${selectedTopicId === topic.topic_id ? "selected" : ""}`}
                onClick={() => onSelectTopic(topic.topic_id)}
              >
                <div>
                  <strong>{topic.label}</strong>
                  {topic.description && (
                    <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                      {topic.description}
                    </div>
                  )}
                </div>
                <span className="badge neutral">
                  {topic.trace_count} ({(topic.ratio * 100).toFixed(1)}%)
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {selectedTopic && (
        <div style={{ marginTop: 14 }}>
          <h3 style={{ fontSize: 14, margin: "0 0 6px" }}>
            Related Traces: {selectedTopic.label}
          </h3>
          {loadingTraces ? (
            <p className="detail">Loading related traces…</p>
          ) : tracesPage && tracesPage.items.length > 0 ? (
            <>
              <div className="trace-list">
                {tracesPage.items.map((item) => (
                  <div key={`${item.trace_id}-${item.facet}`} className="trace-card">
                    <div className="trace-card-head">
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ padding: "3px 8px", fontSize: 12 }}
                        onClick={() => onSelectTrace(item.trace_id)}
                      >
                        {item.trace_id}
                      </button>
                      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                        {item.pii_redacted && <span className="badge ok">PII Redacted</span>}
                        <Link href={`/traces/${encodeURIComponent(item.trace_id)}`} style={{ fontSize: 12 }}>
                          View Spans →
                        </Link>
                      </div>
                    </div>
                    <div>{item.summary_anonymized || "(No summary)"}</div>
                  </div>
                ))}
              </div>
              <div className="pager">
                <span>
                  Showing {(tracesPage.page - 1) * tracesPage.limit + 1}–
                  {Math.min(tracesPage.page * tracesPage.limit, tracesPage.total)} of {tracesPage.total}
                </span>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={tracesPage.page <= 1}
                    onClick={() => onChangePage(tracesPage.page - 1)}
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={tracesPage.page >= totalPages}
                    onClick={() => onChangePage(tracesPage.page + 1)}
                  >
                    Next
                  </button>
                </div>
              </div>
            </>
          ) : (
            <p className="detail">No traces found for this topic.</p>
          )}
        </div>
      )}

      {selectedTrace && (
        <div className="trace-detail-drawer" role="region" aria-label="Read-only Trace Details">
          <div className="panel-heading" style={{ marginBottom: 8 }}>
            <strong>Read-only Trace Details (Redacted): {selectedTrace.trace_id}</strong>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <Link href={`/traces/${encodeURIComponent(selectedTrace.trace_id)}`}>
                Open Spans →
              </Link>
              <button type="button" className="btn-secondary" style={{ padding: "3px 8px", fontSize: 12 }} onClick={onCloseTrace}>
                Close
              </button>
            </div>
          </div>
          <div style={{ display: "grid", gap: 6 }}>
            {selectedTrace.facets.map((f) => (
              <div key={f.facet} style={{ background: "var(--surface)", padding: 8, border: "1px solid var(--border)" }}>
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  <strong>{f.facet.toUpperCase()}</strong> · {f.topic_label || "Unassigned"} ({f.status})
                </div>
                <div style={{ marginTop: 3 }}>{f.summary_anonymized || "(No summary)"}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
