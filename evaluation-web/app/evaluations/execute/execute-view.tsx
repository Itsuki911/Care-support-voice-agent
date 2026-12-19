"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Play, RotateCcw, Square } from "lucide-react";
import {
  errorText,
  executionLink,
  resultLink,
  studio,
  versionLink,
  versionPath,
  type Version,
} from "../../datasets/studio-api";

type Quote = {
  id: string;
  as_of: string | null;
  ready: boolean;
  low: string | null;
  high: string | null;
  llm_high: string | null;
  assumptions: string;
  items: { component: string; model: string; low: string | null; high: string | null }[];
};

type Settings = {
  agent: string;
  model: string;
  evaluator: string;
  parallel: number;
  output_tokens: number;
  tts: boolean;
  tts_model: string;
  compare_response: boolean;
  compare_tools: boolean;
  execution_mode?: "legacy" | "sandbox";
  scenario_version?: string;
};

type Estimate = { id: string; quote: Quote };

type Result = {
  conversation_id: string;
  turn_id?: string;
  turn_index?: number;
  recognized_text?: string;
  response?: string;
  tool_calls?: string[];
  expected_response_match?: boolean | null;
  expected_tools_match?: boolean | null;
  judge_pass?: boolean | null;
  metrics?: { metric: string; raw_value: number | null }[];
};

type Run = {
  id: string;
  state: string;
  version_id: string;
  quote: Quote;
  config: Settings;
  first_approved_at: string;
  second_approved_at: string;
  stop_requested: boolean;
  reason: string | null;
  trace_id: string | null;
  actual: string;
  difference: string | null;
  cap: string | null;
  results: Result[];
  usage: {
    component: string;
    model: string;
    actual: number | null;
    unconfirmed: number | null;
    unconfirmed_calls: number;
  }[];
};

const MODELS = [
  "openai/gpt-4o-mini",
  "openai/gpt-4.1-mini",
  "anthropic/claude-haiku-5.5",
  "openai/gpt-6-luna",
  "google/gemini-2.5-flash",
  "qwen/qwen3.8-flash",
];

const TTS_MODELS = [
  { id: "hexgrad/kokoro-82m", label: "hexgrad/kokoro-82m ($0.99 / 1M chars)" },
  { id: "heygen/heygen-voice-1-turbo", label: "heygen/heygen-voice-1-turbo ($4 / 1M chars)" },
  { id: "fish-audio/drama-3", label: "fish-audio/drama-3 ($10 / 1M chars)" },
  { id: "fish-audio/s2.1-pro", label: "fish-audio/s2.1-pro ($15 / 1M chars)" },
  { id: "elevenlabs/eleven-flash-v2.5", label: "elevenlabs/eleven-flash-v2.5 ($40 / 1M chars)" },
];

const SANDBOX_SCENARIOS = [
  { id: "care-custom-suite:v1", label: "care-custom-suite · v1 (PUBLISHED)" },
  { id: "memory-isolation-suite:v1", label: "memory-isolation-suite · v1 (VALIDATED)" },
];

const usd = (amount: string | number | null) => (amount === null ? "Unpriced" : `$${amount}`);
const active = (state: string) => state === "Queued" || state === "Running";
const match = (value: boolean | null | undefined) => (value == null ? "—" : value ? "PASS" : "FAIL");

const REASONS: Record<string, string> = {
  budget: "Stopped new calls because the execution budget cap was reached.",
  user: "Stop requested by user.",
  execution_error: "An error occurred during evaluation execution.",
  preflight_or_worker_error: "Check published dataset integrity, rate table, and OpenRouter API configuration.",
  worker_interrupted: "Evaluation worker process was interrupted.",
};

