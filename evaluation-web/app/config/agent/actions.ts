"use server";

import { writeFile, rename, unlink } from "node:fs/promises";
import { openSync, closeSync, readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { revalidatePath } from "next/cache";
import { configPath, getRuntimeSettings, memoryTypes, models, tools, type MemoryTypeName } from "./runtime-data";

export async function saveSettings(form: FormData) {
  const config = getRuntimeSettings();
  const section = form.get("section");
  if (section === "model") {
    const model = String(form.get("model") || "");
    if (!(models as readonly string[]).includes(model)) throw new Error("モデルを確認してください。");
    const tempText = String(form.get("temperature") || "").trim();
    const tokenText = String(form.get("max_tokens") || "").trim();
    const temperature = tempText ? Number(tempText) : null;
    const max_tokens = tokenText ? Number(tokenText) : null;
    const reasoning_effort = String(form.get("reasoning_effort") || "auto");
    if (temperature !== null && (!Number.isFinite(temperature) || temperature < 0 || temperature > 2)) throw new Error("temperature is invalid.");
    if (max_tokens !== null && (!Number.isInteger(max_tokens) || max_tokens < 1 || max_tokens > 32768)) throw new Error("max_tokens is invalid.");
    if (!["auto", "none", "minimal", "low", "medium", "high", "xhigh"].includes(reasoning_effort)) throw new Error("reasoning_effort is invalid.");
    config.model = model;
    config.llm = { temperature, max_tokens, reasoning_effort, prompt_caching: form.has("prompt_caching") };
  } else if (section === "prompt") {
    const prompt = String(form.get("prompt") || "").trim();
    if (!prompt || prompt.length > 100000) throw new Error("プロンプトを確認してください。");
    config.prompt = prompt;
  } else if (section === "tools") {
    const enabled = form.getAll("enabled").map(String);
    if (enabled.some(name => !(tools as readonly string[]).includes(name))) throw new Error("ツールを確認してください。");
    config.disabled_tools = tools.filter(name => !enabled.includes(name));
  } else if (section === "memory") {
    const memory_backend = String(form.get("memory_backend") || "postgres");
    if (memory_backend !== "postgres" && memory_backend !== "mem0") throw new Error("memory_backend is invalid.");
    const extraction_frequency = String(form.get("extraction_frequency") || "session_end");
    if (extraction_frequency !== "session_end" && extraction_frequency !== "every_response") throw new Error("extraction_frequency is invalid.");
    const search_mode = String(form.get("search_mode") || "on_demand");
    if (search_mode !== "on_demand" && search_mode !== "every_turn") throw new Error("search_mode is invalid.");
    const memory_llm_mode = String(form.get("memory_llm_mode") || "independent");
    if (memory_llm_mode !== "independent" && memory_llm_mode !== "inherit") throw new Error("memory_llm_mode is invalid.");
    const llm_model = String(form.get("llm_model") || config.memory.llm_model).trim();
    if (!llm_model || llm_model.length > 150) throw new Error("llm_model is invalid.");

    const num = (name: string, min: number, max: number, integer = false) => {
      const val = Number(form.get(name));
      if (!Number.isFinite(val) || val < min || val > max || (integer && !Number.isInteger(val))) {
        throw new Error(`${name} is invalid.`);
      }
      return val;
    };
    const optInt = (name: string, max: number) => {
      const raw = String(form.get(name) || "").trim();
      if (!raw) return null;
      const val = Number(raw);
      if (!Number.isInteger(val) || val < 1 || val > max) throw new Error(`${name} is invalid.`);
      return val;
    };

    const rawFilter = String(form.get("metadata_filter") || "").trim();
    let metadata_filter: Record<string, unknown> | null = null;
    if (rawFilter) {
      if (rawFilter.length > 10000) throw new Error("metadata_filter is too large.");
      const parsed: unknown = JSON.parse(rawFilter);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("metadata_filter must be a JSON object.");
      if ("user_id" in (parsed as Record<string, unknown>)) throw new Error("metadata_filter cannot override user_id.");
      metadata_filter = parsed as Record<string, unknown>;
    }

    const selectedTypes = form.getAll("allowed_memory_types").map(String);
    if (!selectedTypes.length || selectedTypes.some((t) => !(memoryTypes as readonly string[]).includes(t))) {
      throw new Error("allowed_memory_types must include at least one valid type.");
    }
    const custom_instructions = String(form.get("custom_instructions") || "").trim();
    if (custom_instructions.length > 20000) throw new Error("custom_instructions is too long.");

    config.memory = {
      memory_backend,
      extraction_frequency,
      auto_extraction_enabled: form.has("auto_extraction_enabled"),
      auto_consolidation_enabled: form.has("auto_consolidation_enabled"),
      search_mode,
      memory_llm_mode,
      llm_provider: "openrouter",
      llm_model,
      temperature: num("temperature", 0, 2),
      max_tokens: num("max_tokens", 64, 32768, true),
      timeout_seconds: num("timeout_seconds", 1, 300),
      custom_instructions,
      top_k: num("top_k", 1, 50, true),
      threshold: num("threshold", 0, 1),
      search_timeout_seconds: num("search_timeout_seconds", 0.5, 60),
      metadata_filter,
      embedding_provider: "ollama",
      embedding_model: config.memory.embedding_model,
      embedding_dimension: config.memory.embedding_dimension,
      embedding_timeout: num("embedding_timeout", 1, 120),
      infer: form.has("infer"),
      min_importance: num("min_importance", 0, 1),
      min_confidence: num("min_confidence", 0, 1),
      max_memories_per_extraction: num("max_memories_per_extraction", 1, 50, true),
      allowed_memory_types: selectedTypes as MemoryTypeName[],
      user_messages_only: form.has("user_messages_only"),
      deduplication_enabled: form.has("deduplication_enabled"),
      deduplication_threshold: num("deduplication_threshold", 0, 1),
      contradiction_detection: form.has("contradiction_detection"),
      auto_update_enabled: form.has("auto_update_enabled"),
      auto_delete_enabled: form.has("auto_delete_enabled"),
      default_ttl_days: optInt("default_ttl_days", 3650),
      max_memories_per_user: optInt("max_memories_per_user", 100000),
      exclude_expired_memories: form.has("exclude_expired_memories"),
      audit_history_enabled: true, // Always enforced in production for care-support compliance
    };
  } else if (section === "rag") {
    const top_k = Number(form.get("top_k")), similarity_threshold = Number(form.get("similarity_threshold")), chunk_size = Number(form.get("chunk_size")), chunk_overlap = Number(form.get("chunk_overlap"));
    if (!Number.isInteger(top_k) || top_k < 1 || top_k > 50 || !Number.isFinite(similarity_threshold) || similarity_threshold < 0 || similarity_threshold > 1 || !Number.isInteger(chunk_size) || chunk_size < 100 || chunk_size > 4000 || !Number.isInteger(chunk_overlap) || chunk_overlap < 0 || chunk_overlap > 2000 || chunk_overlap >= chunk_size) throw new Error("RAG パラメーターを確認してください。");
    const embedding_model = String(form.get("embedding_model") || "").trim();
    if (!embedding_model || embedding_model.length > 150 || !/^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$/.test(embedding_model)) throw new Error("Embedding model is invalid.");
    const optionalNumber = (name: string, max: number) => {
      const raw = String(form.get(name) || "").trim();
      if (!raw) return null;
      const value = Number(raw);
      if (!Number.isInteger(value) || value < 1 || value > max) throw new Error(`${name} is invalid.`);
      return value;
    };
    const rawFilter = String(form.get("metadata_filter") || "").trim();
    let metadata_filter: Record<string, unknown> | null = null;
    if (rawFilter) {
      if (rawFilter.length > 10000) throw new Error("metadata_filter is too large.");
      const parsed: unknown = JSON.parse(rawFilter);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("metadata_filter must be an object.");
      metadata_filter = parsed as Record<string, unknown>;
    }
    const early = String(form.get("early_stopping_method") || "");
    if (early && !["force", "generate"].includes(early)) throw new Error("early_stopping_method is invalid.");
    config.rag = { top_k, similarity_threshold, chunk_size, chunk_overlap, embedding_model, metadata_filter, rerank_top_n: optionalNumber("rerank_top_n", 1000), max_iterations: optionalNumber("max_iterations", 1000), max_steps: optionalNumber("max_steps", 1000), max_execution_time: optionalNumber("max_execution_time", 86400), early_stopping_method: early || null };
  } else if (section === "harness") {
    const limit = Number(form.get("memory_prompt_recent_limit"));
    if (!Number.isInteger(limit) || limit < 1 || limit > 5) throw new Error("メモリ件数を確認してください。");
    const stt_model = String(form.get("stt_model") || "").trim(), tts_model = String(form.get("tts_model") || "").trim(), tts_voice = String(form.get("tts_voice") || "").trim();
    if ([stt_model, tts_model, tts_voice].some(value => value.length > 150) || ([stt_model, tts_model, tts_voice].some(Boolean) && ![stt_model, tts_model, tts_voice].every(Boolean))) throw new Error("音声設定を確認してください。");
    config.harness = { memory_enabled: form.has("memory_enabled"), rag_enabled: form.has("rag_enabled"), memory_prompt_recent_limit: limit, stt_model, tts_model, tts_voice };
  } else throw new Error("設定項目が不正です。");
  const lock = `${configPath}.lock`;
  const fd = openSync(lock, "wx", 0o600);
  const temp = `${configPath}.${randomUUID()}.tmp`;
  try {
    let saved: Partial<typeof config> = {};
    try { saved = JSON.parse(readFileSync(configPath, "utf8")); }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error; }
    if (section === "model") { saved.model = config.model; saved.llm = config.llm; }
    if (section === "prompt") saved.prompt = config.prompt;
    if (section === "tools") saved.disabled_tools = config.disabled_tools;
    if (section === "memory") saved.memory = config.memory;
    if (section === "rag") saved.rag = config.rag;
    if (section === "harness") saved.harness = config.harness;
    await writeFile(temp, JSON.stringify(saved, null, 2), { encoding: "utf8", mode: 0o600, flag: "wx" });
    await rename(temp, configPath);
  } finally { closeSync(fd); await unlink(temp).catch(() => {}); await unlink(lock).catch(() => {}); }
  revalidatePath("/config/agent");
}
