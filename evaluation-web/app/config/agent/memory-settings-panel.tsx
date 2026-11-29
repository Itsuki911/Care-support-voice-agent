"use client";

import { useState, type ReactNode } from "react";
import { Info, ShieldCheck } from "lucide-react";
import type { Config, MemoryTypeName } from "./runtime-data";

const MEMORY_LLM_MODELS = [
  "anthropic/claude-haiku-5.5",
  "openai/gpt-6-luna",
  "deepseek/deepseek-v4.1-flash-1017",
  "qwen/qwen3.8-flash",
] as const;

const MEMORY_TYPE_LABELS: { key: MemoryTypeName; label: string }[] = [
  { key: "preference", label: "preference（好み）" },
  { key: "habit", label: "habit（習慣）" },
  { key: "profile", label: "profile（基本情報）" },
  { key: "interest", label: "interest（関心）" },
  { key: "event", label: "event（出来事）" },
  { key: "topic", label: "topic（話題）" },
  { key: "fact", label: "fact（事実）" },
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
        <h2>長期メモリ設定（Legacy PostgreSQL / Mem0 OSS）</h2>
        <span className={settings.harness.memory_enabled ? "agent-active" : "agent-badge-muted"}>
          {settings.harness.memory_enabled ? `有効 · ${backend}` : "ハーネスで無効化中"}
        </span>
      </div>
      <p className="agent-panel-lead">
        記憶バックエンド（Legacy / Mem0 OSS）、Memory LLM、検索、Embedding、抽出、統合、ライフサイクルを管理します（Reranker は非採用）。
        全体の ON/OFF（<code>memory_enabled</code>）および開始時注入件数（<code>memory_prompt_recent_limit={settings.harness.memory_prompt_recent_limit}</code>）は「ハーネス・音声」タブが単一ソースです。
      </p>

      <form action={onSubmit} className="agent-live-form">
        <input type="hidden" name="section" value="memory" />

        {/* 7.1 基本設定 */}
        <div className="agent-subbox">
          <h3>1. 基本設定</h3>
          <div className="agent-field-grid">
            <div className="agent-field">
              <label htmlFor="memory-backend">
                <span className="agent-field-title">
                  記憶バックエンド <code className="agent-param-key">memory_backend</code>
                </span>
                <span className="agent-field-help">
                  <code>postgres</code>（既存独自実装）と <code>mem0</code>（Mem0 OSS + pgvector）を切替
                </span>
              </label>
              <select
                id="memory-backend"
                name="memory_backend"
                value={backend}
                onChange={(e) => setBackend(e.target.value as "postgres" | "mem0")}
              >
                <option value="postgres">postgres（Legacy 独自実装）</option>
                <option value="mem0">mem0（Mem0 OSS + pgvector）</option>
              </select>
            </div>

            <div className="agent-field">
              <label htmlFor="memory-freq">
                <span className="agent-field-title">
                  抽出タイミング <code className="agent-param-key">extraction_frequency</code>
                </span>
                <span className="agent-field-help">会話終了時（推奨・低コスト）または各回答後</span>
              </label>
              <select id="memory-freq" name="extraction_frequency" defaultValue={mem.extraction_frequency}>
                <option value="session_end">session_end（会話終了ボタン時）</option>
                <option value="every_response">every_response（各回答ごとに裏で抽出）</option>
              </select>
            </div>

            <div className="agent-field">
              <label htmlFor="memory-search-mode">
                <span className="agent-field-title">
                  検索モード <code className="agent-param-key">search_mode</code>
                </span>
                <span className="agent-field-help">通常は明示要求時のみ検索（on_demand）</span>
              </label>
              <select id="memory-search-mode" name="search_mode" defaultValue={mem.search_mode}>
                <option value="on_demand">on_demand（明示要求時のみ・既定）</option>
                <option value="every_turn">every_turn（毎ターン自動検索・比較評価用）</option>
              </select>
            </div>
          </div>

          <div className="agent-tool-list" style={{ marginTop: "10px" }}>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_extraction_enabled" defaultChecked={mem.auto_extraction_enabled} />
              <div>
                <strong>自動記憶抽出 <code className="agent-param-key">auto_extraction_enabled</code></strong>
                <span>無効時でも <code>save_memory</code> による明示保存は利用可能です。</span>
              </div>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_consolidation_enabled" defaultChecked={mem.auto_consolidation_enabled} />
              <div>
                <strong>自動記憶統合 <code className="agent-param-key">auto_consolidation_enabled</code></strong>
                <span>既存記憶と比較し ADD / UPDATE / DELETE / NOOP を判定します。</span>
              </div>
            </label>
          </div>
        </div>

        {/* 7.2 Memory LLM 設定 */}
        <div className="agent-subbox">
          <h3>2. Memory LLM 設定（対話 LLM と推論分離）</h3>
          <div className="agent-field-grid">
            <div className="agent-field">
              <label htmlFor="memory-llm-mode">
                <span className="agent-field-title">
                  モデル選択モード <code className="agent-param-key">memory_llm_mode</code>
                </span>
                <span className="agent-field-help">inherit は対話モデルを継承しつつ独立推論します</span>
              </label>
              <select
                id="memory-llm-mode"
                name="memory_llm_mode"
                value={llmMode}
                onChange={(e) => setLlmMode(e.target.value as "independent" | "inherit")}
              >
                <option value="independent">independent（Memory 専用モデルを指定）</option>
                <option value="inherit">inherit（対話用 LLM モデルを継承）</option>
              </select>
            </div>

            <div className="agent-field">
              <label htmlFor="memory-llm-model">
                <span className="agent-field-title">
                  Memory 用モデル <code className="agent-param-key">llm_model</code>
                </span>
                <span className="agent-field-help">
                  {llmMode === "inherit"
                    ? `inherit 中: 対話モデル（${settings.model}）が自動適用されます`
                    : "プロバイダー: openrouter（固定）"}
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

          <div className="agent-field-grid agent-field-grid-3" style={{ marginTop: "10px" }}>
            <div className="agent-field">
              <label htmlFor="memory-temp">
                <span className="agent-field-title">Temperature <code className="agent-param-key">temperature</code></span>
              </label>
              <input id="memory-temp" type="number" name="temperature" min="0" max="2" step="0.1" defaultValue={mem.temperature} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-max-tokens">
                <span className="agent-field-title">最大トークン <code className="agent-param-key">max_tokens</code></span>
              </label>
              <input id="memory-max-tokens" type="number" name="max_tokens" min="64" max="32768" step="1" defaultValue={mem.max_tokens} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-timeout">
                <span className="agent-field-title">タイムアウト（秒） <code className="agent-param-key">timeout_seconds</code></span>
              </label>
              <input id="memory-timeout" type="number" name="timeout_seconds" min="1" max="300" step="1" defaultValue={mem.timeout_seconds} required />
            </div>
          </div>

          <div className="agent-field" style={{ marginTop: "10px" }}>
            <label htmlFor="memory-custom-inst">
              <span className="agent-field-title">
                抽出カスタム指示 <code className="agent-param-key">custom_instructions</code>
              </span>
              <span className="agent-field-help">空欄時は既存の抽出ポリシー（仮定・第三者・挨拶除外）を使用します。</span>
            </label>
            <textarea
              id="memory-custom-inst"
              name="custom_instructions"
              rows={3}
              maxLength={20000}
              defaultValue={mem.custom_instructions}
              placeholder="例: 介護・生活習慣に関する具体的な要望を優先して抽出する"
            />
          </div>
        </div>

        {/* 7.3 Memory Retrieval 設定 */}
        <div className="agent-subbox">
          <h3>3. 検索設定（Retrieval · Reranker 非採用）</h3>
          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-top-k">
                <span className="agent-field-title">最大取得件数 <code className="agent-param-key">top_k</code></span>
              </label>
              <input id="memory-top-k" type="number" name="top_k" min="1" max="50" step="1" defaultValue={mem.top_k} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-threshold">
                <span className="agent-field-title">類似度下限 <code className="agent-param-key">threshold</code></span>
              </label>
              <input id="memory-threshold" type="number" name="threshold" min="0" max="1" step="0.05" defaultValue={mem.threshold} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-search-timeout">
                <span className="agent-field-title">検索制限時間（秒） <code className="agent-param-key">search_timeout_seconds</code></span>
              </label>
              <input id="memory-search-timeout" type="number" name="search_timeout_seconds" min="0.5" max="60" step="0.5" defaultValue={mem.search_timeout_seconds} required />
            </div>
          </div>
          <div className="agent-field" style={{ marginTop: "10px" }}>
            <label htmlFor="memory-meta-filter">
              <span className="agent-field-title">
                メタデータフィルター JSON <code className="agent-param-key">metadata_filter</code>
              </span>
              <span className="agent-field-help">任意（例: <code>{`{"memory_type": "preference"}`}</code>）。<code>user_id</code> の上書きは拒否されます。</span>
            </label>
            <input
              id="memory-meta-filter"
              type="text"
              name="metadata_filter"
              defaultValue={mem.metadata_filter ? JSON.stringify(mem.metadata_filter) : ""}
              placeholder="空欄（フィルターなし）"
            />
          </div>
        </div>

        {/* 7.4 Embedding 設定（モデル・次元は再構築を要するため固定表示） */}
        <div className="agent-subbox">
          <h3>4. Embedding 設定（RAG と分離 · 再構築が必要な項目は固定）</h3>
          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-emb-model">
                <span className="agent-field-title">モデル（固定） <code className="agent-param-key">embedding_model</code></span>
                <span className="agent-field-help">変更には再 Embedding が必要</span>
              </label>
              <input id="memory-emb-model" type="text" value={`${mem.embedding_provider} / ${mem.embedding_model}`} disabled readOnly />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-emb-dim">
                <span className="agent-field-title">出力次元（固定） <code className="agent-param-key">embedding_dimension</code></span>
              </label>
              <input id="memory-emb-dim" type="number" value={mem.embedding_dimension} disabled readOnly />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-emb-timeout">
                <span className="agent-field-title">タイムアウト（秒） <code className="agent-param-key">embedding_timeout</code></span>
              </label>
              <input id="memory-emb-timeout" type="number" name="embedding_timeout" min="1" max="120" step="1" defaultValue={mem.embedding_timeout} required />
            </div>
          </div>
        </div>

        {/* 7.5 Extraction 設定 */}
        <div className="agent-subbox">
          <h3>5. 抽出ポリシー設定（Extraction）</h3>
          <div className="agent-field-grid agent-field-grid-3">
            <div className="agent-field">
              <label htmlFor="memory-min-imp">
                <span className="agent-field-title">重要度下限 <code className="agent-param-key">min_importance</code></span>
              </label>
              <input id="memory-min-imp" type="number" name="min_importance" min="0" max="1" step="0.05" defaultValue={mem.min_importance} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-min-conf">
                <span className="agent-field-title">信頼度下限 <code className="agent-param-key">min_confidence</code></span>
              </label>
              <input id="memory-min-conf" type="number" name="min_confidence" min="0" max="1" step="0.05" defaultValue={mem.min_confidence} required />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-max-ext">
                <span className="agent-field-title">1回抽出上限 <code className="agent-param-key">max_memories_per_extraction</code></span>
              </label>
              <input id="memory-max-ext" type="number" name="max_memories_per_extraction" min="1" max="50" step="1" defaultValue={mem.max_memories_per_extraction} required />
            </div>
          </div>

          <div style={{ marginTop: "10px", display: "flex", gap: "12px", flexWrap: "wrap" }}>
            {MEMORY_TYPE_LABELS.map(({ key, label }) => (
              <label key={key} style={{ display: "inline-flex", gap: "6px", alignItems: "center", fontSize: "0.86rem" }}>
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

          <div className="agent-tool-list" style={{ marginTop: "10px" }}>
            <label className="agent-toggle-card">
              <input type="checkbox" name="infer" defaultChecked={mem.infer} />
              <div>
                <strong>LLM 自動推論抽出 <code className="agent-param-key">infer</code></strong>
                <span>OFF の場合、自動抽出をスキップします（生会話の全件保存は行いません）。</span>
              </div>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="user_messages_only" defaultChecked={mem.user_messages_only} />
              <div>
                <strong>ユーザー発言のみを根拠にする <code className="agent-param-key">user_messages_only</code></strong>
                <span>AI の推測や返答を誤ってユーザー事実として保存するのを防ぎます。</span>
              </div>
            </label>
          </div>
        </div>

        {/* 7.6 Consolidation 設定 */}
        <div className="agent-subbox">
          <h3>6. 統合・重複・矛盾制御（Consolidation · 互換レイヤー制御）</h3>
          <div className="agent-field" style={{ maxWidth: "280px", marginBottom: "10px" }}>
            <label htmlFor="memory-dedup-th">
              <span className="agent-field-title">重複判定閾値 <code className="agent-param-key">deduplication_threshold</code></span>
            </label>
            <input id="memory-dedup-th" type="number" name="deduplication_threshold" min="0" max="1" step="0.01" defaultValue={mem.deduplication_threshold} required />
          </div>
          <div className="agent-tool-list">
            <label className="agent-toggle-card">
              <input type="checkbox" name="deduplication_enabled" defaultChecked={mem.deduplication_enabled} />
              <div><strong>重複排除 <code className="agent-param-key">deduplication_enabled</code></strong><span>類似度閾値以上の重複候補を NOOP として抑止します。</span></div>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="contradiction_detection" defaultChecked={mem.contradiction_detection} />
              <div><strong>矛盾検出 <code className="agent-param-key">contradiction_detection</code></strong><span>既存記憶との矛盾を統合判断時に検知します。</span></div>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_update_enabled" defaultChecked={mem.auto_update_enabled} />
              <div><strong>記憶の自動更新 <code className="agent-param-key">auto_update_enabled</code></strong><span>嗜好変更や詳細追記を既存記憶へ統合します。</span></div>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" name="auto_delete_enabled" defaultChecked={mem.auto_delete_enabled} />
              <div><strong>矛盾等による自動削除 <code className="agent-param-key">auto_delete_enabled</code></strong><span>既定 OFF（明示的な削除要求は別経路で維持されます）。</span></div>
            </label>
          </div>
        </div>

        {/* 7.7 Lifecycle 設定 */}
        <div className="agent-subbox">
          <h3>7. ライフサイクル・監査（Lifecycle）</h3>
          <div className="agent-field-grid">
            <div className="agent-field">
              <label htmlFor="memory-ttl">
                <span className="agent-field-title">デフォルト有効期間（日） <code className="agent-param-key">default_ttl_days</code></span>
                <span className="agent-field-help">空欄は無期限（自動物理削除は行いません）</span>
              </label>
              <input id="memory-ttl" type="number" name="default_ttl_days" min="1" max="3650" defaultValue={mem.default_ttl_days ?? ""} placeholder="無期限" />
            </div>
            <div className="agent-field">
              <label htmlFor="memory-max-user">
                <span className="agent-field-title">ユーザー保存上限 <code className="agent-param-key">max_memories_per_user</code></span>
                <span className="agent-field-help">上限到達時は既存記憶を消さず新規自動保存を拒否</span>
              </label>
              <input id="memory-max-user" type="number" name="max_memories_per_user" min="1" max="100000" defaultValue={mem.max_memories_per_user ?? ""} placeholder="無制限" />
            </div>
          </div>
          <div className="agent-tool-list" style={{ marginTop: "10px" }}>
            <label className="agent-toggle-card">
              <input type="checkbox" name="exclude_expired_memories" defaultChecked={mem.exclude_expired_memories} />
              <div><strong>期限切れ記憶を検索・注入から除外 <code className="agent-param-key">exclude_expired_memories</code></strong></div>
            </label>
            <label className="agent-toggle-card">
              <input type="checkbox" checked disabled readOnly />
              <div>
                <strong>PostgreSQL 監査履歴（必須・固定） <code className="agent-param-key">audit_history_enabled</code></strong>
                <span>介護向けデータ保護のため一般操作では無効化できません。</span>
              </div>
            </label>
          </div>
        </div>

        <p className="agent-callout-note">
          <Info size={16} />
          <span>設定変更は次回セッション開始時から適用されます。Mem0 外部テレメトリ（PostHog）は無効化固定です。</span>
        </p>
        <p className="agent-callout-note">
          <ShieldCheck size={16} />
          <span>接続先・API キー・HNSW 構築パラメータは環境変数および DB マイグレーション側で管理されます。</span>
        </p>

        {saveBar}
      </form>
    </section>
  );
}
