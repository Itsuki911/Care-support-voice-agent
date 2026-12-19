"use client";

import { useEffect, useState } from "react";
import { Cpu, RotateCcw } from "lucide-react";
import Sidebar from "../sidebar";
import "../observation-list.css";
import "../datasets/datasets.css";

type HardwarePayload = {
  host: {
    platform: string;
    release: string;
    uptimeSeconds: number;
    cpuModel: string;
    cpuCores: number;
    loadAvg: number[];
    totalMemGiB: number;
    usedMemGiB: number;
    freeMemGiB: number;
    memUsedPct: number;
  };
  executorPolicy: {
    minWorkers: number;
    maxWorkers: number;
    maxQueueSize: number;
    dynamicScaling: boolean;
    priorityOrder: string[];
  };
  sampledAt: string;
};

const BENCHMARK_ROWS = [
  { component: "RuleBasedController (10k)", pyP50: "6.4 µs", rustP50: "0.020 µs", speedup: "~320x", decision: "Keep Python (sub-10µs)" },
  { component: "ExecutionGuard (10k)", pyP50: "8.2 µs", rustP50: "0.120 µs", speedup: "~68x", decision: "Keep Python (sub-10µs)" },
  { component: "AudioPreprocessor (16kHz/20ms × 1k)", pyP50: "42.4 µs", rustP50: "0.361 µs", speedup: "~117x", decision: "Primary PyO3 candidate for FFT/DSP" },
];

export default function HardwarePage() {
  const [data, setData] = useState<HardwarePayload | null>(null);
  const [error, setError] = useState("");

  async function refresh() {
    try {
      setError("");
      const res = await fetch("/api/system/hardware", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setData((await res.json()) as HardwarePayload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load hardware metrics");
    }
  }

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 5000);
    return () => clearInterval(timer);
  }, []);

  return (
    <div className="shell">
      <Sidebar section="hardware" />
      <main className="observation-list studio">
        <header>
          <div className="heading">
            <span className="home"><Cpu size={22} /></span>
            <div>
              <h1>Hardware &amp; Runtime Monitor</h1>
              <p>Live host telemetry and Conversation Controller SDK ParallelTaskExecutor scheduling bounds</p>
            </div>
          </div>
          <div className="studio-header-actions">
            <button type="button" className="studio-btn" onClick={() => void refresh()}>
              <RotateCcw size={14} /> Refresh
            </button>
          </div>
        </header>

        {error && <div role="alert" className="studio-banner error">{error}</div>}

        <section className="metrics-frameless" aria-label="Host telemetry">
          <div className="metric-plain">
            <div className="label">CPU Cores</div>
            <div className="value">{data ? data.host.cpuCores : "—"}</div>
          </div>
          <div className="metric-plain">
            <div className="label">Memory Used</div>
            <div className="value">{data ? `${data.host.memUsedPct}%` : "—"}</div>
          </div>
          <div className="metric-plain">
            <div className="label">RAM (Used / Total)</div>
            <div className="value">
              {data ? `${data.host.usedMemGiB} / ${data.host.totalMemGiB} GiB` : "—"}
            </div>
          </div>
          <div className="metric-plain">
            <div className="label">Executor Bounds</div>
            <div className="value">
              {data ? `${data.executorPolicy.minWorkers}–${data.executorPolicy.maxWorkers} workers` : "—"}
            </div>
          </div>
        </section>

        <section className="section-flat">
          <h2>Host &amp; Executor Runtime</h2>
          <ul className="studio-history-list">
            <li><span>CPU Model</span><span>{data?.host.cpuModel ?? "Loading..."}</span></li>
            <li><span>Platform / OS</span><span>{data ? `${data.host.platform} · ${data.host.release}` : "Loading..."}</span></li>
            <li><span>Priority Queue Order</span><span>{data?.executorPolicy.priorityOrder.join(" > ") ?? "—"}</span></li>
            <li><span>Overload Shedding</span><span>Sheds <code>AUDIO_FEATURE</code> / <code>BATCH_ANALYTICS</code>; protects <code>SAFETY_AUDIO</code></span></li>
            <li><span>Last Sampled</span><span>{data?.sampledAt ?? "—"}</span></li>
          </ul>
        </section>

        <section className="section-flat">
          <h2>Phase 5 Benchmark Baseline (Python 3.11 vs Rust 1.83 --release)</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Component</th>
                  <th scope="col">Python p50</th>
                  <th scope="col">Rust p50</th>
                  <th scope="col">Speedup</th>
                  <th scope="col">D07 Adoption Status</th>
                </tr>
              </thead>
              <tbody>
                {BENCHMARK_ROWS.map((row) => (
                  <tr key={row.component}>
                    <td><strong>{row.component}</strong></td>
                    <td><code>{row.pyP50}</code></td>
                    <td><code>{row.rustP50}</code></td>
                    <td><strong>{row.speedup}</strong></td>
                    <td>{row.decision}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
