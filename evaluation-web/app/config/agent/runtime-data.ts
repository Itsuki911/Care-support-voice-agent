import "server-only";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { parseEnv } from "node:util";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { getLangfuseConnection } from "../../dashboard-data";

export const models = ["anthropic/claude-haiku-5.5", "openai/gpt-6-luna", "deepseek/deepseek-v4.1-flash-1017", "qwen/qwen3.8-flash"] as const;
export const tools = ["search_emails", "read_email", "send_email", "search_memories", "list_recent_memories", "save_memory", "search_documents", "search_web", "get_schedule", "get_tasks", "calendar_mcp"] as const;
export const root = resolve(process.cwd(), "../Test-LiveKit");
export const configPath = resolve(root, ".agent-runtime-config.json");
export const memoryTypes = ["preference", "habit", "profile", "interest", "event", "topic", "fact"] as const;
export type MemoryTypeName = (typeof memoryTypes)[number];

export type MemoryConfig = {
  memory_backend: "postgres" | "mem0";
  extraction_frequency: "session_end" | "every_response";
  auto_extraction_enabled: boolean;
  auto_consolidation_enabled: boolean;
  search_mode: "on_demand" | "every_turn";
  memory_llm_mode: "independent" | "inherit";
  llm_provider: "openrouter";
  llm_model: string;
  temperature: number;
  max_tokens: number;
  timeout_seconds: number;
  custom_instructions: string;
  top_k: number;
  threshold: number;
  search_timeout_seconds: number;
  metadata_filter: Record<string, unknown> | null;
  embedding_provider: "ollama";
  embedding_model: string;
  embedding_dimension: number;
  embedding_timeout: number;
  infer: boolean;
  min_importance: number;
  min_confidence: number;
  max_memories_per_extraction: number;
  allowed_memory_types: MemoryTypeName[];
  user_messages_only: boolean;
  deduplication_enabled: boolean;
  deduplication_threshold: number;
  contradiction_detection: boolean;
  auto_update_enabled: boolean;
  auto_delete_enabled: boolean;
  default_ttl_days: number | null;
  max_memories_per_user: number | null;
  exclude_expired_memories: boolean;
  audit_history_enabled: boolean;
};

export type Config = { model: string; llm: { temperature: number | null; reasoning_effort: string; max_tokens: number | null; prompt_caching: boolean }; prompt: string; disabled_tools: string[]; memory: MemoryConfig; rag: { top_k: number; similarity_threshold: number; chunk_size: number; chunk_overlap: number; embedding_model: string; metadata_filter: Record<string, unknown> | null; rerank_top_n: number | null; max_iterations: number | null; max_steps: number | null; max_execution_time: number | null; early_stopping_method: string | null }; harness: { memory_enabled: boolean; rag_enabled: boolean; memory_prompt_recent_limit: number; stt_model: string; tts_model: string; tts_voice: string } };

export function getRuntimeSettings(): Config {
  let env: Record<string, string | undefined> = {};
  try { env = parseEnv(readFileSync(resolve(root, ".env"), "utf8")); } catch { /* optional */ }
  env = { ...env, ...process.env };
  const version = /^v\d+$/.test(env.SYSTEM_PROMPT_VERSION || "") ? env.SYSTEM_PROMPT_VERSION : "v2";
  const prompt = readFileSync(resolve(root, "prompts", `system-${version}.md`), "utf8").trim();
  const number = (key: string, fallback: number) => Number(env[key] || fallback);
  const rawBackend = (env.MEMORY_BACKEND || "postgres").trim().toLowerCase();
  const defaultMemory: MemoryConfig = {
    memory_backend: rawBackend === "mem0" ? "mem0" : "postgres",
    extraction_frequency: "session_end",
    auto_extraction_enabled: true,
    auto_consolidation_enabled: true,
    search_mode: "on_demand",
    memory_llm_mode: "independent",
    llm_provider: "openrouter",
    llm_model: env.MEMORY_LLM_MODEL || env.OPENROUTER_MODEL || models[0],
    temperature: 0.0,
    max_tokens: 2048,
    timeout_seconds: 30,
    custom_instructions: "",
    top_k: number("MEMORY_SEARCH_LIMIT", 5),
    threshold: number("MEMORY_SIMILARITY_THRESHOLD", 0.0),
    search_timeout_seconds: 3,
    metadata_filter: null,
    embedding_provider: "ollama",
    embedding_model: env.EMBEDDING_MODEL || "embeddinggemma-2:270m",
    embedding_dimension: number("EMBEDDING_DIMENSION", 768),
    embedding_timeout: number("OLLAMA_TIMEOUT_SECONDS", 30),
    infer: true,
    min_importance: 0.5,
    min_confidence: 0.8,
    max_memories_per_extraction: 10,
    allowed_memory_types: [...memoryTypes],
    user_messages_only: true,
    deduplication_enabled: true,
    deduplication_threshold: 0.9,
    contradiction_detection: true,
    auto_update_enabled: true,
    auto_delete_enabled: false,
    default_ttl_days: null,
    max_memories_per_user: null,
    exclude_expired_memories: true,
    audit_history_enabled: true,
  };
  const base: Config = { model: env.OPENROUTER_MODEL || models[1], llm: { temperature: null, reasoning_effort: "auto", max_tokens: null, prompt_caching: true }, prompt, disabled_tools: [], memory: defaultMemory, rag: { top_k: number("RAG_TOP_K", 5), similarity_threshold: number("RAG_SIMILARITY_THRESHOLD", 0), chunk_size: number("RAG_CHUNK_SIZE", 450), chunk_overlap: number("RAG_CHUNK_OVERLAP", 80), embedding_model: env.EMBEDDING_MODEL || "embeddinggemma-2:270m", metadata_filter: null, rerank_top_n: 5, max_iterations: 5, max_steps: 10, max_execution_time: 30, early_stopping_method: "force" }, harness: { memory_enabled: !["0", "false", "no", "off"].includes((env.MEMORY_ENABLED || "true").toLowerCase()), rag_enabled: !["0", "false", "no", "off"].includes((env.RAG_ENABLED || "true").toLowerCase()), memory_prompt_recent_limit: number("MEMORY_PROMPT_RECENT_LIMIT", 5), stt_model: env.STT_MODEL || "", tts_model: env.TTS_MODEL || "", tts_voice: env.TTS_VOICE || "" } };
  try { const saved = JSON.parse(readFileSync(configPath, "utf8")) as Partial<Config>; return { ...base, ...saved, llm: { ...base.llm, ...saved.llm }, memory: { ...base.memory, ...saved.memory }, rag: { ...base.rag, ...saved.rag }, harness: { ...base.harness, ...saved.harness } }; }
  catch (error) { if ((error as NodeJS.ErrnoException).code === "ENOENT") return base; throw error; }
}

