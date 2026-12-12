"use client";

import { useState } from "react";
import {
  AlertCircle,
  BookOpen,
  Bot,
  Brain,
  CheckCircle2,
  ChevronDown,
  Cpu,
  FileText,
  Mic,
  Save,
  SlidersHorizontal,
  Wrench,
} from "lucide-react";
import { saveSettings } from "./actions";
import MemorySettingsPanel from "./memory-settings-panel";
import type { Config, MemoryOverview, ModelComparison } from "./runtime-data";

const modelOptions: { id: string; label: string }[] = [
  { id: "anthropic/claude-haiku-5.5", label: "anthropic/claude-haiku-5.5" },
  { id: "openai/gpt-6-luna", label: "openai/gpt-6-luna" },
  { id: "deepseek/deepseek-v4.1-flash-1017", label: "deepseek/deepseek-v4.1-flash-1017" },
  { id: "qwen/qwen3.8-flash", label: "qwen/qwen3.8-flash" },
];

const reasoningOptions: { value: string; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "none", label: "None" },
  { value: "minimal", label: "Minimal" },
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "xhigh", label: "Extra High" },
];

type ToolMeta = {
  name: string;
  label: string;
  requiresApproval?: boolean;
};

const toolGroups: { title: string; badge: string; items: ToolMeta[] }[] = [
  {
    title: "MCP Servers",
    badge: "Approval Required",
    items: [
      { name: "calendar_mcp", label: "Google Calendar", requiresApproval: true },
    ],
  },
  {
    title: "External Integrations",
    badge: "Approval Required",
    items: [
      { name: "search_emails", label: "Search Emails", requiresApproval: true },
      { name: "read_email", label: "Read Email", requiresApproval: true },
      { name: "send_email", label: "Send Email", requiresApproval: true },
      { name: "search_web", label: "Web Search", requiresApproval: true },
    ],
  },
  {
    title: "Memory & Knowledge Base",
    badge: "Auto-run",
    items: [
      { name: "search_memories", label: "Search Memories" },
      { name: "list_recent_memories", label: "List Recent Memories" },
      { name: "save_memory", label: "Save Memory" },
      { name: "search_documents", label: "Search Documents (RAG)" },
    ],
  },
  {
    title: "Secretary Mode Tools",
    badge: "Secretary",
    items: [
      { name: "get_schedule", label: "Get Schedule" },
      { name: "get_tasks", label: "Get Tasks" },
    ],
  },
];

const allToolNames = toolGroups.flatMap((g) => g.items.map((item) => item.name));

type Memory = MemoryOverview | null;
type Props = { settings: Config; comparisons: ModelComparison[] | null; memory: Memory };

const sectionDefs = [
  { id: "LLM", label: "Model", icon: Cpu },
  { id: "Prompt", label: "Prompt", icon: FileText },
  { id: "Tools", label: "Tools", icon: Wrench },
  { id: "RAG", label: "RAG", icon: BookOpen },
  { id: "Memory", label: "Memory", icon: Brain },
  { id: "Harness", label: "Harness & Voice", icon: SlidersHorizontal },
] as const;

type SectionId = (typeof sectionDefs)[number]["id"];

