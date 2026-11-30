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
        <h2>トピック詳細・関連Trace</h2>
        <div className="empty-state">Runを選択するとトピック一覧と代表Traceを表示します。</div>
      </section>
    );
  }

  const selectedTopic: TopicItem | undefined = facetResult.topics.find((t) => t.topic_id === selectedTopicId);
  const totalPages = tracesPage ? Math.max(1, Math.ceil(tracesPage.total / tracesPage.limit)) : 1;

  return (
    <section className="card panel">
      <div className="panel-heading" style={{ marginBottom: 10 }}>
        <h2>トピック詳細・関連Trace</h2>
        {selectedTopicId && (
          <button type="button" className="btn-secondary" onClick={() => onSelectTopic(null)}>
            選択解除
          </button>
        )}
      </div>

      {facetResult.topics.length === 0 ? (
        <div className="empty-state">{facetResult.scope_note || "トピックがありません。"}</div>
      ) : (
        <ul className="topic-list" aria-label="トピック一覧">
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
                    <div style={{ fontSize: 12, color: "#465670", marginTop: 2 }}>
                      {topic.description}
                    </div>
                  )}
                </div>
                <span className="badge neutral">
                  {topic.trace_count}件 ({(topic.ratio * 100).toFixed(1)}%)
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {selectedTopic && (
        <div style={{ marginTop: 14 }}>
          <h3 style={{ fontSize: 14, margin: "0 0 6px" }}>
            関連Trace一覧: {selectedTopic.label}
          </h3>
          {loadingTraces ? (
            <p className="detail">関連Traceを読み込み中...</p>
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
                        {item.pii_redacted && <span className="badge ok">PII匿名化済</span>}
                        <Link href={`/traces/${encodeURIComponent(item.trace_id)}`} style={{ fontSize: 12, color: "#075ac9" }}>
                          観測スパン →
                        </Link>
                      </div>
                    </div>
                    <div>{item.summary_anonymized || "（要約なし）"}</div>
                  </div>
                ))}
              </div>
              <div className="pager">
                <span>
                  全 {tracesPage.total} 件中 {(tracesPage.page - 1) * tracesPage.limit + 1}–
                  {Math.min(tracesPage.page * tracesPage.limit, tracesPage.total)} 件
                </span>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={tracesPage.page <= 1}
                    onClick={() => onChangePage(tracesPage.page - 1)}
                  >
                    前へ
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={tracesPage.page >= totalPages}
                    onClick={() => onChangePage(tracesPage.page + 1)}
                  >
                    次へ
                  </button>
                </div>
              </div>
            </>
          ) : (
            <p className="detail">該当トピックのTraceがありません。</p>
          )}
        </div>
      )}

      {selectedTrace && (
        <div className="trace-detail-drawer" role="region" aria-label="読み取り専用Trace詳細">
          <div className="panel-heading" style={{ marginBottom: 8 }}>
            <strong>読み取り専用 Trace 詳細（匿名化済）: {selectedTrace.trace_id}</strong>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <Link href={`/traces/${encodeURIComponent(selectedTrace.trace_id)}`}>
                実スパン画面へ →
              </Link>
              <button type="button" className="btn-secondary" style={{ padding: "3px 8px", fontSize: 12 }} onClick={onCloseTrace}>
                閉じる
              </button>
            </div>
          </div>
          <div style={{ display: "grid", gap: 6 }}>
            {selectedTrace.facets.map((f) => (
              <div key={f.facet} style={{ background: "#fff", padding: 8, borderRadius: 6, border: "1px solid #e2e8f0" }}>
                <div style={{ fontSize: 12, color: "#465670" }}>
                  <strong>{f.facet.toUpperCase()}</strong> · {f.topic_label || "未割当"} ({f.status})
                </div>
                <div style={{ marginTop: 3 }}>{f.summary_anonymized || "（要約なし）"}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