type Obs = { type?: string; name?: string; model?: string; traceId?: string; latency?: number; outputCost?: number | null };
type Score = { name: string; value: unknown; dataType: string; subject?: { kind: string; id: string; traceId?: string } };
export type ModelComparison = { model: string; count: number; latency: number | null; cost: number | null; score: number | null };
export async function getModelComparisons(): Promise<ModelComparison[] | null> {
  const connection = getLangfuseConnection();
  if (!connection) return null;
  try {
    async function pages<T>(path: string, params: Record<string, string>): Promise<T[]> {
      const values: T[] = []; const seen = new Set<string>(); let cursor: string | undefined;
      do {
        const url = new URL(path, connection!.base);
        for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
        if (cursor) url.searchParams.set("cursor", cursor);
        const response = await fetch(url, { headers: connection!.headers, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15000) });
        if (!response.ok) throw new Error("API failure");
        const page = await response.json() as { data: T[]; meta?: { cursor?: string } };
        if (!Array.isArray(page.data)) throw new Error("API response");
        values.push(...page.data); cursor = page.meta?.cursor || undefined;
        if (cursor && seen.has(cursor)) throw new Error("cursor");
        if (cursor) seen.add(cursor);
      } while (cursor);
      return values;
    }
    const end = new Date();
    const [observations, scores] = await Promise.all([
      pages<Obs>("/api/public/v2/observations", { fields: "core,basic,model,usage,metrics", type: "GENERATION", fromStartTime: new Date(end.getTime() - 365 * 86400000).toISOString(), toStartTime: end.toISOString(), limit: "1000" }),
      pages<Score>("/api/public/v3/scores", { fields: "subject", limit: "100" }),
    ]);
    const mean = (nums: number[]) => nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : null;
    return models.map(model => {
      const rows = observations.filter(o => o.name === "llm_request" && (o.model === model || o.model === model.split("/")[1]));
      const ids = new Set(rows.map(o => o.traceId).filter(Boolean));
      const values = scores.filter(s => ["secretary.", "text.conv.", "voice.conv."].some(p => s.name.startsWith(p)) && s.dataType === "NUMERIC" && typeof s.value === "number" && s.value >= 0 && s.value <= 1 && !!s.subject && ids.has(s.subject.kind === "trace" ? s.subject.id : s.subject.traceId)).map(s => s.value as number);
      return { model, count: rows.length, latency: mean(rows.map(o => o.latency).filter((v): v is number => typeof v === "number" && Number.isFinite(v))), cost: mean(rows.map(o => o.outputCost).filter((v): v is number => typeof v === "number" && Number.isFinite(v))), score: mean(values) };
    });
  } catch { return null; }
}

export type MemoryOverview = {
  active_backend?: string;
  counts: Record<string, number>;
  type_counts?: Record<string, number>;
  history: { action: string; created_at: string; backend?: string }[];
};

export async function getMemoryOverview(): Promise<MemoryOverview | null> {
  try {
    const python = process.platform === "win32" ? resolve(root, ".venv/Scripts/python.exe") : resolve(root, ".venv/bin/python");
    const { stdout } = await promisify(execFile)(python, [resolve(root, "memory_dashboard.py")], { cwd: root, timeout: 10000, maxBuffer: 100000 });
    return JSON.parse(stdout);
  } catch { return null; }
}
