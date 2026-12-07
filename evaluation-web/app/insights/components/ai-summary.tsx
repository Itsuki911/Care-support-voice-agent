"use client";

import { RefreshCw } from "lucide-react";
import type { ReportResponse } from "../types";

export default function AiSummary({
  reportResponse,
  retrying,
  onRetryReport,
}: {
  reportResponse: ReportResponse | null;
  retrying: boolean;
  onRetryReport: () => void;
}) {
  const report = reportResponse?.report;
  const failed = reportResponse?.report_status === "failed";
  const running = reportResponse?.report_status === "running";

  return (
    <section className="card panel">
      <div className="panel-heading" style={{ marginBottom: 12 }}>
        <h2>AI Summary</h2>
        {reportResponse && (
          <button
            type="button"
            className="btn-secondary"
            disabled={retrying || running}
            onClick={onRetryReport}
          >
            <RefreshCw size={14} />
            {running || retrying ? "Generating…" : "Regenerate Report"}
          </button>
        )}
      </div>

      {failed && (
        <div className="banner warn">
          <div>
            <strong>Report generation failed</strong> (topics and charts remain available).
            {reportResponse?.error_message && <div>{reportResponse.error_message}</div>}
          </div>
        </div>
      )}

      {!report ? (
        <div className="empty-state">
          {running
            ? "Insights Agent is analyzing topics and current agent configuration…"
            : "No summary report generated yet."}
        </div>
      ) : (
        <div className="summary-block">
          <div className="meta-strip" style={{ marginTop: 0 }}>
            <span className="badge neutral">Model: {report.model}</span>
            <span className="badge neutral">Tool Calls: {report.tool_calls_used}</span>
            <span className="badge neutral">Iterations: {report.iterations_used}</span>
          </div>

          <div>
            <h3>Executive Summary</h3>
            <p>{report.summary.executive_summary}</p>
          </div>

          {report.summary.intent_trends.length > 0 && (
            <div>
              <h3>Intent Trends</h3>
              <ul>{report.summary.intent_trends.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.summary.sentiment_trends.length > 0 && (
            <div>
              <h3>Sentiment Trends</h3>
              <ul>{report.summary.sentiment_trends.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.summary.outcome_trends.length > 0 && (
            <div>
              <h3>Outcome Trends</h3>
              <ul>{report.summary.outcome_trends.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.summary.key_issues.length > 0 && (
            <div>
              <h3>Key Issues</h3>
              <ul>
                {report.summary.key_issues.map((issue, i) => (
                  <li key={i}>
                    <strong>{issue.label || issue.topic_id || "Issue"}</strong>
                    {issue.count != null ? ` (${issue.count})` : ""}: {issue.note || ""}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {report.summary.limitations.length > 0 && (
            <div>
              <h3>Limitations</h3>
              <ul>{report.summary.limitations.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.config_drift_note && (
            <div className="banner info" style={{ marginBottom: 0 }}>
              {report.config_drift_note}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