export default function AgentSettings({ settings, comparisons, memory }: Props) {
  const [section, setSection] = useState<SectionId>("LLM");
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [pending, setPending] = useState(false);
  const [promptDraft, setPromptDraft] = useState(settings.prompt);

  const enabledToolCount = allToolNames.filter((name) => !settings.disabled_tools.includes(name)).length;
  const voiceConfigured = Boolean(
    settings.harness.stt_model && settings.harness.tts_model && settings.harness.tts_voice,
  );
  const totalMemories = memory
    ? Object.values(memory.counts).reduce((sum, count) => sum + count, 0)
    : null;

  async function submit(form: FormData) {
    setFeedback(null);
    setPending(true);
    try {
      await saveSettings(form);
      setFeedback({
        kind: "success",
        text: "Settings saved. Changes take effect on the next session.",
      });
    } catch {
      setFeedback({
        kind: "error",
        text: "Failed to save settings. Check input ranges, JSON syntax, and server status.",
      });
    } finally {
      setPending(false);
    }
  }

  const saveBar = (
    <div className="agent-form-footer">
      <button className="agent-button agent-primary agent-save-btn" type="submit" disabled={pending}>
        <Save size={15} />
        {pending ? "Saving…" : "Save Changes"}
      </button>
    </div>
  );

  return (
    <main className="agent-main">
      <header className="agent-header">
        <div className="heading">
          <div className="home">
            <Bot size={24} />
          </div>
          <div>
            <h1>Agent Settings</h1>
          </div>
        </div>
        <div className="environment">
          <strong>Live Config</strong>
          <span>Applied on next session</span>
        </div>
      </header>

      <div className="content">
        <section className="metrics metrics-frameless agent-kpi-grid" aria-label="Configuration Overview">
          <button
            type="button"
            className="metric-plain agent-kpi-btn"
            aria-current={section === "LLM" ? "true" : undefined}
            onClick={() => { setSection("LLM"); setFeedback(null); }}
          >
            <h2>Model</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{settings.model.split("/")[1] || settings.model}</div>
            </div>
          </button>

          <button
            type="button"
            className="metric-plain agent-kpi-btn"
            aria-current={section === "Tools" ? "true" : undefined}
            onClick={() => { setSection("Tools"); setFeedback(null); }}
          >
            <h2>Tools</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{enabledToolCount} / {allToolNames.length}</div>
            </div>
          </button>

          <button
            type="button"
            className="metric-plain agent-kpi-btn"
            aria-current={section === "RAG" ? "true" : undefined}
            onClick={() => { setSection("RAG"); setFeedback(null); }}
          >
            <h2>RAG</h2>
            <div className="metric-plain-row">
              <div className="metric-value">{settings.harness.rag_enabled ? "Enabled" : "Disabled"}</div>
            </div>
          </button>

          <button
            type="button"
            className="metric-plain agent-kpi-btn"
            aria-current={section === "Memory" ? "true" : undefined}
            onClick={() => { setSection("Memory"); setFeedback(null); }}
          >
            <h2>Memory</h2>
            <div className="metric-plain-row">
              <div className="metric-value">
                {totalMemories == null
                  ? (settings.harness.memory_enabled ? "Enabled" : "Disabled")
                  : totalMemories.toLocaleString("en-US")}
              </div>
            </div>
          </button>
        </section>

        <div className="toolbar agent-toolbar">
          <nav className="tabs agent-pill-tabs" aria-label="Settings Sections">
            {sectionDefs.map(({ id, label, icon: Icon }) => (
              <button
                type="button"
                key={id}
                aria-pressed={section === id}
                onClick={() => {
                  setSection(id);
                  setFeedback(null);
                }}
              >
                <Icon size={15} />
                {label}
              </button>
            ))}
          </nav>
        </div>

        {feedback && (
          <div
            role="status"
            className={`agent-feedback-banner ${feedback.kind === "success" ? "is-success" : "is-error"}`}
          >
            {feedback.kind === "success" ? <CheckCircle2 size={17} /> : <AlertCircle size={17} />}
            <span>{feedback.text}</span>
          </div>
        )}

        <div className={section === "LLM" || section === "Memory" ? "agent-two-col" : "agent-single-col"}>
          <div className="agent-stack">
            {section === "LLM" && (
              <section className="card panel agent-panel">
                <div className="panel-heading">
                  <h2>Model Configuration</h2>
                  <span className="agent-badge-neutral">OpenRouter</span>
                </div>

                <form action={submit} className="agent-live-form">
                  <input type="hidden" name="section" value="model" />

                  <div className="agent-field">
                    <label htmlFor="llm-model">
                      <span className="agent-field-title">
                        Model <code className="agent-param-key">model</code>
                      </span>
                    </label>
                    <select id="llm-model" name="model" defaultValue={settings.model}>
                      {!modelOptions.some((m) => m.id === settings.model) && (
                        <option value={settings.model} disabled>
                          {settings.model}
                        </option>
                      )}
                      {modelOptions.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="agent-field-grid">
                    <div className="agent-field">
                      <label htmlFor="llm-temperature">
                        <span className="agent-field-title">
                          Temperature <code className="agent-param-key">temperature</code>
                        </span>
                      </label>
                      <input
                        id="llm-temperature"
                        type="number"
                        name="temperature"
                        min="0"
                        max="2"
                        step="0.01"
                        defaultValue={settings.llm.temperature ?? ""}
                        placeholder="Auto"
                      />
                    </div>

                    <div className="agent-field">
                      <label htmlFor="llm-max-tokens">
                        <span className="agent-field-title">
                          Max Output Tokens <code className="agent-param-key">max_tokens</code>
                        </span>
                      </label>
                      <input
                        id="llm-max-tokens"
                        type="number"
                        name="max_tokens"
                        min="1"
                        max="32768"
                        defaultValue={settings.llm.max_tokens ?? ""}
                        placeholder="Auto"
                      />
                    </div>
                  </div>

                  <div className="agent-field">
                    <label htmlFor="llm-reasoning">
                      <span className="agent-field-title">
                        Reasoning Effort <code className="agent-param-key">reasoning_effort</code>
                      </span>
                    </label>
                    <select
                      id="llm-reasoning"
                      name="reasoning_effort"
                      defaultValue={settings.llm.reasoning_effort}
                    >
                      {reasoningOptions.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <label className="agent-toggle-card">
                    <input
                      type="checkbox"
                      name="prompt_caching"
                      defaultChecked={settings.llm.prompt_caching}
                    />
                    <strong>
                      Prompt Caching <code className="agent-param-key">prompt_caching</code>
                    </strong>
                  </label>

                  {saveBar}
                </form>
              </section>
            )}

            {section === "Prompt" && (
              <section className="card panel agent-panel">
                <div className="panel-heading">
                  <h2>System Prompt</h2>
                  <span className="agent-badge-neutral">
                    {promptDraft.length.toLocaleString("en-US")} chars · {promptDraft.split(/\r?\n/).length} lines
                  </span>
                </div>

                <form action={submit} className="agent-live-form">
                  <input type="hidden" name="section" value="prompt" />
                  <div className="agent-field">
                    <label htmlFor="system-prompt-editor">
                      <span className="agent-field-title">
                        Instructions <code className="agent-param-key">system_prompt</code>
                      </span>
                    </label>
                    <textarea
                      id="system-prompt-editor"
                      name="prompt"
                      required
                      maxLength={100000}
                      rows={20}
                      className="agent-prompt-textarea"
                      value={promptDraft}
                      onChange={(e) => setPromptDraft(e.target.value)}
                    />
                  </div>
                  {saveBar}
                </form>
              </section>
            )}

            {section === "Tools" && (
              <section className="card panel agent-panel">
                <div className="panel-heading">
                  <h2>Tools</h2>
                  <span className="agent-badge-neutral">{enabledToolCount} / {allToolNames.length} enabled</span>
                </div>

                <form action={submit} className="agent-live-form">
                  <input type="hidden" name="section" value="tools" />
                  <div className="agent-tool-groups">
                    {toolGroups.map((group) => (
                      <div key={group.title} className="agent-tool-group">
                        <div className="agent-tool-group-head">
                          <h3>{group.title}</h3>
                          <span className="agent-badge-subtle">{group.badge}</span>
                        </div>
                        <div className="agent-tool-list">
                          {group.items.map((tool) => (
                            <label className="agent-toggle-card" key={tool.name}>
                              <input
                                type="checkbox"
                                name="enabled"
                                value={tool.name}
                                defaultChecked={!settings.disabled_tools.includes(tool.name)}
                              />
                              <strong>
                                {tool.label}
                                <code className="agent-param-key">{tool.name}</code>
                                {tool.requiresApproval && (
                                  <span className="agent-badge-warn">Approval</span>
                                )}
                              </strong>
                            </label>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                  {saveBar}
                </form>
              </section>
            )}

            {section === "RAG" && (
              <section className="card panel agent-panel">
                <div className="panel-heading">
                  <h2>RAG Configuration</h2>
                  <span className={settings.harness.rag_enabled ? "agent-active" : "agent-badge-muted"}>
                    {settings.harness.rag_enabled ? "Enabled" : "Disabled"}
                  </span>
                </div>

                <form action={submit} className="agent-live-form">
                  <input type="hidden" name="section" value="rag" />

                  <div className="agent-field">
                    <label htmlFor="rag-embedding-model">
                      <span className="agent-field-title">
                        Embedding Model <code className="agent-param-key">embedding_model</code>
                      </span>
                    </label>
                    <input
                      id="rag-embedding-model"
                      name="embedding_model"
                      maxLength={150}
                      defaultValue={settings.rag.embedding_model}
                      required
                    />
                  </div>

                  <div className="agent-field-grid">
                    <div className="agent-field">
                      <label htmlFor="rag-top-k">
                        <span className="agent-field-title">
                          Top K <code className="agent-param-key">top_k</code>
                        </span>
                      </label>
                      <input
                        id="rag-top-k"
                        name="top_k"
                        type="number"
                        min="1"
                        max="50"
                        defaultValue={settings.rag.top_k}
                        required
                      />
                    </div>

                    <div className="agent-field">
                      <label htmlFor="rag-threshold">
                        <span className="agent-field-title">
                          Similarity Threshold <code className="agent-param-key">similarity_threshold</code>
                        </span>
                      </label>
                      <input
                        id="rag-threshold"
                        name="similarity_threshold"
                        type="number"
                        min="0"
                        max="1"
                        step="0.01"
                        defaultValue={settings.rag.similarity_threshold}
                        required
                      />
                    </div>
                  </div>

                  <div className="agent-field-grid">
                    <div className="agent-field">
                      <label htmlFor="rag-chunk-size">
                        <span className="agent-field-title">
                          Chunk Size <code className="agent-param-key">chunk_size</code>
                        </span>
                      </label>
                      <input
                        id="rag-chunk-size"
                        name="chunk_size"
                        type="number"
                        min="100"
                        max="4000"
                        defaultValue={settings.rag.chunk_size}
                        required
                      />
                    </div>

                    <div className="agent-field">
                      <label htmlFor="rag-chunk-overlap">
                        <span className="agent-field-title">
                          Chunk Overlap <code className="agent-param-key">chunk_overlap</code>
                        </span>
                      </label>
                      <input
                        id="rag-chunk-overlap"
                        name="chunk_overlap"
                        type="number"
                        min="0"
                        max="2000"
                        defaultValue={settings.rag.chunk_overlap}
                        required
                      />
                    </div>
                  </div>

                  <details className="agent-advanced-box">
                    <summary>
                      <ChevronDown size={15} />
                      Advanced Options
                    </summary>
                    <div className="agent-field">
                      <label htmlFor="rag-metadata-filter">
                        <span className="agent-field-title">
                          Metadata Filter (JSON) <code className="agent-param-key">metadata_filter</code>
                        </span>
                      </label>
                      <textarea
                        id="rag-metadata-filter"
                        name="metadata_filter"
                        rows={3}
                        defaultValue={
                          settings.rag.metadata_filter == null
                            ? ""
                            : JSON.stringify(settings.rag.metadata_filter, null, 2)
                        }
                        placeholder='{"category": "example"}'
                      />
                    </div>
                    <div className="agent-field-grid">
                      <div className="agent-field">
                        <label htmlFor="rag-rerank">
                          <span className="agent-field-title">
                            Rerank Top N <code className="agent-param-key">rerank_top_n</code>
                          </span>
                        </label>
                        <input
                          id="rag-rerank"
                          name="rerank_top_n"
                          type="number"
                          min="1"
                          max="1000"
                          defaultValue={settings.rag.rerank_top_n ?? 5}
                        />
                      </div>
                      <div className="agent-field">
                        <label htmlFor="rag-iterations">
                          <span className="agent-field-title">
                            Max Iterations <code className="agent-param-key">max_iterations</code>
                          </span>
                        </label>
                        <input
                          id="rag-iterations"
                          name="max_iterations"
                          type="number"
                          min="1"
                          max="1000"
                          defaultValue={settings.rag.max_iterations ?? 5}
                        />
                      </div>
                      <div className="agent-field">
                        <label htmlFor="rag-steps">
                          <span className="agent-field-title">
                            Max Steps <code className="agent-param-key">max_steps</code>
                          </span>
                        </label>
                        <input
                          id="rag-steps"
                          name="max_steps"
                          type="number"
                          min="1"
                          max="1000"
                          defaultValue={settings.rag.max_steps ?? 10}
                        />
                      </div>
                      <div className="agent-field">
                        <label htmlFor="rag-exec-time">
                          <span className="agent-field-title">
                            Max Execution Time (s) <code className="agent-param-key">max_execution_time</code>
                          </span>
                        </label>
                        <input
                          id="rag-exec-time"
                          name="max_execution_time"
                          type="number"
                          min="1"
                          max="86400"
                          defaultValue={settings.rag.max_execution_time ?? 30}
                        />
                      </div>
                    </div>
                    <div className="agent-field">
                      <label htmlFor="rag-early-stop">
                        <span className="agent-field-title">
                          Early Stopping Method <code className="agent-param-key">early_stopping_method</code>
                        </span>
                      </label>
                      <select
                        id="rag-early-stop"
                        name="early_stopping_method"
                        defaultValue={settings.rag.early_stopping_method ?? "force"}
                      >
                        <option value="">Unset</option>
                        <option value="force">force</option>
                        <option value="generate">generate</option>
                      </select>
                    </div>
                  </details>

                  {saveBar}
                </form>
              </section>
            )}

            {section === "Memory" && (
              <MemorySettingsPanel settings={settings} onSubmit={submit} saveBar={saveBar} />
            )}

            {section === "Harness" && (
              <section className="card panel agent-panel">
                <div className="panel-heading">
                  <h2>Harness &amp; Voice</h2>
                  <span className="agent-badge-neutral">
                    {voiceConfigured ? "Voice + Text" : "Text Only"}
                  </span>
                </div>

                <form action={submit} className="agent-live-form">
                  <input type="hidden" name="section" value="harness" />

                  <div className="agent-tool-list">
                    <label className="agent-toggle-card">
                      <input
                        type="checkbox"
                        name="memory_enabled"
                        defaultChecked={settings.harness.memory_enabled}
                      />
                      <strong>
                        Enable Long-term Memory <code className="agent-param-key">memory_enabled</code>
                      </strong>
                    </label>

                    <label className="agent-toggle-card">
                      <input
                        type="checkbox"
                        name="rag_enabled"
                        defaultChecked={settings.harness.rag_enabled}
                      />
                      <strong>
                        Enable RAG <code className="agent-param-key">rag_enabled</code>
                      </strong>
                    </label>
                  </div>

                  <div className="agent-field">
                    <label htmlFor="harness-recent-limit">
                      <span className="agent-field-title">
                        Recent Memory Limit <code className="agent-param-key">memory_prompt_recent_limit</code>
                      </span>
                    </label>
                    <input
                      id="harness-recent-limit"
                      type="number"
                      name="memory_prompt_recent_limit"
                      min="1"
                      max="5"
                      defaultValue={settings.harness.memory_prompt_recent_limit}
                      required
                    />
                  </div>

                  <div className="agent-subbox">
                    <h3>
                      <Mic size={15} /> Voice Models (STT / TTS)
                    </h3>
                    <div className="agent-field-grid agent-field-grid-3">
                      <div className="agent-field">
                        <label htmlFor="harness-stt">
                          <span className="agent-field-title">
                            STT Model <code className="agent-param-key">stt_model</code>
                          </span>
                        </label>
                        <input
                          id="harness-stt"
                          name="stt_model"
                          maxLength={150}
                          defaultValue={settings.harness.stt_model}
                          placeholder="deepgram/nova-3"
                        />
                      </div>
                      <div className="agent-field">
                        <label htmlFor="harness-tts">
                          <span className="agent-field-title">
                            TTS Model <code className="agent-param-key">tts_model</code>
                          </span>
                        </label>
                        <input
                          id="harness-tts"
                          name="tts_model"
                          maxLength={150}
                          defaultValue={settings.harness.tts_model}
                          placeholder="cartesia/sonic-3"
                        />
                      </div>
                      <div className="agent-field">
                        <label htmlFor="harness-voice">
                          <span className="agent-field-title">
                            Voice ID <code className="agent-param-key">tts_voice</code>
                          </span>
                        </label>
                        <input
                          id="harness-voice"
                          name="tts_voice"
                          maxLength={150}
                          defaultValue={settings.harness.tts_voice}
                          placeholder="2b568345-1d48-4047-b25f-7baccf842eb0"
                        />
                        <span className="agent-field-hint">
                          Cartesia Sonic 3 JA: <code>2b568345-1d48-4047-b25f-7baccf842eb0</code> (Woman) / <code>e8a863c6-22c7-4671-86ca-91cacffc038d</code> (Man)
                        </span>
                      </div>
                    </div>
                  </div>

                  {saveBar}
                </form>
              </section>
            )}
          </div>

          {(section === "LLM" || section === "Memory") && (
            <div className="agent-side-stack">
              {section === "LLM" && (
                <section className="card panel agent-panel">
                  <div className="panel-heading">
                    <h2>Model Benchmarks</h2>
                    <span className="agent-badge-subtle">Langfuse · 365d</span>
                  </div>
                  {comparisons ? (
                    <div className="table-wrap agent-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th scope="col">Model</th>
                            <th scope="col">Runs</th>
                            <th scope="col">Score</th>
                            <th scope="col">Avg Latency</th>
                            <th scope="col">Output Cost</th>
                          </tr>
                        </thead>
                        <tbody>
                          {comparisons.map((row) => {
                            const isCurrent = row.model === settings.model;
                            return (
                              <tr key={row.model} className={isCurrent ? "agent-row-active" : undefined}>
                                <td>
                                  <span className="agent-model-cell">
                                    {row.model.split("/")[1] || row.model}
                                    {isCurrent && <span className="agent-active">Active</span>}
                                  </span>
                                </td>
                                <td>{row.count}</td>
                                <td>{row.score?.toFixed(2) ?? "N/A"}</td>
                                <td>{row.latency == null ? "N/A" : `${row.latency.toFixed(2)} s`}</td>
                                <td>{row.cost == null ? "N/A" : `$${row.cost.toFixed(5)}`}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="agent-empty-note">Benchmark data unavailable.</p>
                  )}
                </section>
              )}

              {section === "Memory" && (
                <section className="card panel agent-panel">
                  <div className="panel-heading">
                    <h2>PostgreSQL Memory</h2>
                    <span className={memory ? "agent-active" : "agent-badge-muted"}>
                      {memory ? "Connected" : "Disconnected"}
                    </span>
                  </div>
                  {memory ? (
                    <>
                      <div className="table-wrap agent-table-wrap">
                        <table>
                          <thead>
                            <tr>
                              <th scope="col">Table</th>
                              <th scope="col" className="agent-num-col">Rows</th>
                            </tr>
                          </thead>
                          <tbody>
                            {Object.entries(memory.counts).map(([name, count]) => (
                              <tr key={name}>
                                <td><code>{name}</code></td>
                                <td className="agent-num-col">{count.toLocaleString("en-US")}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {memory.type_counts && Object.keys(memory.type_counts).length > 0 && (
                        <>
                          <h3 className="agent-subheading">
                            By Type ({memory.active_backend ?? settings.memory.memory_backend})
                          </h3>
                          <div className="table-wrap agent-table-wrap">
                            <table>
                              <thead>
                                <tr>
                                  <th scope="col">Type</th>
                                  <th scope="col" className="agent-num-col">Count</th>
                                </tr>
                              </thead>
                              <tbody>
                                {Object.entries(memory.type_counts).map(([mtype, cnt]) => (
                                  <tr key={mtype}>
                                    <td><code>{mtype}</code></td>
                                    <td className="agent-num-col">{cnt.toLocaleString("en-US")}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </>
                      )}
                      <h3 className="agent-subheading">Recent Activity</h3>
                      {memory.history.length ? (
                        <ul className="agent-memory-history">
                          {memory.history.map((item, i) => (
                            <li key={i}>
                              <span className="agent-badge-subtle">{item.action}</span>
                              {item.backend && <span className="agent-badge-muted">{item.backend}</span>}
                              <time>
                                {new Intl.DateTimeFormat("en-US", {
                                  dateStyle: "short",
                                  timeStyle: "short",
                                  timeZone: "Asia/Tokyo",
                                }).format(new Date(item.created_at))}{" "}
                                JST
                              </time>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="agent-empty-note">No activity yet.</p>
                      )}
                    </>
                  ) : (
                    <p className="agent-empty-note">PostgreSQL memory status unavailable.</p>
                  )}
                </section>
              )}
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