function QuoteTable({ quote }: { quote: Quote }) {
  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Component</th>
              <th scope="col">Model (OpenRouter)</th>
              <th scope="col">Estimated Range (USD)</th>
            </tr>
          </thead>
          <tbody>
            {quote.items.map((item) => (
              <tr key={item.component}>
                <td>{item.component}</td>
                <td>{item.model}</td>
                <td>{item.high === null ? "Unpriced" : `${usd(item.low)} – ${usd(item.high)}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="detail" style={{ marginTop: 10 }}>
        LLM Subtotal Max: <strong>{usd(quote.llm_high)}</strong> · Total Estimated Range:{" "}
        <strong>{quote.ready ? `${usd(quote.low)} – ${usd(quote.high)}` : "Unpriced"}</strong>
      </p>
      <p className="detail" style={{ marginTop: 4 }}>
        Rate table as of:{" "}
        {quote.as_of
          ? new Date(quote.as_of).toLocaleString("en-US", { timeZone: "Asia/Tokyo" }) + " JST"
          : "—"}
        . Audio is billed per rounded-up second; LLM estimates account for history and max output tokens.
      </p>
    </>
  );
}

function RunResults({ runId }: { runId: string }) {
  const [run, setRun] = useState<Run>();
  const [version, setVersion] = useState<Version>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const versionId = run?.version_id;

  useEffect(() => {
    let mounted = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await studio<Run>(`runs/${runId}`);
        if (!mounted) return;
        setRun(result);
        setError("");
        if (active(result.state)) timer = setTimeout(poll, 2000);
      } catch (err) {
        if (!mounted) return;
        setError(errorText(err));
        timer = setTimeout(poll, 5000);
      }
    }
    void poll();
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, [runId]);

  useEffect(() => {
    if (!versionId) return;
    let mounted = true;
    studio<Version>(`${versionPath(versionId)}/execution`)
      .then((value) => {
        if (mounted) setVersion(value);
      })
      .catch(() => undefined);
    return () => {
      mounted = false;
    };
  }, [versionId]);

  if (!run) {
    return (
      <p role={error ? "alert" : "status"} className={error ? "studio-error" : "detail"}>
        {error || "Loading evaluation run…"}
      </p>
    );
  }

  const done = run.results.filter((result) => result.turn_id);
  const progress = version?.summary.turns ?? 0;
  const results = [...done].sort(
    (a, b) => a.conversation_id.localeCompare(b.conversation_id) || (a.turn_index ?? 0) - (b.turn_index ?? 0),
  );

  async function stop() {
    setBusy(true);
    try {
      await studio(`runs/${runId}/stop`, {});
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <>
      <section className="section-flat" style={{ borderTop: 0, paddingTop: 0 }}>
        <div className="panel-heading">
          <h2>
            {version?.name ?? "Dataset"} {version ? `v${version.number}` : ""}
          </h2>
          <span className="studio-badge">{run.state}</span>
        </div>
        <p className="detail">
          <Link href={versionLink(run.version_id)}>Dataset Version</Link> · Run ID: <code>{run.id}</code>
        </p>
        <p role="status" style={{ marginTop: 8 }}>
          Progress: <strong>{done.length}</strong>
          {progress ? ` / ${progress}` : ""} Turns
        </p>
        {progress > 0 && <progress max={progress} value={done.length} aria-label="Evaluation progress" />}
        {run.reason && <div className="studio-banner notice" style={{ marginTop: 10 }}>{REASONS[run.reason] ?? run.reason}</div>}
        {error && <div role="alert" className="studio-banner error" style={{ marginTop: 10 }}>{error}</div>}
        {active(run.state) && !run.stop_requested && (
          <div className="studio-actions">
            <button type="button" className="studio-btn danger" disabled={busy} onClick={stop}>
              <Square size={14} /> Stop Execution
            </button>
          </div>
        )}
        <details className="studio-extra">
          <summary>Execution Log</summary>
          <ul className="studio-history-list">
            <li><span>Settings Approved</span><span>{run.first_approved_at}</span></li>
            {run.second_approved_at && <li><span>Cost Approved</span><span>{run.second_approved_at}</span></li>}
            <li>
              <span>Configuration</span>
              <span>
                {run.config.agent} · {run.config.model} · {run.config.evaluator} · Parallel {run.config.parallel}
                {run.config.tts ? ` · TTS ${run.config.tts_model || "Enabled"}` : " · TTS Off"}
              </span>
            </li>
            <li><span>State</span><span>{run.state}</span></li>
          </ul>
        </details>
      </section>

      <section className="section-flat">
        <h2>Cost &amp; Trace</h2>
        <QuoteTable quote={run.quote} />
        <p className="detail" style={{ marginTop: 8 }}>
          Approved Cap: <strong>{usd(run.cap)}</strong> · Recorded Actual: <strong>{usd(run.actual)}</strong> · Diff vs Max Estimate: <strong>{usd(run.difference)}</strong>
        </p>
        {run.usage.length > 0 && (
          <ul className="studio-history-list" style={{ marginTop: 10 }}>
            {run.usage.map((item) => (
              <li key={item.component}>
                <span>{item.component} · {item.model}</span>
                <span>
                  {item.actual === null ? "Pending" : usd(item.actual)}
                  {item.unconfirmed_calls > 0 && ` (unconfirmed: ${item.unconfirmed_calls}, reserved ${usd(item.unconfirmed)})`}
                </span>
              </li>
            ))}
          </ul>
        )}
        {run.trace_id && (
          <div className="studio-actions">
            <Link href={`/traces/${encodeURIComponent(run.trace_id)}`} className="studio-link-btn accent-outline">
              Open Trace →
            </Link>
          </div>
        )}
      </section>

      {results.length > 0 && (
        <section className="section-flat">
          <h2>Turn Evaluation Results</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {[
                    "Conversation",
                    "Turn",
                    "STT Transcript",
                    "Agent Response",
                    "Tools",
                    "Expected Output",
                    "Expected Tools",
                    "LLM Judge",
                  ].map((label) => (
                    <th key={label} scope="col">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {results.map((result) => (
                  <tr key={result.turn_id}>
                    <td>{result.conversation_id}</td>
                    <td>{result.turn_index}</td>
                    <td>{result.recognized_text ?? "—"}</td>
                    <td>{result.response || "—"}</td>
                    <td>{result.tool_calls?.join(", ") || "—"}</td>
                    <td>{match(result.expected_response_match)}</td>
                    <td>{match(result.expected_tools_match)}</td>
                    <td>{match(result.judge_pass)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {run.results
            .filter((result) => result.metrics)
            .map((result) => (
              <p key={result.conversation_id} className="detail" style={{ marginTop: 6 }}>
                {result.conversation_id} · CER:{" "}
                {result.metrics?.find((metric) => metric.metric === "stt.cer.micro")?.raw_value ?? "—"}
              </p>
            ))}
        </section>
      )}
    </>
  );
}

function Configure({ versionId }: { versionId?: string }) {
  const [version, setVersion] = useState<Version>();
  const [versions, setVersions] = useState<Version[]>();
  const [settings, setSettings] = useState<Settings>({
    agent: "care-support",
    model: MODELS[0],
    evaluator: "deterministic",
    parallel: 2,
    output_tokens: 256,
    tts: false,
    tts_model: TTS_MODELS[0].id,
    compare_response: true,
    compare_tools: true,
    execution_mode: "legacy",
    scenario_version: SANDBOX_SCENARIOS[0].id,
  });
  const [estimate, setEstimate] = useState<Estimate>();
  const [cap, setCap] = useState("");
  const [modalStep, setModalStep] = useState<"settings" | "cost" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let mounted = true;
    if (versionId) {
      studio<Version>(`${versionPath(versionId)}/execution`)
        .then((value) => {
          if (mounted) setVersion(value);
        })
        .catch((err) => {
          if (mounted) setError(errorText(err));
        });
    } else {
      studio<Version[]>("versions")
        .then((value) => {
          if (mounted) setVersions(value.filter((row) => row.state === "Published" && row.summary.status === "PASS"));
        })
        .catch((err) => {
          if (mounted) setError(errorText(err));
        });
    }
    return () => {
      mounted = false;
    };
  }, [versionId]);

  async function action(callback: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await callback();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  function confirmApproveSettings() {
    if (!versionId || estimate || busy) return;
    setModalStep(null);
    void action(async () => {
      const result = await studio<Estimate>(`${versionPath(versionId)}/approve-settings`, settings);
      setEstimate(result);
      const high = Number(result.quote.high);
      setCap(result.quote.ready ? (Math.ceil(high * 100_000_000) / 100_000_000).toFixed(8) : "");
    });
  }

  function confirmApproveCost() {
    if (!estimate || busy || !cap) return;
    setModalStep(null);
    void action(async () => {
      await studio(`runs/${estimate.id}/approve-cost`, { quote_id: estimate.quote.id, cap });
      window.location.assign(resultLink(estimate.id));
    });
  }

  return (
    <>
      {error && (
        <div role="alert" className="studio-banner error">
          {error}
        </div>
      )}

      {!versionId && (
        <section className="section-flat" style={{ borderTop: 0, paddingTop: 0 }}>
          <h2>Select a Published Dataset</h2>
          {versions &&
            (versions.length ? (
              <ul className="studio-history-list">
                {versions.map((row) => (
                  <li key={row.id}>
                    <Link href={executionLink(row.id)}>
                      {row.name} · v{row.number} ({row.summary.conversations} Conversations / {row.summary.turns} Turns)
                    </Link>
                    <span className="studio-badge pass">PASS</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="detail">
                No published datasets with PASS validation yet. <Link href="/datasets">Go to Datasets →</Link>
              </p>
            ))}
        </section>
      )}

      {version && (
        <>
          <section className="section-flat" style={{ borderTop: 0, paddingTop: 0 }}>
            <div className="panel-heading">
              <h2>
                <Link href={versionLink(version.id)}>{version.name}</Link> · v{version.number}
              </h2>
              <span className="studio-badge published">
                {version.state} · {version.summary.status}
              </span>
            </div>
            <div className="studio-summary-strip" style={{ marginTop: 12 }}>
              <div className="studio-summary-item">
                <span className="studio-summary-label">Category / Purpose</span>
                <span className="studio-summary-value" style={{ fontSize: 16 }}>
                  {version.category} · {version.purpose}
                </span>
              </div>
              <div className="studio-summary-item">
                <span className="studio-summary-label">Conversations</span>
                <span className="studio-summary-value">{version.summary.conversations}</span>
              </div>
              <div className="studio-summary-item">
                <span className="studio-summary-label">Total Turns</span>
                <span className="studio-summary-value">{version.summary.turns}</span>
              </div>
              <div className="studio-summary-item">
                <span className="studio-summary-label">Audio Duration</span>
                <span className="studio-summary-value">{(version.summary.duration_ms / 1000).toFixed(1)}s</span>
              </div>
            </div>
          </section>

          {version.state === "Published" && version.summary.status === "PASS" && (
            <section className="card panel">
              <h2>Stage 1 · Evaluation Settings (via OpenRouter)</h2>
              <fieldset disabled={busy || !!estimate}>
                <div className="studio-fields">
                  <label>
                    Execution Mode
                    <select
                      aria-label="Execution Mode"
                      value={settings.execution_mode ?? "legacy"}
                      onChange={(e) =>
                        setSettings({
                          ...settings,
                          execution_mode: e.target.value as "legacy" | "sandbox",
                        })
                      }
                    >
                      <option value="legacy">Legacy Runner (STT / Fixture / OpenRouter)</option>
                      <option value="sandbox">Agent Sandbox (Isolated Test DB · Fail-Closed Reset)</option>
                    </select>
                  </label>

                  {settings.execution_mode === "sandbox" && (
                    <label>
                      Test Scenario (Published)
                      <select
                        aria-label="Test Scenario"
                        value={settings.scenario_version ?? SANDBOX_SCENARIOS[0].id}
                        onChange={(e) => setSettings({ ...settings, scenario_version: e.target.value })}
                      >
                        {SANDBOX_SCENARIOS.map((sc) => (
                          <option key={sc.id} value={sc.id}>
                            {sc.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}

                  <label>
                    Agent Profile
                    <select
                      aria-label="Agent Profile"
                      value={settings.agent}
                      onChange={(e) => {
                        const agent = e.target.value;
                        setSettings((previous) => ({
                          ...previous,
                          agent,
                          ...(agent === "fixture" ? { evaluator: "deterministic", tts: false } : {}),
                        }));
                      }}
                    >
                      <option value="care-support">Care Support (Evaluation)</option>
                      {version.category === "Text" && <option value="fixture">Fixture (Free)</option>}
                    </select>
                  </label>

                  <label>
                    Agent LLM (OpenRouter)
                    <select
                      value={settings.model}
                      disabled={settings.agent === "fixture" || version.purpose === "stt"}
                      onChange={(e) => setSettings({ ...settings, model: e.target.value })}
                    >
                      {MODELS.map((model) => (
                        <option key={model} value={model}>
                          {model}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label>
                    Evaluator
                    <select
                      value={settings.evaluator}
                      disabled={settings.agent === "fixture" || version.purpose === "stt"}
                      onChange={(e) => setSettings({ ...settings, evaluator: e.target.value })}
                    >
                      <option value="deterministic">Deterministic Rules (Free)</option>
                      {MODELS.map((model) => (
                        <option key={model} value={model}>
                          {model}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label>
                    Parallel Conversations (1–5)
                    <input
                      type="number"
                      value={settings.parallel || ""}
                      min={1}
                      max={5}
                      required
                      onChange={(e) => setSettings({ ...settings, parallel: e.target.valueAsNumber })}
                    />
                  </label>

                  <label>
                    Max Output Tokens (32–512)
                    <input
                      type="number"
                      value={settings.output_tokens || ""}
                      min={32}
                      max={512}
                      required
                      onChange={(e) => setSettings({ ...settings, output_tokens: e.target.valueAsNumber })}
                    />
                  </label>

                  <label>
                    TTS Model (OpenRouter)
                    <select
                      aria-label="TTS Model (OpenRouter)"
                      value={settings.tts ? settings.tts_model : ""}
                      disabled={settings.agent === "fixture" || version.purpose === "stt"}
                      onChange={(e) => {
                        const selected = e.target.value;
                        setSettings((previous) => ({
                          ...previous,
                          tts: Boolean(selected),
                          tts_model: selected || previous.tts_model,
                        }));
                      }}
                    >
                      <option value="">Disabled (Off)</option>
                      {TTS_MODELS.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                {settings.execution_mode === "sandbox" && (
                  <div className="studio-banner" style={{ marginTop: 12 }}>
                    Sandbox Mode: isolated per-session PostgreSQL schema/role, fail-closed worker reset, rule-first assertions (LLM Judge cannot override required FAIL), and no silent fallback to legacy runner. <Link href="/scenarios">Inspect Scenarios →</Link>
                  </div>
                )}

                {version.category === "Voice" && (
                  <p className="detail" style={{ marginTop: 12 }}>
                    STT: <code>openai/whisper-1</code> (via OpenRouter) · Metric: CER
                  </p>
                )}

                {version.purpose !== "stt" && (
                  <>
                    <label className="studio-check">
                      <input
                        type="checkbox"
                        checked={settings.compare_response}
                        onChange={(e) => setSettings({ ...settings, compare_response: e.target.checked })}
                      />
                      <span>Compare actual output against Expected Output</span>
                    </label>
                    <label className="studio-check">
                      <input
                        type="checkbox"
                        checked={settings.compare_tools}
                        onChange={(e) => setSettings({ ...settings, compare_tools: e.target.checked })}
                      />
                      <span>Compare executed tools against Expected Tool Calls</span>
                    </label>
                  </>
                )}

                <div className="studio-actions">
                  <button
                    type="button"
                    className="studio-btn primary"
                    disabled={busy || !!estimate}
                    onClick={() => setModalStep("settings")}
                  >
                    Approve Settings &amp; Estimate Cost
                  </button>
                </div>
              </fieldset>
            </section>
          )}

          {estimate && (
            <section className="card panel">
              <h2>Stage 2 · Cost Estimate &amp; Execution Cap</h2>
              <QuoteTable quote={estimate.quote} />
              {!estimate.quote.ready && (
                <div role="status" className="studio-banner error" style={{ marginTop: 12 }}>
                  Some models are unpriced. Update the rate table JSON and re-estimate.
                </div>
              )}

              <div className="studio-fields" style={{ marginTop: 14, maxWidth: 320 }}>
                <label>
                  Execution Cap (USD)
                  <input
                    type="number"
                    min="0"
                    max="10000"
                    step="0.00000001"
                    required
                    disabled={busy || !estimate.quote.ready}
                    value={cap}
                    onChange={(e) => setCap(e.target.value)}
                  />
                </label>
              </div>

              <div className="studio-actions">
                <button
                  type="button"
                  className="studio-btn primary"
                  disabled={busy || !estimate.quote.ready || !cap || Number(cap) < 0}
                  onClick={() => setModalStep("cost")}
                >
                  <Play size={14} /> Approve Cost &amp; Start Evaluation
                </button>
                <button
                  type="button"
                  className="studio-btn"
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      await studio(`runs/${estimate.id}/revoke`, {});
                      setEstimate(undefined);
                      setCap("");
                    })
                  }
                >
                  <RotateCcw size={14} /> Change Settings &amp; Re-estimate
                </button>
              </div>
            </section>
          )}

          {modalStep === "settings" && (
            <div className="studio-modal-backdrop" role="presentation" onClick={() => setModalStep(null)}>
              <div
                className="studio-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="modal-stage1-title"
                onClick={(e) => e.stopPropagation()}
              >
                <h3 id="modal-stage1-title">Approve Settings &amp; Estimate Cost?</h3>
                <p className="detail">
                  Lock these evaluation settings and calculate the cost estimate. No paid calls are executed yet.
                </p>
                <div className="studio-modal-summary">
                  <div className="studio-modal-row">
                    <span>Agent</span>
                    <strong>{settings.agent}</strong>
                  </div>
                  <div className="studio-modal-row">
                    <span>Agent LLM</span>
                    <strong>{settings.model}</strong>
                  </div>
                  <div className="studio-modal-row">
                    <span>Evaluator</span>
                    <strong>{settings.evaluator}</strong>
                  </div>
                  <div className="studio-modal-row">
                    <span>Parallel / Max Tokens</span>
                    <strong>{settings.parallel} / {settings.output_tokens}</strong>
                  </div>
                  <div className="studio-modal-row">
                    <span>TTS</span>
                    <strong>{settings.tts ? settings.tts_model : "Disabled"}</strong>
                  </div>
                </div>
                <div className="studio-modal-actions">
                  <button type="button" className="studio-btn" onClick={() => setModalStep(null)}>
                    No
                  </button>
                  <button type="button" className="studio-btn primary" onClick={confirmApproveSettings}>
                    Yes
                  </button>
                </div>
              </div>
            </div>
          )}

          {modalStep === "cost" && estimate && (
            <div className="studio-modal-backdrop" role="presentation" onClick={() => setModalStep(null)}>
              <div
                className="studio-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="modal-stage2-title"
                onClick={(e) => e.stopPropagation()}
              >
                <h3 id="modal-stage2-title">Start Evaluation with This Cost?</h3>
                <p className="detail">
                  Confirming Yes will immediately queue and execute this evaluation via OpenRouter up to the specified cap.
                </p>
                <div className="studio-modal-summary">
                  <div className="studio-modal-row">
                    <span>Estimated Range</span>
                    <strong>{usd(estimate.quote.low)} – {usd(estimate.quote.high)}</strong>
                  </div>
                  <div className="studio-modal-row">
                    <span>Execution Cap</span>
                    <strong>{usd(cap)}</strong>
                  </div>
                </div>
                <div className="studio-modal-actions">
                  <button type="button" className="studio-btn" onClick={() => setModalStep(null)}>
                    No
                  </button>
                  <button type="button" className="studio-btn primary" onClick={confirmApproveCost}>
                    Yes
                  </button>
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </>
  );
}

export default function ExecuteView({ versionId, runId }: { versionId?: string; runId?: string }) {
  return <div className="content">{runId ? <RunResults runId={runId} /> : <Configure versionId={versionId} />}</div>;
}
