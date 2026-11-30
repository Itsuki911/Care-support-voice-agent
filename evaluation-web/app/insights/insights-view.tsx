"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  Database,
  Play,
  RefreshCw,
  Sparkles,
} from "lucide-react";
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
  queued: { text: "待機中", tone: "running" },
  syncing: { text: "Topics同期中", tone: "running" },
  awaiting_cloud_topics: { text: "Cloud Topics未設定/待機", tone: "warn" },
  normalizing: { text: "正規化・匿名化中", tone: "running" },
  projecting_if_needed: { text: "座標投影・集計中", tone: "running" },
  topics_ready: { text: "Topics準備完了", tone: "ok" },
  generating_report: { text: "レポート生成中", tone: "running" },
  completed: { text: "完了", tone: "ok" },
  partial_failed: { text: "部分成功（Topics利用可）", tone: "warn" },
  failed: { text: "失敗", tone: "err" },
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
  return new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    dateStyle: "short",
    timeStyle: "medium",
  }).format(new Date(ms));
}

export default function InsightsView() {
  const initialRange = useMemo(() => defaultDateRange(), []);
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

  // Poll while the selected run is still in progress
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
        setEngineError(body.detail || "分析Runの作成に失敗しました。");
        return;
      }
      const created = body as RunRecord;
      setRuns((prev) => [created, ...prev.filter((r) => r.run_id !== created.run_id)]);
      setSelectedRunId(created.run_id);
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

  return (
    <div className="shell insights-page">
      <Sidebar section="insights" />
      <main>
        <header>
          <div className="heading">
            <div className="home">
              <Sparkles size={28} color="#2463eb" />
            </div>
            <div>
              <h1>Conversation Insights</h1>
              <p>Langfuse Topics 4観点分類・可視化・Insights Agentによる要約と改善提案</p>
            </div>
          </div>
          <div className="environment">
            <strong>Langfuse Cloud</strong>
            <span>
              {config?.langfuse.connected
                ? `接続済み (${config.langfuse.project_name || config.langfuse.project_id || "Project"})`
                : engineError
                ? "Engine未接続"
                : "未接続"}
            </span>
          </div>
        </header>

        <div className="content">
          {engineError && (
            <div className="banner error" role="alert">
              <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>Insights Engine 未接続:</strong> {engineError}
              </div>
            </div>
          )}

          {config && config.langfuse.connected && !config.langfuse.topics_configured && (
            <div className="banner warn">
              <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>Langfuse Cloud 側で Topics が未設定または解析待機中です。</strong>
                <div>
                  Langfuse Cloud UI の Topics 画面で 4 観点（Intent / Sentiment / Outcome / Issues）と Rule を有効化すると、同期Runで分類・可視化・改善提案が利用できます（Hobby枠: 月50,000 units / 初期100 Trace推奨）。
                </div>
              </div>
            </div>
          )}

          <section className="card controls-bar" aria-label="分析実行コントロール">
            <label className="field">
              <span>開始日（JST）</span>
              <input type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
            </label>
            <label className="field">
              <span>終了日（JST）</span>
              <input type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} />
            </label>
            <label className="field">
              <span>環境フィルタ（任意）</span>
              <input
                type="text"
                placeholder="例: production"
                value={environment}
                onChange={(e) => setEnvironment(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Run 履歴</span>
              <select
                value={selectedRunId}
                onChange={(e) => setSelectedRunId(e.target.value)}
                disabled={!runs.length}
              >
                {runs.length === 0 && <option value="">履歴なし</option>}
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} ({STATUS_LABELS[r.status]?.text || r.status})
                  </option>
                ))}
              </select>
            </label>
            <label className="field" style={{ alignSelf: "center" }}>
              <span style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={generateReport}
                  onChange={(e) => setGenerateReport(e.target.checked)}
                  style={{ minWidth: "auto" }}
                />
                AI要約・改善案も生成
              </span>
            </label>
            <button
              type="button"
              className="btn-primary"
              disabled={creatingRun || !!engineError}
              onClick={handleCreateRun}
            >
              <Play size={15} />
              {creatingRun ? "同期開始中..." : "Topics同期・分析を実行"}
            </button>
            <button type="button" className="btn-secondary" onClick={fetchInitial}>
              <RefreshCw size={14} /> 更新
            </button>
          </section>

          {selectedRun && (
            <div className="banner info">
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
                <span className={`badge ${statusInfo?.tone || "neutral"}`}>
                  {statusInfo?.text || selectedRun.status}
                </span>
                <span>{selectedRun.progress_message}</span>
                {selectedRun.error_message && (
                  <span style={{ color: "#991b1b" }}>({selectedRun.error_message})</span>
                )}
              </div>
            </div>
          )}

          <section className="metrics" aria-label="概要指標">
            <article className="card metric">
              <div className="icon blue"><Database size={24} /></div>
              <div>
                <h2>対象Trace数</h2>
                <div className="detail">同期RunのユニークTrace</div>
                <div className="metric-value">{selectedRun ? selectedRun.total_traces : "—"}</div>
              </div>
            </article>
            <article className="card metric">
              <div className="icon green"><CheckCircle2 size={24} /></div>
              <div>
                <h2>トピック割当済み</h2>
                <div className="detail">1つ以上の観点に割当</div>
                <div className="metric-value">{selectedRun ? selectedRun.analyzed_traces : "—"}</div>
              </div>
            </article>
            <article className="card metric">
              <div className="icon purple"><AlertTriangle size={24} /></div>
              <div>
                <h2>未割当 / 欠損</h2>
                <div className="detail">未割当 {selectedRun?.unassigned_traces ?? 0} · 欠損 {selectedRun?.failed_traces ?? 0}</div>
                <div className="metric-value">
                  {selectedRun ? selectedRun.unassigned_traces + selectedRun.failed_traces : "—"}
                </div>
              </div>
            </article>
            <article className="card metric">
              <div className="icon blue"><Clock3 size={24} /></div>
              <div>
                <h2>最終更新（JST）</h2>
                <div className="detail">座標実測: 公開API native座標なし</div>
                <div className="metric-value" style={{ fontSize: 18, marginTop: 12 }}>
                  {selectedRun ? formatJst(selectedRun.updated_at) : "未実行"}
                </div>
              </div>
            </article>
          </section>

          <div className="viz-grid">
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
              />

              {!activeFacetResult ? (
                <div className="empty-state">
                  {selectedRun
                    ? "Topicsデータを同期・集計しています..."
                    : "「Topics同期・分析を実行」を押して Langfuse Cloud Topics の結果を取得してください。"}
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

          <div className="report-grid">
            <AiSummary
              reportResponse={reportData}
              retrying={retryingReport}
              onRetryReport={handleRetryReport}
            />
            <Recommendations
              items={reportData?.report?.recommendations || []}
              onSelectTrace={handleSelectTrace}
            />
          </div>
        </div>
      </main>
    </div>
  );
}
