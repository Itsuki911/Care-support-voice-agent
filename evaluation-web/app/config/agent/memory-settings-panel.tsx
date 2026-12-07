"use client";

import { useState, type ReactNode } from "react";
import type { Config, MemoryTypeName } from "./runtime-data";

const MEMORY_LLM_MODELS = [
  "anthropic/claude-haiku-5.5",
  "openai/gpt-6-luna",
  "deepseek/deepseek-v4.1-flash-1017",
  "qwen/qwen3.8-flash",
] as const;

const MEMORY_TYPE_LABELS: { key: MemoryTypeName; label: string }[] = [
  { key: "preference", label: "Preference" },
  { key: "habit", label: "Habit" },
  { key: "profile", label: "Profile" },
  { key: "interest", label: "Interest" },
  { key: "event", label: "Event" },
  { key: "topic", label: "Topic" },
  { key: "fact", label: "Fact" },
];

type Props = {
  settings: Config;
  onSubmit: (form: FormData) => Promise<void>;
  saveBar: ReactNode;
};

export default function MemorySettingsPanel({ settings, onSubmit, saveBar }: Props) {
  const mem = settings.memory;
  const [llmMode, setLlmMode] = useState<"independent" | "inherit">(mem.memory_llm_mode);
  const [backend, setBackend] = useState<"postgres" | "mem0">(mem.memory_backend);

  const resolvedModel = llmMode === "inherit" ? settings.model : mem.llm_model;

  return (
    <section className="card panel agent-panel">
      <div className="panel-heading">
        <h2>Memory Configuration</h2>
        <span className={settings.harness.memory_enabled ? "agent-active" : "agent-badge-muted"}>
          {settings.harness.memory_enabled ? `Enabled · ${backend}` : "Disabled"}
        </span>
      </div>

      <form action={onSubmit} className="agent-live-form">
        <input type="hidden" name="section" value="memory" />

        <div className="agent-subbox">
          <h3>General</h3>
          <div className="agent-field-grid">
            <div className="agent-field">
              <label htmlFor="memory-backend">
                <span className="agent-field-title">
                  Backend <code className="agent-param-key">memory_backend</code>
                </span>
              </label>
              <select
                id="memory-backend"
                name="memory_backend"
                value={backend}
                onChange={(e) => setBackend(e.target.value as "postgres" | "mem0")}
              >
                <option value="postgres">postgres</option>
                <option value="mem0">mem0</option>
              </select>
            </div>

            <div className="agent-field">
              <label htmlFor="memory-freq">
                <span className="agent-field-title">
                  Extraction Frequency <code className="agent-param-key">extraction_frequency</code>
                </span>
              </label>
              <select id="memory-freq" name="extraction_frequency" defaultValue={mem.extraction_frequency}>
                <option value="session_end">session_end</option>
                <option value="every_response">every_response</option>
              </select>
            </div>

            <div className="agent-field">
              <label htmlFor="memory-search-mode">
                <span className="agent-field-title">
                  Search Mode <code className="agent-param-key">search_mode</code>
                </span>
              </label>
              <select id="memory-search-mode" name="search_mode" defaultValue={mem.search_mode}>
                <option value="on_demand">on_demand</option>
                <option value="every_turn">every_turn</option>
              </select>
            </div>
          </div>

          <div className="agent-tool-list">
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_extraction_enabled" defaultChecked={mem.auto_extraction_enabled} />
              <strong>Auto Extraction <code className="agent-param-key">auto_extraction_enabled</code></strong>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_consolidation_enabled" defaultChecked={mem.auto_consolidation_enabled} />
              <strong>Auto Consolidation <code className="agent-param-key">auto_consolidation_enabled</code></strong>
            </label>
          </div>
        </div>

        <div className="agent-subbox">
          <h3>Memory LLM</h3>
          <div className="agent-field-grid">
            <div className="agent-field">
              <label htmlFor="memory-llm-mode">
                <span className="agent-field-title">
                  Model Mode <code className="agent-param-key">memory_llm_mode</code>
                </span>
              </label>
              <select
                id="memory-llm-mode"
                name="memory_llm_mode"
                value={llmMode}
                onChange={(e) => setLlmMode(e.target.value as "independent" | "inherit")}
              >
                <option value="independent">independent</option>
                <option value="inherit">inherit</option>
              </select>
            </div>

            <div className="agent-field">
              <label htmlFor="memory-llm-model">
                <span className="agent-field-title">
                  Model <code className="agent-param-key">llm_model</code>
                </span>
              </label>
              {llmMode === "inherit" ? (
                <>
                  <input id="memory-llm-model" type="text" value={resolvedModel} disabled readOnly />
                  <input type="hidden" name="llm_model" value={mem.llm_model} />
                </>
              ) : (
                <select id="memory-llm-model" name="llm_model" defaultValue={mem.llm_model}>
                  {MEMORY_LLM_MODELS.map((m) => (
                    <option key={m} value={m}>{m}</option>
                  ))}
                  {!(MEMORY_LLM_MODELS as readonly string[]).includes(mem.llm_model) && (
                    <option value={mem.llm_model}>{mem.llm_model}</option>
                  )}
                </select>
              )}
            </div>
          </div>

          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-temp">
                <span className="agent-field-title">Temperature <code className="agent-param-key">temperature</code></span>
              </label>
              <input id="memory-temp" type="number" name="temperature" min="0" max="2" step="0.1" defaultValue={mem.temperature} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-max-tokens">
                <span className="agent-field-title">Max Tokens <code className="agent-param-key">max_tokens</code></span>
              </label>
              <input id="memory-max-tokens" type="number" name="max_tokens" min="64" max="32768" step="1" defaultValue={mem.max_tokens} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-timeout">
                <span className="agent-field-title">Timeout (s) <code className="agent-param-key">timeout_seconds</code></span>
              </label>
              <input id="memory-timeout" type="number" name="timeout_seconds" min="1" max="300" step="1" defaultValue={mem.timeout_seconds} required />
            </div>
          </div>

          <div className="agent-field">
            <label htmlFor="memory-custom-inst">
              <span className="agent-field-title">
                Custom Instructions <code className="agent-param-key">custom_instructions</code>
              </span>
            </label>
            <textarea
              id="memory-custom-inst"
              name="custom_instructions"
              rows={3}
              maxLength={20000}
              defaultValue={mem.custom_instructions}
              placeholder="Optional extraction instructions"
            />
          </div>
        </div>

        <div className="agent-subbox">
          <h3>Retrieval</h3>
          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-top-k">
                <span className="agent-field-title">Top K <code className="agent-param-key">top_k</code></span>
              </label>
              <input id="memory-top-k" type="number" name="top_k" min="1" max="50" step="1" defaultValue={mem.top_k} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-threshold">
                <span className="agent-field-title">Threshold <code className="agent-param-key">threshold</code></span>
              </label>
              <input id="memory-threshold" type="number" name="threshold" min="0" max="1" step="0.05" defaultValue={mem.threshold} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-search-timeout">
                <span className="agent-field-title">Search Timeout (s) <code className="agent-param-key">search_timeout_seconds</code></span>
              </label>
              <input id="memory-search-timeout" type="number" name="search_timeout_seconds" min="0.5" max="60" step="0.5" defaultValue={mem.search_timeout_seconds} required />
            </div>
          </div>
          <div className="agent-field">
            <label htmlFor="memory-meta-filter">
              <span className="agent-field-title">
                Metadata Filter (JSON) <code className="agent-param-key">metadata_filter</code>
              </span>
            </label>
            <input
              id="memory-meta-filter"
              type="text"
              name="metadata_filter"
              defaultValue={mem.metadata_filter ? JSON.stringify(mem.metadata_filter) : ""}
              placeholder='{"memory_type": "preference"}'
            />
          </div>
        </div>

        <div className="agent-subbox">
          <h3>Embedding</h3>
          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-emb-model">
                <span className="agent-field-title">Model <code className="agent-param-key">embedding_model</code></span>
              </label>
              <input id="memory-emb-model" type="text" value={`${mem.embedding_provider} / ${mem.embedding_model}`} disabled readOnly />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-emb-dim">
                <span className="agent-field-title">Dimensions <code className="agent-param-key">embedding_dimension</code></span>
              </label>
              <input id="memory-emb-dim" type="number" value={mem.embedding_dimension} disabled readOnly />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-emb-timeout">
                <span className="agent-field-title">Timeout (s) <code className="agent-param-key">embedding_timeout</code></span>
              </label>
              <input id="memory-emb-timeout" type="number" name="embedding_timeout" min="1" max="120" step="1" defaultValue={mem.embedding_timeout} required />
            </div>
          </div>
        </div>

        <div className="agent-subbox">
          <h3>Extraction</h3>
          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-min-imp">
                <span className="agent-field-title">Min Importance <code className="agent-param-key">min_importance</code></span>
              </label>
              <input id="memory-min-imp" type="number" name="min_importance" min="0" max="1" step="0.05" defaultValue={mem.min_importance} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-min-conf">
                <span className="agent-field-title">Min Confidence <code className="agent-param-key">min_confidence</code></span>
              </label>
              <input id="memory-min-conf" type="number" name="min_confidence" min="0" max="1" step="0.05" defaultValue={mem.min_confidence} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-max-ext">
                <span className="agent-field-title">Max Per Extraction <code className="agent-param-key">max_memories_per_extraction</code></span>
              </label>
              <input id="memory-max-ext" type="number" name="max_memories_per_extraction" min="1" max="50" step="1" defaultValue={mem.max_memories_per_extraction} required />
            </div>
          </div>

          <div className="agent-chip-row">
            {MEMORY_TYPE_LABELS.map(({ key, label }) => (
              <label key={key} className="agent-chip-check">
                <input
                  type="checkbox"
                  name="allowed_memory_types"
                  value={key}
                  defaultChecked={mem.allowed_memory_types.includes(key)}
                />
                {label}
              </label>
            ))}
          </div>

          <div className="agent-tool-list">
            <label className="agent-toggle-card">
              <input type="checkbox" name="infer" defaultChecked={mem.infer} />
              <strong>LLM Inference <code className="agent-param-key">infer</code></strong>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="user_messages_only" defaultChecked={mem.user_messages_only} />
              <strong>User Messages Only <code className="agent-param-key">user_messages_only</code></strong>
            </label>
          </div>
        </div>

        <div className="agent-subbox">
          <h3>Consolidation</h3>
          <div className="agent-field" style={{ maxWidth: "280px" }}>
            <label htmlFor="memory-dedup-th">
              <span className="agent-field-title">Deduplication Threshold <code className="agent-param-key">deduplication_threshold</code></span>
            </label>
            <input id="memory-dedup-th" type="number" name="deduplication_threshold" min="0" max="1" step="0.01" defaultValue={mem.deduplication_threshold} required />
          </div>
          <div className="agent-tool-list">
            <label className="agent-toggle-card">
              <input type="checkbox" name="deduplication_enabled" defaultChecked={mem.deduplication_enabled} />
              <strong>Deduplication <code className="agent-param-key">deduplication_enabled</code></strong>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="contradiction_detection" defaultChecked={mem.contradiction_detection} />
              <strong>Contradiction Detection <code className="agent-param-key">contradiction_detection</code></strong>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_update_enabled" defaultChecked={mem.auto_update_enabled} />
              <strong>Auto Update <code className="agent-param-key">auto_update_enabled</code></strong>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_delete_enabled" defaultChecked={mem.auto_delete_enabled} />
              <strong>Auto Delete <code className="agent-param-key">auto_delete_enabled</code></strong>
            </label>
          </div>
        </div>

        <div className="agent-subbox">
          <h3>Lifecycle</h3>
          <div className="agent-field-grid">
            <div className="agent-field">
              <label htmlFor="memory-ttl">
                <span className="agent-field-title">Default TTL (days) <code className="agent-param-key">default_ttl_days</code></span>
              </label>
              <input id="memory-ttl" type="number" name="default_ttl_days" min="1" max="3650" defaultValue={mem.default_ttl_days ?? ""} placeholder="No expiration" />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-max-user">
                <span className="agent-field-title">Max Per User <code className="agent-param-key">max_memories_per_user</code></span>
              </label>
              <input id="memory-max-user" type="number" name="max_memories_per_user" min="1" max="100000" defaultValue={mem.max_memories_per_user ?? ""} placeholder="Unlimited" />
            </div>
          </div>
          <div className="agent-tool-list">
            <label className="agent-toggle-card">
              <input type="checkbox" name="exclude_expired_memories" defaultChecked={mem.exclude_expired_memories} />
              <strong>Exclude Expired Memories <code className="agent-param-key">exclude_expired_memories</code></strong>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" checked disabled readOnly />
              <strong>PostgreSQL Audit History <code className="agent-param-key">audit_history_enabled</code></strong>
            </label>
          </div>
        </div>

        {saveBar}
      </form>
    </section>
  );
}
