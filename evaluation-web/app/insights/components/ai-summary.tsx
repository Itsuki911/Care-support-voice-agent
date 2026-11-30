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
        <h2>AI 要約（Insights Agent）</h2>
        {reportResponse && (
          <button
            type="button"
            className="btn-secondary"
            disabled={retrying || running}
            onClick={onRetryReport}
          >
            <RefreshCw size={14} />
            {running || retrying ? "レポート生成中..." : "レポート再生成"}
          </button>
        )}
      </div>

      {failed && (
        <div className="banner warn">
          <div>
            <strong>レポート生成に失敗しました</strong>（Topicsとグラフは引き続き閲覧可能です）。
            {reportResponse?.error_message && <div>{reportResponse.error_message}</div>}
          </div>
        </div>
      )}

      {!report ? (
        <div className="empty-state">
          {running
            ? "Insights Agent が4観点の結果と現行Agent設定を分析しています..."
            : "要約レポートはまだ生成されていません。"}
        </div>
      ) : (
        <div className="summary-block">
          <div className="meta-strip" style={{ marginTop: 0 }}>
            <span className="badge neutral">Model: {report.model}</span>
            <span className="badge neutral">Tool Call: {report.tool_calls_used}回</span>
            <span className="badge neutral">反復: {report.iterations_used}回</span>
          </div>

          <div>
            <h3>全体サマリー</h3>
            <p>{report.summary.executive_summary}</p>
          </div>

          {report.summary.intent_trends.length > 0 && (
            <div>
              <h3>主要な質問意図・利用傾向（Intent）</h3>
              <ul>{report.summary.intent_trends.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.summary.sentiment_trends.length > 0 && (
            <div>
              <h3>観測された感情傾向（Sentiment）</h3>
              <ul>{report.summary.sentiment_trends.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.summary.outcome_trends.length > 0 && (
            <div>
              <h3>会話結果の傾向（Outcome）</h3>
              <ul>{report.summary.outcome_trends.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}

          {report.summary.key_issues.length > 0 && (
            <div>
              <h3>主要な問題（Issues）</h3>
              <ul>
                {report.summary.key_issues.map((issue, i) => (
                  <li key={i}>
                    <strong>{issue.label || issue.topic_id || "課題"}</strong>
                    {issue.count != null ? `（${issue.count}件）` : ""}: {issue.note || ""}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {report.summary.limitations.length > 0 && (
            <div>
              <h3>分析の限界・留意点</h3>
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
