"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CalendarDays, ChevronLeft, ChevronRight, DollarSign, RefreshCw } from "lucide-react";
import {
  Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import type { MonthlyCostOverview } from "./cost-calc";
import StudioRuns from "../evaluations/studio-runs";

function fmtUsd(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "N/A";
  if (value > 0 && value < 0.0001) return `$${value.toFixed(6)}`;
  return `$${value.toFixed(4)}`;
}

function fmtPct(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}

function fmtMonthLabel(ym: string): string {
  const [y, m] = ym.split("-").map(Number);
  if (!y || !m) return ym;
  return new Intl.DateTimeFormat("en-US", { year: "numeric", month: "long", timeZone: "UTC" }).format(new Date(Date.UTC(y, m - 1, 1)));
}

function fmtMonthShort(ym: string): string {
  const [y, m] = ym.split("-").map(Number);
  if (!y || !m) return ym;
  return new Intl.DateTimeFormat("en-US", { year: "2-digit", month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(y, m - 1, 1)));
}

function fmtTokens(n: number): string {
  if (!n) return "—";
  return n.toLocaleString("en-US");
}

function fmtMonthDelta(current: number, previous: number | null): { text: string; tone: "positive" | "negative" | "neutral" } {
  if (previous === null) return { text: "vs prior mo N/A", tone: "neutral" };
  const diff = current - previous;
  if (Math.abs(diff) < 0.00005) return { text: "vs prior mo $0.0000", tone: "neutral" };
  if (diff > 0) return { text: `vs prior mo +$${diff.toFixed(4)}`, tone: "negative" };
  return { text: `vs prior mo -$${Math.abs(diff).toFixed(4)}`, tone: "positive" };
}

function shiftYm(ym: string, delta: number): string {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

export default function CostView({ initialData }: { initialData: MonthlyCostOverview }) {
  const router = useRouter();
  const [data, setData] = useState<MonthlyCostOverview>(initialData);
  const [loading, setLoading] = useState(false);

  const loadMonth = useCallback(
    async (targetMonth: string, updateUrl = false) => {
      setLoading(true);
      try {
        const res = await fetch(`/api/costs?month=${encodeURIComponent(targetMonth)}`, { cache: "no-store" });
        if (res.ok) {
          const next = (await res.json()) as MonthlyCostOverview;
          setData(next);
          if (updateUrl) {
            router.replace(`/costs?month=${encodeURIComponent(next.selectedMonth)}`, { scroll: false });
          }
        }
      } catch {
        // keep current view on transient fetch failure
      } finally {
        setLoading(false);
      }
    },
    [router],
  );

  // Sync if server-rendered initialData changes (e.g. browser back/forward)
  useEffect(() => {
    setData(initialData);
  }, [initialData]);

  // Auto-refresh every 60s when the tab is visible
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadMonth(data.selectedMonth, false);
      }
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [data.selectedMonth, loadMonth]);

  const handleSelectMonth = (month: string) => {
    void loadMonth(month, true);
  };

  const canGoNext = data.selectedMonth < data.currentMonth;
  const delta = fmtMonthDelta(data.totalCost, data.previousMonthTotalCost);
  const voiceShare = data.totalCost > 0 ? data.voiceAgentCost / data.totalCost : 0;
  const evalAndInsightsCost = data.deepevalCost + data.insightsCost;
  const evalAndInsightsCount =
    (data.categories.find((c) => c.category === "deepeval")?.count ?? 0) +
    (data.categories.find((c) => c.category === "insights")?.count ?? 0);

  const hasDailyData = data.dailyTrend.some((d) => d.total > 0);
  const historyChartData = data.monthlyHistory.map((m) => ({
    ...m,
    label: fmtMonthShort(m.month),
  }));

  const updatedJst = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Tokyo",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(data.generatedAt));

  return (
    <main className="cost-page">
      <header>
        <div className="heading">
          <div className="home"><DollarSign size={24} /></div>
          <div>
            <h1>Cost</h1>
            <p>Monthly total usage cost across Voice Agent, DeepEval, and Insights</p>
          </div>
        </div>
        <div className="environment">
          <strong>Sources</strong>
          <span>
            Langfuse {data.sources.langfuse === "connected" ? "Connected" : data.sources.langfuse === "fallback" ? "Local Export" : "Unavailable"}
            {" · "}
            Insights {data.sources.insights === "connected" ? "Connected" : "Offline"}
          </span>
        </div>
      </header>

      <div className="content">
        <div className="cost-toolbar">
          <div className="cost-month-controls" role="group" aria-label="Month selector">
            <button
              type="button"
              className="cost-nav-btn"
              aria-label="Previous month"
              disabled={loading}
              onClick={() => handleSelectMonth(shiftYm(data.selectedMonth, -1))}
            >
              <ChevronLeft size={16} />
            </button>
            <label className="cost-month-select-wrap">
              <CalendarDays size={16} aria-hidden="true" />
              <select
                aria-label="Select month"
                value={data.selectedMonth}
                disabled={loading}
                onChange={(e) => handleSelectMonth(e.target.value)}
              >
                {data.availableMonths.map((ym) => (
                  <option key={ym} value={ym}>
                    {fmtMonthLabel(ym)} ({ym})
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="cost-nav-btn"
              aria-label="Next month"
              disabled={loading || !canGoNext}
              onClick={() => handleSelectMonth(shiftYm(data.selectedMonth, 1))}
            >
              <ChevronRight size={16} />
            </button>
          </div>

          <div className="cost-toolbar-meta">
            <span className="cost-updated">Auto-refresh 60s · Updated {updatedJst} JST</span>
            <button
              type="button"
              className="cost-refresh-btn"
              disabled={loading}
              onClick={() => void loadMonth(data.selectedMonth, false)}
            >
              <RefreshCw size={14} className={loading ? "spin" : undefined} />
              <span>{loading ? "Refreshing..." : "Refresh"}</span>
            </button>
          </div>
        </div>

        <StudioRuns month={data.selectedMonth} costs />
        <section className="metrics metrics-frameless" aria-label="Monthly Cost KPIs">
          <article className="metric-plain">
            <h2>Monthly Total Cost</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{fmtUsd(data.totalCost)}</div>
              <span className={`metric-delta ${delta.tone}`}>{delta.text}</span>
            </div>
            <div className="detail">
              {fmtMonthLabel(data.selectedMonth)} · Measured {fmtUsd(data.measuredCost)} / Est. {fmtUsd(data.estimatedCost)}
            </div>
          </article>

          <article className="metric-plain">
            <h2>Voice Agent</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{fmtUsd(data.voiceAgentCost)}</div>
              <span className="metric-delta neutral">{fmtPct(voiceShare)} of total</span>
            </div>
            <div className="detail">LLM requests + Memory extraction &amp; consolidation</div>
          </article>

          <article className="metric-plain">
            <h2>DeepEval &amp; Insights</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{fmtUsd(evalAndInsightsCost)}</div>
              <span className="metric-delta neutral">{evalAndInsightsCount} runs</span>
            </div>
            <div className="detail">
              DeepEval {fmtUsd(data.deepevalCost)} · Insights {fmtUsd(data.insightsCost)}
            </div>
          </article>

          <article className="metric-plain">
            <h2>All-Time Total</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{fmtUsd(data.allTimeTotalCost)}</div>
              <span className="metric-delta neutral">{data.monthlyHistory.length} mo</span>
            </div>
            <div className="detail">{data.allTimeEntryCount.toLocaleString("en-US")} billed operations recorded</div>
          </article>
        </section>

        <div className="cost-charts-grid">
          <section className="card panel">
            <div className="panel-heading">
              <h2>Daily Cost Breakdown ({data.selectedMonth})</h2>
              <span className="cost-sub">USD per day (JST)</span>
            </div>
            {!hasDailyData ? (
              <p className="detail">No recorded cost entries for {fmtMonthLabel(data.selectedMonth)}.</p>
            ) : (
              <div className="chart" role="img" aria-label={`Daily cost breakdown for ${data.selectedMonth}`}>
                <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 520, height: 220 }}>
                  <BarChart data={data.dailyTrend} margin={{ top: 10, right: 12, bottom: 0, left: 4 }}>
                    <CartesianGrid vertical={false} stroke="#e4e4e7" />
                    <XAxis dataKey="label" axisLine={false} tickLine={false} tickMargin={8} interval="preserveStartEnd" />
                    <YAxis tickFormatter={(v: number) => `$${v.toFixed(3)}`} axisLine={false} tickLine={false} width={58} />
                    <Tooltip formatter={(v: unknown) => fmtUsd(typeof v === "number" ? v : Number(v))} />
                    <Legend verticalAlign="top" align="right" />
                    <Bar dataKey="voiceAgent" name="Voice Agent" stackId="cost" fill="#ea580c" radius={[0, 0, 0, 0]} isAnimationActive={false} />
                    <Bar dataKey="deepeval" name="DeepEval" stackId="cost" fill="#fb923c" radius={[0, 0, 0, 0]} isAnimationActive={false} />
                    <Bar dataKey="insights" name="Insights" stackId="cost" fill="#fdba74" radius={[3, 3, 0, 0]} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>

          <section className="card panel">
            <div className="panel-heading">
              <h2>Monthly Cost History</h2>
              <span className="cost-sub">Click a bar to view month</span>
            </div>
            <div className="chart" role="img" aria-label="Monthly total cost history">
              <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 520, height: 220 }}>
                <BarChart data={historyChartData} margin={{ top: 10, right: 12, bottom: 0, left: 4 }}>
                  <CartesianGrid vertical={false} stroke="#e4e4e7" />
                  <XAxis dataKey="label" axisLine={false} tickLine={false} tickMargin={8} />
                  <YAxis tickFormatter={(v: number) => `$${v.toFixed(3)}`} axisLine={false} tickLine={false} width={58} />
                  <Tooltip formatter={(v: unknown) => fmtUsd(typeof v === "number" ? v : Number(v))} />
                  <Legend verticalAlign="top" align="right" />
                  <Bar
                    dataKey="voiceAgent"
                    name="Voice Agent"
                    stackId="hist"
                    fill="#ea580c"
                    cursor="pointer"
                    onClick={(bar) => {
                      const month = (bar as { month?: string })?.month;
                      if (month) handleSelectMonth(month);
                    }}
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="deepeval"
                    name="DeepEval"
                    stackId="hist"
                    fill="#fb923c"
                    cursor="pointer"
                    onClick={(bar) => {
                      const month = (bar as { month?: string })?.month;
                      if (month) handleSelectMonth(month);
                    }}
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="insights"
                    name="Insights"
                    stackId="hist"
                    fill="#fdba74"
                    radius={[3, 3, 0, 0]}
                    cursor="pointer"
                    onClick={(bar) => {
                      const month = (bar as { month?: string })?.month;
                      if (month) handleSelectMonth(month);
                    }}
                    isAnimationActive={false}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>
        </div>

        <section className="section-flat">
          <div className="panel-heading">
            <h2>Breakdown by Category ({data.selectedMonth})</h2>
            <span className="cost-sub">Total {fmtUsd(data.totalCost)}</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Calls / Runs</th>
                  <th>Input Tokens</th>
                  <th>Output Tokens</th>
                  <th>Share</th>
                  <th>Cost (USD)</th>
                </tr>
              </thead>
              <tbody>
                {data.categories.map((cat) => (
                  <tr key={cat.category}>
                    <td>
                      <span className={`cost-dot cost-dot-${cat.category}`} aria-hidden="true" />
                      {cat.label}
                    </td>
                    <td>{cat.count.toLocaleString("en-US")}</td>
                    <td>{fmtTokens(cat.inputTokens)}</td>
                    <td>{fmtTokens(cat.outputTokens)}</td>
                    <td>
                      <div className="cost-share-cell">
                        <div className="cost-share-track">
                          <div className="cost-share-fill" style={{ width: `${Math.min(100, cat.share * 100)}%` }} />
                        </div>
                        <span>{fmtPct(cat.share)}</span>
                      </div>
                    </td>
                    <td className="cost-num">{fmtUsd(cat.costUsd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section-flat">
          <div className="panel-heading">
            <h2>Breakdown by Model ({data.selectedMonth})</h2>
            <span className="cost-sub">{data.models.length} model entries</span>
          </div>
          {!data.models.length ? (
            <p className="detail">No model usage recorded in {fmtMonthLabel(data.selectedMonth)}.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Category</th>
                    <th>Calls</th>
                    <th>Input Tokens</th>
                    <th>Output Tokens</th>
                    <th>Pricing Source</th>
                    <th>Cost (USD)</th>
                  </tr>
                </thead>
                <tbody>
                  {data.models.map((m) => (
                    <tr key={`${m.category}-${m.model}`}>
                      <td><code>{m.model}</code></td>
                      <td>{m.categoryLabel}</td>
                      <td>{m.count.toLocaleString("en-US")}</td>
                      <td>{fmtTokens(m.inputTokens)}</td>
                      <td>{fmtTokens(m.outputTokens)}</td>
                      <td>
                        <span className="cost-badge">
                          {m.measuredCount > 0 && m.estimatedCount > 0
                            ? "Mixed"
                            : m.measuredCount > 0
                              ? "Measured"
                              : "Estimated"}
                        </span>
                      </td>
                      <td className="cost-num">{fmtUsd(m.costUsd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="section-flat">
          <div className="panel-heading">
            <h2>Monthly Summary History</h2>
            <span className="cost-sub">All-time total {fmtUsd(data.allTimeTotalCost)}</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Month</th>
                  <th>Voice Agent (LLM)</th>
                  <th>Voice Agent (Memory)</th>
                  <th>DeepEval</th>
                  <th>Insights</th>
                  <th>Total (USD)</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {[...data.monthlyHistory].reverse().map((row) => (
                  <tr key={row.month} className={row.month === data.selectedMonth ? "cost-row-active" : undefined}>
                    <td><strong>{row.month}</strong></td>
                    <td className="cost-num">{fmtUsd(row.voiceLlm)}</td>
                    <td className="cost-num">{fmtUsd(row.voiceMemory)}</td>
                    <td className="cost-num">{fmtUsd(row.deepeval)}</td>
                    <td className="cost-num">{fmtUsd(row.insights)}</td>
                    <td className="cost-num"><strong>{fmtUsd(row.total)}</strong></td>
                    <td>
                      {row.month === data.selectedMonth ? (
                        <span className="cost-selected-label">Viewing</span>
                      ) : (
                        <button type="button" className="cost-link-btn" onClick={() => handleSelectMonth(row.month)}>
                          Inspect →
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </main>
  );
}
