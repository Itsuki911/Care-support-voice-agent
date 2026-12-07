"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, Play, RefreshCw, Sparkles } from "lucide-react";
import Sidebar from "../sidebar";
import AiSummary from "./components/ai-summary";
import FacetTabs from "./components/facet-tabs";
import Recommendations from "./components/recommendations";
import TopicDetails from "./components/topic-details";
import TopicScatter from "./components/topic-scatter";
import TopicTreemap from "./components/topic-treemap";
import type {
  CanonicalFacet,
  InsightsConfigResponse,
  PaginatedTopicTraces,
  ReportResponse,
  RunRecord,
  RunStatus,
  TopicsResponse,
  TraceDetail,
} from "./types";

const ACTIVE_STATUSES: Set<RunStatus> = new Set([
  "queued",
  "syncing",
  "normalizing",
  "projecting_if_needed",
  "topics_ready",
  "generating_report",
]);

const STATUS_LABELS: Record<RunStatus, { text: string; tone: string }> = {
  queued: { text: "Queued", tone: "running" },
  syncing: { text: "Syncing Topics", tone: "running" },
  awaiting_cloud_topics: { text: "Awaiting Cloud Topics", tone: "warn" },
  normalizing: { text: "Normalizing", tone: "running" },
  projecting_if_needed: { text: "Projecting & Aggregating", tone: "running" },
  topics_ready: { text: "Topics Ready", tone: "ok" },
  generating_report: { text: "Generating Report", tone: "running" },
  completed: { text: "Completed", tone: "ok" },
  partial_failed: { text: "Partial (Topics Available)", tone: "warn" },
  failed: { text: "Failed", tone: "err" },
};

function defaultDateRange() {
  const today = new Date();
  const from = new Date(today.getTime() - 7 * 86400000);
  const fmt = (d: Date) =>
    new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(d);
  return { from: fmt(from), to: fmt(today) };
}

function formatJst(iso?: string | null): string {
  if (!iso) return "N/A";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "N/A";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Tokyo",
    dateStyle: "short",
    timeStyle: "medium",
  }).format(new Date(ms));
}

