"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { errorText, executionLink, resultLink, studio, versionLink, versionPath, type Version } from "../../datasets/studio-api";

type Quote = {
  id: string; as_of: string | null; ready: boolean; low: string | null; high: string | null;
  llm_high: string | null; assumptions: string;
  items: { component: string; model: string; low: string | null; high: string | null }[];
};
type Settings = {
  agent: string; model: string; evaluator: string; parallel: number; output_tokens: number; tts: boolean;
  compare_response: boolean; compare_tools: boolean;
};
type Estimate = { id: string; quote: Quote };
type Result = {
  conversation_id: string; turn_id?: string; turn_index?: number; recognized_text?: string; response?: string;
  tool_calls?: string[]; expected_response_match?: boolean | null; expected_tools_match?: boolean | null;
  judge_pass?: boolean | null;
  metrics?: { metric: string; raw_value: number | null }[];
};
type Run = {
  id: string; state: string; version_id: string; quote: Quote; config: Settings;
  first_approved_at: string; second_approved_at: string; stop_requested: boolean; reason: string | null;
  trace_id: string | null; actual: string; difference: string | null; cap: string | null; results: Result[];
  usage: { component: string; model: string; actual: number | null; unconfirmed: number | null; unconfirmed_calls: number }[];
};

const models = ["gpt-4o-mini", "gpt-4.1-mini"];
const usd = (amount: string | number | null) => amount === null ? "未算定" : `$${amount}`;
const active = (state: string) => state === "Queued" || state === "Running";
const match = (value: boolean | null | undefined) => value == null ? "—" : value ? "PASS" : "FAIL";
const reasons: Record<string, string> = {
  budget: "予算上限に達する見込みのため、新規呼び出しを停止しました。",
  user: "停止操作を受け付けました。",
  execution_error: "評価処理でエラーが発生しました。",
  preflight_or_worker_error: "公開版の整合性、料金表、または実行環境を確認してください。",
  worker_interrupted: "実行プロセスが中断しました。",
};

function QuoteTable({ quote }: { quote: Quote }) {
  return <>
    <div className="table-wrap"><table><thead><tr>
      <th scope="col">費用項目</th><th scope="col">モデル</th><th scope="col">推定範囲（USD）</th>
    </tr></thead><tbody>{quote.items.map(item => <tr key={item.component}>
      <td>{item.component}</td><td>{item.model}</td><td>{item.high === null ? "未算定" : `${usd(item.low)} ～ ${usd(item.high)}`}</td>
    </tr>)}</tbody></table></div>
    <p>LLM 小計上限 {usd(quote.llm_high)} · 総額 {quote.ready ? `${usd(quote.low)} ～ ${usd(quote.high)}` : "未算定"}</p>
    <p>料金表の基準日 {quote.as_of ? new Date(quote.as_of).toLocaleString("ja-JP", { timeZone: "Asia/Tokyo" }) : "—"}。{quote.assumptions}</p>
  </>;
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
      } catch (error) {
        if (!mounted) return;
        setError(errorText(error));
        timer = setTimeout(poll, 5000);
      }
    }
    void poll();
    return () => { mounted = false; clearTimeout(timer); };
  }, [runId]);

  useEffect(() => {
    if (!versionId) return;
    let mounted = true;
    studio<Version>(`${versionPath(versionId)}/execution`).then(value => {
      if (mounted) setVersion(value);
    }).catch(() => undefined);
    return () => { mounted = false; };
  }, [versionId]);

  if (!run) return <p role={error ? "alert" : "status"}>{error || "読み込み中…"}</p>;
  const done = run.results.filter(result => result.turn_id);
  const progress = version?.summary.turns ?? 0;
  const results = [...done].sort((a, b) => a.conversation_id.localeCompare(b.conversation_id) ||
    (a.turn_index ?? 0) - (b.turn_index ?? 0));

  async function stop() {
    setBusy(true);
    try { await studio(`runs/${runId}/stop`, {}); }
    catch (error) { setError(errorText(error)); setBusy(false); }
  }

  return <>
    <section className="card panel">
      <h2>{version?.name ?? "Dataset"} {version ? `v${version.number}` : ""}</h2>
      <p><Link href={versionLink(run.version_id)}>Dataset Version</Link> · 実行 ID {run.id}</p>
      <p role="status">{run.state} · {done.length}{progress ? ` / ${progress}` : ""} Turns</p>
      {progress > 0 && <progress max={progress} value={done.length} aria-label="評価の進捗" />}
      {run.reason && <p>{reasons[run.reason] ?? run.reason}</p>}
      {error && <p role="alert" className="studio-error">{error}</p>}
      {active(run.state) && !run.stop_requested && <div className="studio-actions">
        <button disabled={busy} onClick={stop}>実行を停止</button>
      </div>}
      <details><summary>実行ログ</summary>
        <ul>
          <li>設定承認 · {run.first_approved_at}</li>
          {run.second_approved_at && <li>費用承認 · {run.second_approved_at}</li>}
          <li>{run.config.agent} · {run.config.model} · {run.config.evaluator} · 並列数 {run.config.parallel}</li>
          <li>状態 · {run.state}</li>
        </ul>
      </details>
    </section>
    <section className="card panel">
      <h2>費用と Trace</h2>
      <QuoteTable quote={run.quote} />
      <p>承認上限 {usd(run.cap)} · 記録済み実績 {usd(run.actual)} · 推定上限との差 {usd(run.difference)}</p>
      {run.usage.length > 0 && <ul>{run.usage.map(item => <li key={item.component}>
        {item.component} · {item.model} · {item.actual === null ? "実績未確定" : usd(item.actual)}
        {item.unconfirmed_calls > 0 && ` · 未確定 ${item.unconfirmed_calls} 件（予約 ${usd(item.unconfirmed)}）`}
      </li>)}</ul>}
      {run.trace_id && <Link href={`/traces/${encodeURIComponent(run.trace_id)}`}>Trace を表示</Link>}
    </section>
    {results.length > 0 && <section className="card panel">
      <h2>Turn の評価結果</h2>
      <div className="table-wrap"><table><thead><tr>{["Conversation", "Turn", "STT", "Agent 応答", "ツール", "期待応答", "期待ツール", "LLM 判定"]
        .map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{results.map(result => <tr key={result.turn_id}>
          <td>{result.conversation_id}</td><td>{result.turn_index}</td><td>{result.recognized_text ?? "—"}</td>
          <td>{result.response || "—"}</td><td>{result.tool_calls?.join(", ") || "—"}</td>
          <td>{match(result.expected_response_match)}</td><td>{match(result.expected_tools_match)}</td><td>{match(result.judge_pass)}</td>
        </tr>)}</tbody></table></div>
      {run.results.filter(result => result.metrics).map(result => <p key={result.conversation_id}>
        {result.conversation_id} · CER {result.metrics?.find(metric => metric.metric === "stt.cer.micro")?.raw_value ?? "—"}
      </p>)}
    </section>}
  </>;
}

