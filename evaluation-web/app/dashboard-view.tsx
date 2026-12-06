"use client";

import Sidebar from "./sidebar";
import Link from "next/link";
import { useState } from "react";
import { CalendarDays, House } from "lucide-react";
import {
  Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";

type Data = Awaited<ReturnType<typeof import("./dashboard-data").getDashboard>>;

type DeltaInfo = { text: string; tone: "positive" | "negative" | "neutral" };

function formatCountDelta(connected: boolean, current: number, previous: number): DeltaInfo {
  if (!connected) return { text: "先週比 N/A", tone: "neutral" };
  const diff = current - previous;
  if (diff >= 0) return { text: `先週比 +${diff}`, tone: "positive" };
  return { text: `先週比 ${diff}`, tone: "negative" };
}

function formatScoreDelta(current: number | null, previous: number | null): DeltaInfo {
  if (current == null || previous == null) return { text: "先週比 N/A", tone: "neutral" };
  const diff = Number((current - previous).toFixed(2));
  if (diff >= 0) return { text: `先週比 +${diff.toFixed(2)}`, tone: "positive" };
  return { text: `先週比 ${diff.toFixed(2)}`, tone: "negative" };
}

function formatCostDelta(current: number | null, previous: number | null): DeltaInfo {
  if (current == null || previous == null) return { text: "先週比 N/A", tone: "neutral" };
  const diff = Number((current - previous).toFixed(4));
  if (diff >= 0) return { text: `先週比 +$${diff.toFixed(4)}`, tone: "positive" };
  return { text: `先週比 -$${Math.abs(diff).toFixed(4)}`, tone: "negative" };
}

export default function DashboardView({ data }: { data: Data }) {
  const dateKey = (value: string | number) => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(new Date(value));
  const [from, setFrom] = useState(() => dateKey(data.start));
  const [to, setTo] = useState(() => dateKey(new Date(data.end).getTime() - 1));
  const [open, setOpen] = useState(false);
  const invalidRange = !from || !to || from > to || (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) >= 366 * 86400000;

  const metrics = [
    {
      label: "セッション数",
      value: data.connected ? String(data.count) : "N/A",
      detail: "期間内に観測されたセッション",
      delta: formatCountDelta(data.connected, data.count, data.previous.count),
    },
    {
      label: "評価平均スコア",
      value: data.average?.toFixed(2) ?? "N/A",
      detail: "DeepEval · 会話評価の平均",
      delta: formatScoreDelta(data.average, data.previous.average),
    },
    {
      label: "安全性テスト合格率",
      value: "N/A",
      detail: "独立テスト · 未接続",
      delta: { text: "先週比 N/A", tone: "neutral" as const },
    },
    {
      label: "推定コスト（LLM）",
      value: data.cost == null ? "N/A" : `$${data.cost.toFixed(4)}`,
      detail: "計測済み生成コストの小計",
      delta: formatCostDelta(data.cost, data.previous.cost),
    },
  ];

  const hasTrendData = data.trend.some(point => point.quality != null || point.prevQuality != null);
  const date = (value: string) => new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", dateStyle: "short", timeStyle: "short" }).format(new Date(value));

  return (
    <div className="shell">
      <Sidebar section="dashboard" />
      <main>
        <header>
          <div className="heading">
            <div className="home"><House size={24} /></div>
            <div>
              <h1>ダッシュボード</h1>
              <p>音声Agentの観測・評価・安全性検証・設定管理</p>
            </div>
          </div>
          <div className="environment">
            <strong>観測データ</strong>
            <span>{data.connected ? "Langfuse 接続済み" : "Langfuse 未接続"}</span>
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
                  <strong>表示期間（日本時間）</strong>
                  <label>開始日<input type="date" name="from" required value={from} onChange={event => setFrom(event.target.value)} /></label>
                  <label>終了日<input type="date" name="to" required value={to} onChange={event => setTo(event.target.value)} /></label>
                  {invalidRange && <p role="alert">開始日から終了日までを366日以内で選択してください。</p>}
                  <div className="date-actions">
                    <button type="button" onClick={() => setOpen(false)}>キャンセル</button>
                    <button type="submit" disabled={invalidRange}>適用</button>
                  </div>
                </form>
              )}
            </div>
          </div>

          <section className="metrics metrics-frameless" aria-label="主要指標">
            {metrics.map(({ label, value, detail, delta }) => (
              <article className="metric-plain" key={label}>
                <h2>{label}</h2>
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
              <h2>通常評価スコアの推移</h2>
              {!hasTrendData ? (
                <p>この期間に評価データはありません。</p>
              ) : (
                <div className="chart" role="img" aria-label="DeepEval の日別平均スコア（今週と先週の比較）">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 600, height: 220 }}>
                    <AreaChart data={data.trend} margin={{ top: 10, right: 18, bottom: 0, left: 0 }}>
                      <CartesianGrid vertical={false} stroke="#e4e4e7" />
                      <XAxis dataKey="day" axisLine={false} tickLine={false} tickMargin={10} />
                      <YAxis domain={[0, 1]} tickFormatter={(value: number) => value.toFixed(2)} axisLine={false} tickLine={false} width={44} />
                      <Tooltip />
                      <Legend verticalAlign="top" align="right" />
                      <Area
                        dataKey="prevQuality"
                        name="先週（比較）"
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
                        name="今週（通常評価）"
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
              <h2>安全性評価の結果</h2>
              <p className="detail">安全性テストの実データは未接続です。</p>
            </section>

            <section className="section-flat panel-full">
              <div className="panel-heading">
                <h2>最近のセッション</h2>
                <Link href="/sessions">すべて見る →</Link>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {["セッションID", "日時（JST）", "LLM", "評価スコア", "安全性"].map((label) => (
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
                        <td><span className="status">未取得</span></td>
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
