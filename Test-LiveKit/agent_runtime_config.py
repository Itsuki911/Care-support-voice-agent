"""Per-session settings saved by the local Agent settings screen."""
from __future__ import annotations

import json
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / '.agent-runtime-config.json'
MODELS = frozenset({'anthropic/claude-haiku-5.5', 'openai/gpt-6-luna', 'deepseek/deepseek-v4.1-flash-1017', 'qwen/qwen3.8-flash'})
TOOLS = frozenset({'search_emails', 'read_email', 'send_email', 'search_memories', 'list_recent_memories', 'save_memory', 'search_documents', 'search_web', 'get_schedule', 'get_tasks', 'calendar_mcp'})


MEMORY_TYPES = frozenset({'preference', 'habit', 'profile', 'interest', 'event', 'topic', 'fact'})
MEMORY_KEYS = frozenset({
    'memory_backend',
    'extraction_frequency',
    'auto_extraction_enabled',
    'auto_consolidation_enabled',
    'search_mode',
    'memory_llm_mode',
    'llm_provider',
    'llm_model',
    'temperature',
    'max_tokens',
    'timeout_seconds',
    'custom_instructions',
    'top_k',
    'threshold',
    'search_timeout_seconds',
    'metadata_filter',
    'embedding_provider',
    'embedding_model',
    'embedding_dimension',
    'embedding_timeout',
    'infer',
    'min_importance',
    'min_confidence',
    'max_memories_per_extraction',
    'allowed_memory_types',
    'user_messages_only',
    'deduplication_enabled',
    'deduplication_threshold',
    'contradiction_detection',
    'auto_update_enabled',
    'auto_delete_enabled',
    'default_ttl_days',
    'max_memories_per_user',
    'exclude_expired_memories',
    'audit_history_enabled',
})


def _validate_memory_section(memory: object) -> None:
    import re

    if not isinstance(memory, dict) or set(memory) - MEMORY_KEYS:
        raise ValueError('Invalid memory settings')
    if memory.get('memory_backend', 'postgres') not in ('postgres', 'mem0'):
        raise ValueError('Invalid memory_backend')
    if memory.get('extraction_frequency', 'session_end') not in ('session_end', 'every_response'):
        raise ValueError('Invalid extraction_frequency')
    if memory.get('search_mode', 'on_demand') not in ('on_demand', 'every_turn'):
        raise ValueError('Invalid search_mode')
    if memory.get('memory_llm_mode', 'independent') not in ('independent', 'inherit'):
        raise ValueError('Invalid memory_llm_mode')
    if memory.get('llm_provider', 'openrouter') not in ('openrouter',):
        raise ValueError('Invalid memory llm_provider')
    llm_model = memory.get('llm_model')
    if llm_model is not None and (not isinstance(llm_model, str) or not llm_model.strip() or len(llm_model) > 150):
        raise ValueError('Invalid memory llm_model')
    if memory.get('embedding_provider', 'ollama') not in ('ollama',):
        raise ValueError('Invalid memory embedding_provider')
    emb_model = memory.get('embedding_model')
    if emb_model is not None and (not isinstance(emb_model, str) or len(emb_model) > 150 or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/-]*', emb_model)):
        raise ValueError('Invalid memory embedding_model')
    emb_dim = memory.get('embedding_dimension')
    if emb_dim is not None and (isinstance(emb_dim, bool) or not isinstance(emb_dim, int) or not 64 <= emb_dim <= 4096):
        raise ValueError('Invalid memory embedding_dimension')
    for key in (
        'auto_extraction_enabled',
        'auto_consolidation_enabled',
        'infer',
        'user_messages_only',
        'deduplication_enabled',
        'contradiction_detection',
        'auto_update_enabled',
        'auto_delete_enabled',
        'exclude_expired_memories',
        'audit_history_enabled',
    ):
        if key in memory and not isinstance(memory[key], bool):
            raise ValueError(f'Invalid memory setting: {key}')
    for key, low, high, kind in [
        ('temperature', 0, 2, (int, float)),
        ('max_tokens', 64, 32768, int),
        ('timeout_seconds', 1, 300, (int, float)),
        ('top_k', 1, 50, int),
        ('threshold', 0, 1, (int, float)),
        ('search_timeout_seconds', 0.5, 60, (int, float)),
        ('embedding_timeout', 1, 120, (int, float)),
        ('min_importance', 0, 1, (int, float)),
        ('min_confidence', 0, 1, (int, float)),
        ('max_memories_per_extraction', 1, 50, int),
        ('deduplication_threshold', 0, 1, (int, float)),
    ]:
        if key in memory:
            val = memory[key]
            if isinstance(val, bool) or not isinstance(val, kind) or not low <= val <= high:
                raise ValueError(f'Invalid memory setting: {key}')
    for key, maximum in [('default_ttl_days', 3650), ('max_memories_per_user', 100000)]:
        val = memory.get(key)
        if val is not None and (isinstance(val, bool) or not isinstance(val, int) or not 1 <= val <= maximum):
            raise ValueError(f'Invalid memory setting: {key}')
    custom_inst = memory.get('custom_instructions')
    if custom_inst is not None and (not isinstance(custom_inst, str) or len(custom_inst) > 20000):
        raise ValueError('Invalid custom_instructions')
    meta_filter = memory.get('metadata_filter')
    if meta_filter is not None:
        if not isinstance(meta_filter, dict) or 'user_id' in meta_filter:
            raise ValueError('Invalid memory metadata_filter')
    allowed_types = memory.get('allowed_memory_types')
    if allowed_types is not None:
        if not isinstance(allowed_types, list) or not allowed_types or any(t not in MEMORY_TYPES for t in allowed_types):
            raise ValueError('Invalid allowed_memory_types')