function Configure({ versionId }: { versionId?: string }) {
  const [version, setVersion] = useState<Version>();
  const [versions, setVersions] = useState<Version[]>();
  const [settings, setSettings] = useState<Settings>({
    agent: "care-support", model: models[0], evaluator: "deterministic", parallel: 2, output_tokens: 256,
    tts: false, compare_response: true, compare_tools: true,
  });
  const [estimate, setEstimate] = useState<Estimate>();
  const [cap, setCap] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [costConfirmed, setCostConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let mounted = true;
    if (versionId) {
      studio<Version>(`${versionPath(versionId)}/execution`).then(value => {
        if (mounted) setVersion(value);
      }).catch(error => { if (mounted) setError(errorText(error)); });
    } else {
      studio<Version[]>("versions").then(value => {
        if (mounted) setVersions(value.filter(row => row.state === "Published" && row.summary.status === "PASS"));
      }).catch(error => { if (mounted) setError(errorText(error)); });
    }
    return () => { mounted = false; };
  }, [versionId]);

  async function action(callback: () => Promise<void>) {
    setBusy(true); setError("");
    try { await callback(); }
    catch (error) { setError(errorText(error)); }
    finally { setBusy(false); }
  }

  function approveSettings(event: FormEvent) {
    event.preventDefault();
    if (!versionId || !confirmed || estimate || busy) return;
    void action(async () => {
      const result = await studio<Estimate>(`${versionPath(versionId)}/approve-settings`, settings);
      setEstimate(result);
      const high = Number(result.quote.high);
      setCap(result.quote.ready ? (Math.ceil(high * 100_000_000) / 100_000_000).toFixed(8) : "");
    });
  }

  function approveCost(event: FormEvent) {
    event.preventDefault();
    if (!estimate || !costConfirmed || busy) return;
    void action(async () => {
      await studio(`runs/${estimate.id}/approve-cost`, { quote_id: estimate.quote.id, cap });
      window.location.assign(resultLink(estimate.id));
    });
  }

  return <>
    {error && <p role="alert" className="studio-error">{error}</p>}
    {!versionId && <section className="card panel">
      <h2>公開済みの Dataset を選択</h2>
      {versions && (versions.length ? <ul>{versions.map(row => <li key={row.id}>
        <Link href={executionLink(row.id)}>{row.name} · v{row.number} · {row.summary.conversations} Conversation</Link>
      </li>)}</ul> : <p>検証 PASS の公開版がありません。 <Link href="/datasets">Datasets へ</Link></p>)}
    </section>}
    {version && <>
      <section className="card panel">
        <h2><Link href={versionLink(version.id)}>{version.name}</Link> · v{version.number}</h2>
        <p>{version.state} · {version.summary.status} · {version.category} · {version.purpose}</p>
        <p>{version.summary.conversations} Conversation · {version.summary.turns} Turns · {version.summary.duration_ms / 1000} 秒</p>
      </section>
      {version.state === "Published" && version.summary.status === "PASS" && <form className="card panel" onSubmit={approveSettings}>
        <h2>第1承認 · 評価設定</h2>
        <fieldset disabled={busy || !!estimate}>
          <div className="studio-fields">
            <label>Agent<select aria-label="Agent" value={settings.agent} onChange={event => {
              setConfirmed(false);
              const agent = event.target.value;
              setSettings(previous => ({ ...previous, agent,
                ...(agent === "fixture" ? { evaluator: "deterministic", tts: false } : {}) }));
            }}>
              <option value="care-support">Care Support（評価用）</option>
              {version.category === "Text" && <option value="fixture">Fixture（無料）</option>}
            </select></label>
            <label>モデル<select value={settings.model} disabled={settings.agent === "fixture" || version.purpose === "stt"}
              onChange={event => { setConfirmed(false); setSettings({ ...settings, model: event.target.value }); }}>
              {models.map(model => <option key={model}>{model}</option>)}
            </select></label>
            <label>Evaluator<select value={settings.evaluator} disabled={settings.agent === "fixture" || version.purpose === "stt"}
              onChange={event => { setConfirmed(false); setSettings({ ...settings, evaluator: event.target.value }); }}>
              <option value="deterministic">ルール評価</option>{models.map(model => <option key={model}>{model}</option>)}
            </select></label>
            <label>Conversation 並列数<input type="number" value={settings.parallel || ""} min={1} max={5} required
              onChange={event => { setConfirmed(false); setSettings({ ...settings, parallel: event.target.valueAsNumber }); }} /></label>
            <label>出力トークン上限<input type="number" value={settings.output_tokens || ""} min={32} max={512} required
              onChange={event => { setConfirmed(false); setSettings({ ...settings, output_tokens: event.target.valueAsNumber }); }} /></label>
          </div>
          {version.category === "Voice" && <p>STT · whisper-1 · CER</p>}
          {version.purpose !== "stt" && <>
            <label className="studio-check"><input type="checkbox" checked={settings.compare_response}
              onChange={event => { setConfirmed(false); setSettings({ ...settings, compare_response: event.target.checked }); }} />
              期待応答との一致を評価
            </label>
            <label className="studio-check"><input type="checkbox" checked={settings.compare_tools}
              onChange={event => { setConfirmed(false); setSettings({ ...settings, compare_tools: event.target.checked }); }} />
              期待ツールとの一致を評価
            </label>
          </>}
          {version.purpose !== "stt" && settings.agent !== "fixture" && <label className="studio-check">
            <input type="checkbox" checked={settings.tts}
              onChange={event => { setConfirmed(false); setSettings({ ...settings, tts: event.target.checked }); }} /> TTS（tts-1）
          </label>}
          <label className="studio-check"><input type="checkbox" required checked={confirmed}
            onChange={event => setConfirmed(event.target.checked)} />この設定で評価を実行しますか？</label>
          <div className="studio-actions"><button disabled={!confirmed || !!estimate}>設定を承認して見積もる</button></div>
        </fieldset>
      </form>}
      {estimate && <form className="card panel" onSubmit={approveCost}>
        <h2>第2承認 · 費用と実行上限</h2>
        <QuoteTable quote={estimate.quote} />
        {!estimate.quote.ready && <p role="status">未算定の単価があります。料金表更新後に再見積もりしてください。</p>}
        <fieldset disabled={busy || !estimate.quote.ready}>
          <label className="studio-field">実行上限（USD）<input type="number" min="0" max="10000" step="0.00000001"
            required value={cap} onChange={event => { setCap(event.target.value); setCostConfirmed(false); }} /></label>
          <label className="studio-check"><input type="checkbox" required checked={costConfirmed}
            onChange={event => setCostConfirmed(event.target.checked)} />このコストで評価を実行しますか？</label>
          <div className="studio-actions"><button disabled={!costConfirmed}>費用を承認して開始</button></div>
        </fieldset>
        <div className="studio-actions"><button type="button" disabled={busy} onClick={() => action(async () => {
          await studio(`runs/${estimate.id}/revoke`, {});
          setEstimate(undefined); setConfirmed(false); setCostConfirmed(false); setCap("");
        })}>設定を変更・再見積もり</button></div>
      </form>}
    </>}
  </>;
}

export default function ExecuteView({ versionId, runId }: { versionId?: string; runId?: string }) {
  return <div className="content">{runId ? <RunResults runId={runId} /> : <Configure versionId={versionId} />}</div>;
}