export default function InsightsView() {
  const initialRange = useMemo(() => defaultDateRange(), []);
  const [viewMode, setViewMode] = useState<"run" | "review">("run");

  const [fromDate, setFromDate] = useState(initialRange.from);
  const [toDate, setToDate] = useState(initialRange.to);
  const [environment, setEnvironment] = useState("");
  const [generateReport, setGenerateReport] = useState(true);

  const [config, setConfig] = useState<InsightsConfigResponse | null>(null);
  const [engineError, setEngineError] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [creatingRun, setCreatingRun] = useState(false);

  const [topicsData, setTopicsData] = useState<TopicsResponse | null>(null);
  const [reportData, setReportData] = useState<ReportResponse | null>(null);
  const [activeFacet, setActiveFacet] = useState<CanonicalFacet>("issues");
  const [chartMode, setChartMode] = useState<"treemap" | "scatter">("treemap");
  const [selectedTopicId, setSelectedTopicId] = useState<string | null>(null);
  const [showRecommendations, setShowRecommendations] = useState(false);

  const [tracesPage, setTracesPage] = useState<PaginatedTopicTraces | null>(null);
  const [loadingTraces, setLoadingTraces] = useState(false);
  const [selectedTrace, setSelectedTrace] = useState<TraceDetail | null>(null);
  const [retryingReport, setRetryingReport] = useState(false);

  const selectedRun = useMemo(
    () => runs.find((r) => r.run_id === selectedRunId) || null,
    [runs, selectedRunId]
  );

  const fetchInitial = useCallback(async () => {
    try {
      const [cfgRes, runsRes] = await Promise.all([
        fetch("/api/insights/config", { cache: "no-store" }),
        fetch("/api/insights/runs?limit=30", { cache: "no-store" }),
      ]);
      if (!cfgRes.ok) {
        const body = await cfgRes.json().catch(() => ({}));
        setEngineError(body.detail || "Insights Engine に接続できません。");
        return;
      }
      setEngineError(null);
      const cfgJson = (await cfgRes.json()) as InsightsConfigResponse;
      setConfig(cfgJson);
      if (runsRes.ok) {
        const runsJson = (await runsRes.json()) as RunRecord[];
        setRuns(runsJson);
        setSelectedRunId((prev) => prev || runsJson[0]?.run_id || "");
      }
    } catch {
      setEngineError("Insights Engine との通信に失敗しました。");
    }
  }, []);

  useEffect(() => {
    fetchInitial();
  }, [fetchInitial]);

  const fetchRunDetails = useCallback(async (runId: string) => {
    if (!runId) return;
    try {
      const [runRes, topicsRes, reportRes] = await Promise.all([
        fetch(`/api/insights/runs/${encodeURIComponent(runId)}`, { cache: "no-store" }),
        fetch(`/api/insights/runs/${encodeURIComponent(runId)}/topics`, { cache: "no-store" }),
        fetch(`/api/insights/runs/${encodeURIComponent(runId)}/report`, { cache: "no-store" }),
      ]);
      if (runRes.ok) {
        const latest = (await runRes.json()) as RunRecord;
        setRuns((prev) => {
          const exists = prev.some((r) => r.run_id === latest.run_id);
          return exists
            ? prev.map((r) => (r.run_id === latest.run_id ? latest : r))
            : [latest, ...prev];
        });
      }
      if (topicsRes.ok) {
        setTopicsData((await topicsRes.json()) as TopicsResponse);
      }
      if (reportRes.ok) {
        setReportData((await reportRes.json()) as ReportResponse);
      }
    } catch {
      // keep existing state on transient poll error
    }
  }, []);

  useEffect(() => {
    if (!selectedRunId) return;
    setSelectedTopicId(null);
    setTracesPage(null);
    setSelectedTrace(null);
    fetchRunDetails(selectedRunId);
  }, [selectedRunId, fetchRunDetails]);

  useEffect(() => {
    if (!selectedRunId || !selectedRun || !ACTIVE_STATUSES.has(selectedRun.status)) {
      return;
    }
    const timer = setInterval(() => {
      fetchRunDetails(selectedRunId);
    }, 2500);
    return () => clearInterval(timer);
  }, [selectedRunId, selectedRun, fetchRunDetails]);

  const loadTopicTraces = useCallback(
    async (topicId: string, page = 1) => {
      if (!selectedRunId) return;
      setLoadingTraces(true);
      try {
        const res = await fetch(
          `/api/insights/runs/${encodeURIComponent(selectedRunId)}/topics/${encodeURIComponent(
            topicId
          )}/traces?facet=${encodeURIComponent(activeFacet)}&page=${page}&limit=10`,
          { cache: "no-store" }
        );
        if (res.ok) {
          setTracesPage((await res.json()) as PaginatedTopicTraces);
        }
      } finally {
        setLoadingTraces(false);
      }
    },
    [selectedRunId, activeFacet]
  );

  useEffect(() => {
    if (selectedTopicId) {
      loadTopicTraces(selectedTopicId, 1);
    } else {
      setTracesPage(null);
    }
  }, [selectedTopicId, loadTopicTraces]);

  const handleSelectTrace = useCallback(
    async (traceId: string) => {
      if (!selectedRunId) return;
      const res = await fetch(
        `/api/insights/runs/${encodeURIComponent(selectedRunId)}/traces/${encodeURIComponent(traceId)}`,
        { cache: "no-store" }
      );
      if (res.ok) {
        setSelectedTrace((await res.json()) as TraceDetail);
      }
    },
    [selectedRunId]
  );

  const handleCreateRun = async () => {
    setCreatingRun(true);
    setEngineError(null);
    try {
      const fromIso = new Date(`${fromDate}T00:00:00+09:00`).toISOString();
      const toIso = new Date(`${toDate}T23:59:59+09:00`).toISOString();
      const res = await fetch("/api/insights/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          from_timestamp: fromIso,
          to_timestamp: toIso,
          environment: environment.trim() || null,
          generate_report: generateReport,
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        setEngineError(body.detail || "Failed to start Insights sync run.");
        return;
      }
      const created = body as RunRecord;
      setRuns((prev) => [created, ...prev.filter((r) => r.run_id !== created.run_id)]);
      setSelectedRunId(created.run_id);
      setViewMode("review");
      await fetchRunDetails(created.run_id);
    } finally {
      setCreatingRun(false);
    }
  };

  const handleRetryReport = async () => {
    if (!selectedRunId) return;
    setRetryingReport(true);
    try {
      const res = await fetch(
        `/api/insights/runs/${encodeURIComponent(selectedRunId)}/report/retry`,
        { method: "POST" }
      );
      if (res.ok) {
        await fetchRunDetails(selectedRunId);
      }
    } finally {
      setRetryingReport(false);
    }
  };

  const activeFacetResult = topicsData?.facets?.[activeFacet] || null;
  const statusInfo = selectedRun ? STATUS_LABELS[selectedRun.status] : null;
  const recommendations = reportData?.report?.recommendations || [];

  return (
    <div className="shell insights-page">
      <Sidebar section="insights" />
      <main>
        <header>
          <div className="heading">
            <div className="home">
              <Sparkles size={24} />
            </div>
            <div>
              <h1>Conversation Insights</h1>
              <p>Topic clustering, visualization, and AI recommendations via Langfuse Topics</p>
            </div>
          </div>
          <div className="environment">
            <div className="mode-switch" role="group" aria-label="Insights view mode">
              <button
                type="button"
                aria-pressed={viewMode === "run"}
                onClick={() => setViewMode("run")}
              >
                Run
              </button>
              <button
                type="button"
                aria-pressed={viewMode === "review"}
                onClick={() => setViewMode("review")}
              >
                Review
              </button>
            </div>
            <strong>Langfuse Cloud</strong>
            <span>
              {config?.langfuse.connected
                ? `Connected (${config.langfuse.project_name || config.langfuse.project_id || "Project"})`
                : engineError
                ? "Engine Offline"
                : "Disconnected"}
            </span>
          </div>
        </header>

        <div className="content">
          {viewMode === "run" ? (
            <section className="run-screen" aria-label="Insights run configuration">
              <div className="run-screen-head">
                <h2>Run Analysis</h2>
                <p>Select a date range and options to sync Langfuse Topics and generate insights.</p>
              </div>

              <div className="run-form">
                <label className="field">
                  <span>Start Date (JST)</span>
                  <input type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
                </label>

                <label className="field">
                  <span>End Date (JST)</span>
                  <input type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} />
                </label>

                <label className="field">
                  <span>Environment (Optional)</span>
                  <input
                    type="text"
                    placeholder="e.g. production"
                    value={environment}
                    onChange={(e) => setEnvironment(e.target.value)}
                  />
                </label>

                <label className="field">
                  <span>Run History</span>
                  <select
                    value={selectedRunId}
                    onChange={(e) => setSelectedRunId(e.target.value)}
                    disabled={!runs.length}
                  >
                    {runs.length === 0 && <option value="">No runs yet</option>}
                    {runs.map((r) => (
                      <option key={r.run_id} value={r.run_id}>
                        {r.run_id} ({STATUS_LABELS[r.status]?.text || r.status})
                      </option>
                    ))}
                  </select>
                </label>

                <label className="field-check">
                  <input
                    type="checkbox"
                    checked={generateReport}
                    onChange={(e) => setGenerateReport(e.target.checked)}
                  />
                  <span>Generate AI Summary &amp; Recommendations</span>
                </label>

                <div className="run-actions">
                  <button type="button" className="btn-secondary" onClick={fetchInitial}>
                    <RefreshCw size={14} /> Refresh
                  </button>
                  {selectedRunId && (
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() => setViewMode("review")}
                    >
                      View Selected Run
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={creatingRun || !!engineError}
                    onClick={handleCreateRun}
                  >
                    <Play size={15} />
                    {creatingRun ? "Starting…" : "Run"}
                  </button>
                </div>
              </div>

              {(engineError || (config && config.langfuse.connected && !config.langfuse.topics_configured)) && (
                <div className="run-errors">
                  {engineError && (
                    <div className="banner error" role="alert">
                      <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                      <div>
                        <strong>Insights Engine Unavailable:</strong> {engineError}
                      </div>
                    </div>
                  )}

                  {config && config.langfuse.connected && !config.langfuse.topics_configured && (
                    <div className="banner warn">
                      <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                      <div>
                        <strong>Langfuse Cloud Topics is not configured yet.</strong>
                        <div>
                          Enable the four facets (Intent, Sentiment, Outcome, Issues) and a Topic Rule in Langfuse Cloud UI, then run a sync.
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </section>
          ) : (
            <>
              <div className="review-topbar">
                <div className="review-run-picker">
                  <select
                    aria-label="Select run"
                    value={selectedRunId}
                    onChange={(e) => setSelectedRunId(e.target.value)}
                    disabled={!runs.length}
                  >
                    {runs.length === 0 && <option value="">No runs yet</option>}
                    {runs.map((r) => (
                      <option key={r.run_id} value={r.run_id}>
                        {r.run_id} ({STATUS_LABELS[r.status]?.text || r.status})
                      </option>
                    ))}
                  </select>
                  <button type="button" className="btn-secondary" onClick={fetchInitial}>
                    <RefreshCw size={14} /> Refresh
                  </button>
                  {selectedRun && (
                    <span className={`badge ${statusInfo?.tone || "neutral"}`}>
                      {statusInfo?.text || selectedRun.status}
                    </span>
                  )}
                  {selectedRun?.progress_message && (
                    <span style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                      {selectedRun.progress_message}
                    </span>
                  )}
                </div>
              </div>

              {engineError && (
                <div className="banner error" role="alert" style={{ marginBottom: 16 }}>
                  <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                  <div>
                    <strong>Insights Engine Error:</strong> {engineError}
                  </div>
                </div>
              )}

              <div className="review-layout">
                <div className="review-center">
                  <section className="card panel">
                    <FacetTabs
                      activeFacet={activeFacet}
                      onSelectFacet={(f) => {
                        setActiveFacet(f);
                        setSelectedTopicId(null);
                      }}
                      chartMode={chartMode}
                      onSelectChartMode={setChartMode}
                      facets={topicsData?.facets || {}}
                      showRecommendations={showRecommendations}
                      recommendationCount={recommendations.length}
                      onToggleRecommendations={() => setShowRecommendations((prev) => !prev)}
                    />

                    {!activeFacetResult ? (
                      <div className="empty-state">
                        {selectedRun
                          ? "Syncing and aggregating topic data…"
                          : "Run an analysis from the Run tab to view results here."}
                      </div>
                    ) : (
                      <>
                        {chartMode === "treemap" ? (
                          <TopicTreemap
                            topics={activeFacetResult.topics}
                            selectedTopicId={selectedTopicId}
                            onSelectTopic={(tid) =>
                              setSelectedTopicId((prev) => (prev === tid ? null : tid))
                            }
                          />
                        ) : (
                          <TopicScatter
                            points={activeFacetResult.points}
                            projection={activeFacetResult.projection}
                            selectedTopicId={selectedTopicId}
                            onSelectTrace={handleSelectTrace}
                          />
                        )}
                        <div className="meta-strip">
                          <span>{activeFacetResult.denominator_note}</span>
                          <span>· {activeFacetResult.scope_note}</span>
                        </div>
                      </>
                    )}
                  </section>

                  {showRecommendations && (
                    <Recommendations
                      items={recommendations}
                      onSelectTrace={handleSelectTrace}
                    />
                  )}

                  <TopicDetails
                    facetResult={activeFacetResult}
                    selectedTopicId={selectedTopicId}
                    onSelectTopic={setSelectedTopicId}
                    tracesPage={tracesPage}
                    loadingTraces={loadingTraces}
                    onChangePage={(page) => selectedTopicId && loadTopicTraces(selectedTopicId, page)}
                    selectedTrace={selectedTrace}
                    onSelectTrace={handleSelectTrace}
                    onCloseTrace={() => setSelectedTrace(null)}
                  />
                </div>

                <section className="overview-aside" aria-label="Insights Overview">
                  <div className="overview-heading">Insights Overview</div>

                  <div className="overview-stats">
                    <div className="overview-stat-row">
                      <span className="overview-stat-label">Total Traces</span>
                      <span className="overview-stat-value">
                        {selectedRun ? selectedRun.total_traces : "—"}
                      </span>
                      <span className="overview-stat-detail">Unique traces in run</span>
                    </div>

                    <div className="overview-stat-row">
                      <span className="overview-stat-label">Assigned</span>
                      <span className="overview-stat-value">
                        {selectedRun ? selectedRun.analyzed_traces : "—"}
                      </span>
                      <span className="overview-stat-detail">Matched to ≥ 1 topic</span>
                    </div>

                    <div className="overview-stat-row">
                      <span className="overview-stat-label">Unassigned / Missing</span>
                      <span className="overview-stat-value">
                        {selectedRun ? selectedRun.unassigned_traces + selectedRun.failed_traces : "—"}
                      </span>
                      <span className="overview-stat-detail">
                        Unassigned {selectedRun?.unassigned_traces ?? 0} · Missing {selectedRun?.failed_traces ?? 0}
                      </span>
                    </div>

                    <div className="overview-stat-row">
                      <span className="overview-stat-label">Last Updated</span>
                      <span className="overview-stat-value compact">
                        {selectedRun ? formatJst(selectedRun.updated_at) : "Never"}
                      </span>
                      <span className="overview-stat-detail">JST</span>
                    </div>
                  </div>

                  <AiSummary
                    reportResponse={reportData}
                    retrying={retryingReport}
                    onRetryReport={handleRetryReport}
                  />
                </section>
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