def load_runtime_config(path: Path = CONFIG_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError('Invalid agent settings')
    model = data.get('model')
    if model is not None and model not in MODELS:
        raise ValueError('Invalid model')
    llm = data.get('llm', {})
    if not isinstance(llm, dict) or set(llm) - {'temperature', 'reasoning_effort', 'max_tokens', 'prompt_caching'}:
        raise ValueError('Invalid LLM settings')
    temperature = llm.get('temperature')
    if temperature is not None and (isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2):
        raise ValueError('Invalid temperature')
    max_tokens = llm.get('max_tokens')
    if max_tokens is not None and (isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 32768):
        raise ValueError('Invalid max_tokens')
    if llm.get('reasoning_effort', 'auto') not in {'auto', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh'}:
        raise ValueError('Invalid reasoning_effort')
    if not isinstance(llm.get('prompt_caching', True), bool):
        raise ValueError('Invalid prompt_caching')
    prompt = data.get('prompt')
    if prompt is not None and (not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 100000):
        raise ValueError('Invalid prompt')
    tools = data.get('disabled_tools', [])
    if not isinstance(tools, list) or any(item not in TOOLS for item in tools):
        raise ValueError('Invalid tools')
    rag = data.get('rag', {})
    if not isinstance(rag, dict) or set(rag) - {'top_k', 'similarity_threshold', 'chunk_size', 'chunk_overlap', 'embedding_model', 'metadata_filter', 'rerank_top_n', 'max_iterations', 'max_steps', 'max_execution_time', 'early_stopping_method'}:
        raise ValueError('Invalid RAG settings')
    for key, low, high, kind in [('top_k', 1, 50, int), ('similarity_threshold', 0, 1, (int, float)), ('chunk_size', 100, 4000, int), ('chunk_overlap', 0, 2000, int)]:
        if key in rag and (isinstance(rag[key], bool) or not isinstance(rag[key], kind) or not low <= rag[key] <= high):
            raise ValueError('Invalid RAG setting: ' + key)
    import re
    embedding_model = rag.get('embedding_model')
    if embedding_model is not None and (not isinstance(embedding_model, str) or len(embedding_model) > 150 or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/-]*', embedding_model)):
        raise ValueError('Invalid embedding model')
    metadata_filter = rag.get('metadata_filter')
    if metadata_filter is not None and not isinstance(metadata_filter, dict):
        raise ValueError('Invalid metadata filter')
    for key, maximum in [('rerank_top_n', 1000), ('max_iterations', 1000), ('max_steps', 1000), ('max_execution_time', 86400)]:
        value = rag.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum):
            raise ValueError('Invalid RAG setting: ' + key)
    if rag.get('early_stopping_method') not in (None, 'force', 'generate'):
        raise ValueError('Invalid early stopping method')
    if rag.get('chunk_overlap', 0) >= rag.get('chunk_size', 450):
        raise ValueError('Chunk overlap must be smaller than chunk size')
    memory = data.get('memory', {})
    _validate_memory_section(memory)
    harness = data.get('harness', {})
    if not isinstance(harness, dict) or set(harness) - {'memory_enabled', 'rag_enabled', 'memory_prompt_recent_limit', 'stt_model', 'tts_model', 'tts_voice'}:
        raise ValueError('Invalid harness settings')
    for key in ('memory_enabled', 'rag_enabled'):
        if key in harness and not isinstance(harness[key], bool):
            raise ValueError('Invalid harness setting')
    speech = [harness.get(key) for key in ('stt_model', 'tts_model', 'tts_voice')]
    if any(not isinstance(v, str) or len(v) > 150 for v in speech if v is not None):
        raise ValueError('Invalid speech settings')
    if any(speech) and not all(speech):
        raise ValueError('Speech model and voice must be configured together')
    limit = harness.get('memory_prompt_recent_limit', 5)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
        raise ValueError('Invalid memory prompt limit')
    return data
