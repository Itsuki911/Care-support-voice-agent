"use client";

import Sidebar from "./sidebar";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CalendarDays, House } from "lucide-react";
import {
  Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";
import type { MonthlyCostOverview } from "./costs/cost-calc";

type Data = Awaited<ReturnType<typeof import("./dashboard-data").getDashboard>>;

type DeltaInfo = { text: string; tone: "positive" | "negative" | "neutral" };

function formatCountDelta(connected: boolean, current: number, previous: number): DeltaInfo {
  if (!connected) return { text: "vs prior wk N/A", tone: "neutral" };
  const diff = current - previous;
  if (diff >= 0) return { text: `vs prior wk +${diff}`, tone: "positive" };
  return { text: `vs prior wk ${diff}`, tone: "negative" };
}

function formatScoreDelta(current: number | null, previous: number | null): DeltaInfo {
  if (current == null || previous == null) return { text: "vs prior wk N/A", tone: "neutral" };
  const diff = Number((current - previous).toFixed(2));
  if (diff >= 0) return { text: `vs prior wk +${diff.toFixed(2)}`, tone: "positive" };
  return { text: `vs prior wk ${diff.toFixed(2)}`, tone: "negative" };
}

function formatMonthlyCostDelta(current: number, previous: number | null): DeltaInfo {
  if (previous == null) return { text: "vs prior mo N/A", tone: "neutral" };
  const diff = Number((current - previous).toFixed(4));
  if (Math.abs(diff) < 0.00005) return { text: "vs prior mo $0.0000", tone: "neutral" };
  if (diff > 0) return { text: `vs prior mo +$${diff.toFixed(4)}`, tone: "negative" };
  return { text: `vs prior mo -$${Math.abs(diff).toFixed(4)}`, tone: "positive" };
}

export default function DashboardView({ data, monthlyCost: initialMonthlyCost }: { data: Data; monthlyCost: MonthlyCostOverview }) {
  const dateKey = (value: string | number) => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(new Date(value));
  const [from, setFrom] = useState(() => dateKey(data.start));
  const [to, setTo] = useState(() => dateKey(new Date(data.end).getTime() - 1));
  const [open, setOpen] = useState(false);
  const [monthlyCost, setMonthlyCost] = useState<MonthlyCostOverview>(initialMonthlyCost);
  const invalidRange = !from || !to || from > to || (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) >= 366 * 86400000;

  useEffect(() => {
    setMonthlyCost(initialMonthlyCost);
  }, [initialMonthlyCost]);

  useEffect(() => {
    const timer = window.setInterval(async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const res = await fetch("/api/costs", { cache: "no-store" });
        if (res.ok) {
          setMonthlyCost((await res.json()) as MonthlyCostOverview);
        }
      } catch {
        // ignore transient refresh failure
      }
    }, 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const metrics = [
    {
      label: "Sessions",
      value: data.connected ? String(data.count) : "N/A",
      detail: "Observed in selected range",
      delta: formatCountDelta(data.connected, data.count, data.previous.count),
      href: undefined as string | undefined,
    },
    {
      label: "Avg Eval Score",
      value: data.average?.toFixed(2) ?? "N/A",
      detail: "DeepEval · conversation average",
      delta: formatScoreDelta(data.average, data.previous.average),
      href: undefined as string | undefined,
    },
    {
      label: "Safety Pass Rate",
      value: "N/A",
      detail: "Independent suite · disconnected",
      delta: { text: "vs prior wk N/A", tone: "neutral" as const },
      href: undefined as string | undefined,
    },
    {
      label: `Monthly Total Cost (${monthlyCost.selectedMonth})`,
      value: `$${monthlyCost.totalCost.toFixed(4)}`,
      detail: `Voice + DeepEval + Insights · All-time $${monthlyCost.allTimeTotalCost.toFixed(4)}`,
      delta: formatMonthlyCostDelta(monthlyCost.totalCost, monthlyCost.previousMonthTotalCost),
      href: "/costs",
    },
  ];

  const hasTrendData = data.trend.some(point => point.quality != null || point.prevQuality != null);
  const date = (value: string) => new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Tokyo", dateStyle: "short", timeStyle: "short" }).format(new Date(value));

  return (
    <div className="shell">
      <Sidebar section="dashboard" />
      <main>
        <header>
          <div className="heading">
            <div className="home"><House size={24} /></div>
            <div>
              <h1>Dashboard</h1>
              <p>Voice agent observability, evaluation, safety, and configuration</p>
            </div>
          </div>
          <div className="environment">
            <strong>Telemetry</strong>
            <span>{data.connected ? "Langfuse Connected" : "Langfuse Disconnected"}</span>
          </div>
        </header>
        <div className="content">
          <div className="toolbar toolbar-end">
            <div className="date-picker">
              <button type="button" className="date" aria-expanded={open} aria-controls="dashboard-date-picker" onClick={() => setOpen(!open)}>
                <CalendarDays size={17} /> {dateKey(data.start)} – {dateKey(new Date(data.end).getTime() - 1)} JST
              </button>
              {open && (
                <form
                  id="dashboard-date-picker"
                  className="date-popover"
                  action="/"
                  method="get"
                  onSubmit={() => {
                    document.cookie = `dashboard_from=${encodeURIComponent(from)}; Path=/; Max-Age=31536000; SameSite=Lax`;
                    document.cookie = `dashboard_to=${encodeURIComponent(to)}; Path=/; Max-Age=31536000; SameSite=Lax`;
                  }}
                >
                  <strong>Date Range (JST)</strong>
                  <label>Start Date<input type="date" name="from" required value={from} onChange={event => setFrom(event.target.value)} /></label>
                  <label>End Date<input type="date" name="to" required value={to} onChange={event => setTo(event.target.value)} /></label>
                  {invalidRange && <p role="alert">Select a valid range within 366 days.</p>}
                  <div className="date-actions">
                    <button type="button" onClick={() => setOpen(false)}>Cancel</button>
                    <button type="submit" disabled={invalidRange}>Apply</button>
                  </div>
                </form>
              )}
            </div>
          </div>

          <section className="metrics metrics-frameless" aria-label="Key Metrics">
            {metrics.map(({ label, value, detail, delta, href }) => (
              <article className="metric-plain" key={label}>
                <h2>
                  {href ? <Link href={href} style={{ color: "inherit", textDecoration: "none" }}>{label} →</Link> : label}
                </h2>
                <div className="metric-plain-row">
                  <div className="metric-value">{value}</div>
                  <span className={`metric-delta ${delta.tone}`}>{delta.text}</span>
                </div>
                <div className="detail">{detail}</div>
              </article>
            ))}
          </section>

          <div className="panels">
            <section className="card panel">
              <h2>Evaluation Score Trend</h2>
              {!hasTrendData ? (
                <p>No evaluation data in this date range.</p>
              ) : (
                <div className="chart" role="img" aria-label="Daily average DeepEval score (current vs prior week)">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 600, height: 220 }}>
                    <AreaChart data={data.trend} margin={{ top: 10, right: 18, bottom: 0, left: 0 }}>
                      <CartesianGrid vertical={false} stroke="#e4e4e7" />
                      <XAxis dataKey="day" axisLine={false} tickLine={false} tickMargin={10} />
                      <YAxis domain={[0, 1]} tickFormatter={(value: number) => value.toFixed(2)} axisLine={false} tickLine={false} width={44} />
                      <Tooltip />
                      <Legend verticalAlign="top" align="right" />
                      <Area
                        dataKey="prevQuality"
                        name="Prior Period"
                        stroke="#ea580c"
                        strokeOpacity={0.32}
                        strokeWidth={2}
                        strokeDasharray="4 4"
                        fill="#fed7aa"
                        fillOpacity={0.14}
                        dot={{ r: 2.5, fill: "#ffffff", stroke: "#ea580c", strokeOpacity: 0.35 }}
                        connectNulls
                        isAnimationActive={false}
                      />
                      <Area
                        dataKey="quality"
                        name="Current Period"
                        stroke="#ea580c"
                        strokeWidth={2.5}
                        fill="#ffedd5"
                        fillOpacity={0.55}
                        dot={{ r: 3.5, fill: "#ffffff", stroke: "#ea580c", strokeWidth: 2 }}
                        connectNulls
                        isAnimationActive={false}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            <section className="section-flat">
              <h2>Safety Evaluation</h2>
              <p className="detail">Live safety test data is not connected yet.</p>
            </section>

            <section className="section-flat panel-full">
              <div className="panel-heading">
                <h2>Recent Sessions</h2>
                <Link href="/sessions">View all →</Link>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {["Session ID", "Timestamp (JST)", "Model", "Eval Score", "Safety"].map((label) => (
                        <th key={label} scope="col">{label}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.sessions.map(({ id, time, model, score }) => (
                      <tr key={id}>
                        <td><Link href={`/sessions/${encodeURIComponent(id)}`}>{id}</Link></td>
                        <td>{date(time)}</td>
                        <td>{model}</td>
                        <td>{score?.toFixed(2) ?? "N/A"}</td>
                        <td><span className="status">Pending</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
