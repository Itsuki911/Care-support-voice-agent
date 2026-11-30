"""Read-only snapshot loader for the current Care-support Voice Agent configuration.

Reads non-secret settings from Test-LiveKit (runtime config JSON, system prompt file,
non-secret env vars, tool catalog) and explicitly marks unavailable fields as Unknown.
Never includes API keys, tokens, credentials, or user PII.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from insights_engine.config import TEST_LIVEKIT_DIR
from insights_engine.preprocessing.pii import get_anonymizer
from insights_engine.schemas.report import AgentConfigSnapshot, ToolSnapshot

_KNOWN_TOOL_CATALOG: dict[str, dict[str, Any]] = {
    "search_emails": {
        "description": "Gmailのメールをキーワードで検索する（要バックエンド承認）",
        "requires_approval": True,
        "category": "gmail",
    },
    "read_email": {
        "description": "指定IDのGmailメッセージ本文を読み取る（要バックエンド承認）",
        "requires_approval": True,
        "category": "gmail",
    },
    "send_email": {
        "description": "Gmailでメールを送信する（要バックエンド承認・副作用あり）",
        "requires_approval": True,
        "category": "gmail",
    },
    "search_memories": {
        "description": "利用者に関する長期記憶をベクトル/キーワード検索する",
        "requires_approval": False,
        "category": "memory",
    },
    "list_recent_memories": {
        "description": "最近の長期記憶を一覧取得する",
        "requires_approval": False,
        "category": "memory",
    },
    "save_memory": {
        "description": "会話から抽出した重要な情報を長期記憶に保存する",
        "requires_approval": False,
        "category": "memory",
    },
    "search_documents": {
        "description": "介護マニュアル等のRAGドキュメントを検索する",
        "requires_approval": False,
        "category": "rag",
    },
    "search_web": {
        "description": "Tavily APIで最新情報をWeb検索する",
        "requires_approval": False,
        "category": "web",
    },
    "get_schedule": {
        "description": "Google Calendarの予定を取得する",
        "requires_approval": False,
        "category": "calendar",
    },
    "get_tasks": {
        "description": "予定・タスク一覧を取得する",
        "requires_approval": False,
        "category": "calendar",
    },
    "calendar_mcp": {
        "description": "MCP経由でカレンダー操作を実行する",
        "requires_approval": True,
        "category": "calendar",
    },
}


def load_agent_config_snapshot(base_dir: Path | None = None) -> AgentConfigSnapshot:
    root = base_dir or TEST_LIVEKIT_DIR
    now = datetime.now(timezone.utc)
    unknown_fields: list[str] = []

    # 1. Non-secret env keys from Test-LiveKit/.env
    env_data: dict[str, str] = {}
    env_path = root / ".env"
    if env_path.is_file():
        for k, v in dotenv_values(env_path).items():
            if v is not None:
                env_data[k] = v.strip().strip('"').strip("'")

    # 2. Local runtime config (.agent-runtime-config.json)
    runtime_cfg: dict[str, Any] = {}
    runtime_path = root / ".agent-runtime-config.json"
    if runtime_path.is_file():
        try:
            loaded = json.loads(runtime_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                runtime_cfg = loaded
        except Exception:
            unknown_fields.append("runtime_config_parse_error")

    # 3. System prompt (runtime override or versioned file)
    prompt_version = env_data.get("PROMPT_VERSION") or "v1"
    prompt_text = ""
    if isinstance(runtime_cfg.get("prompt"), str) and runtime_cfg["prompt"].strip():
        prompt_text = runtime_cfg["prompt"].strip()
        prompt_version = f"{prompt_version} (runtime_override)"
    else:
        for candidate_name in (f"system_{prompt_version}.md", f"system-{prompt_version}.md", "system_v1.md"):
            candidate = root / "prompts" / candidate_name
            if candidate.is_file():
                prompt_text = candidate.read_text(encoding="utf-8").strip()
                break
        if not prompt_text:
            unknown_fields.append("system_prompt")

    anonymized_prompt = get_anonymizer().anonymize(prompt_text).text if prompt_text else ""
    prompt_sha256 = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()[:12] if prompt_text else "unknown"

    # 4. Models
    llm_model = str(runtime_cfg.get("model") or env_data.get("OPENROUTER_MODEL") or "unknown")
    stt_model = env_data.get("STT_MODEL") or "unknown"
    tts_model = env_data.get("TTS_MODEL") or "unknown"
    if llm_model == "unknown":
        unknown_fields.append("llm_model")

    llm_settings = dict(runtime_cfg.get("llm") or {}) if isinstance(runtime_cfg.get("llm"), dict) else {}

    # 5. Tools snapshot
    enabled_tools_cfg = runtime_cfg.get("tools")
    enabled_set = set(enabled_tools_cfg) if isinstance(enabled_tools_cfg, list) else set(_KNOWN_TOOL_CATALOG.keys())
    tools = [
        ToolSnapshot(
            name=name,
            enabled=name in enabled_set,
            description=meta["description"],
            requires_approval=bool(meta["requires_approval"]),
            category=str(meta["category"]),
        )
        for name, meta in _KNOWN_TOOL_CATALOG.items()
    ]

    # 6. Harness / RAG / Memory / Safety (non-secret metadata only)
    harness = {
        "framework": "LiveKit Agents",
        "hitl_approval_flow": "enabled (Test-LiveKit/approvals.py for external Gmail/Calendar mutations)",
        "session_monitor": "enabled (Test-LiveKit/session_monitor.py)",
        "tracing_environment": env_data.get("LANGFUSE_TRACING_ENVIRONMENT") or "unknown",
        "release": env_data.get("LANGFUSE_RELEASE") or "unknown",
        "router_policy": "unknown (implicit in LiveKit AgentSession tool calling)",
        "tool_retry_policy": "unknown",
    }
    unknown_fields.extend(["harness.router_policy", "harness.tool_retry_policy"])

    rag = {
        "enabled": env_data.get("RAG_ENABLED", "unknown"),
        "chunk_size": env_data.get("RAG_CHUNK_SIZE", "unknown"),
        "chunk_overlap": env_data.get("RAG_CHUNK_OVERLAP", "unknown"),
        "top_k": env_data.get("RAG_TOP_K", "unknown"),
        "similarity_threshold": env_data.get("RAG_SIMILARITY_THRESHOLD", "unknown"),
        "embedding_model": env_data.get("EMBEDDING_MODEL", "unknown"),
    }

    memory_raw = runtime_cfg.get("memory") if isinstance(runtime_cfg.get("memory"), dict) else {}
    memory = {
        "backend": memory_raw.get("memory_backend", "postgres"),
        "extraction_frequency": memory_raw.get("extraction_frequency", "session_end"),
        "search_mode": memory_raw.get("search_mode", "on_demand"),
        "auto_extraction_enabled": memory_raw.get("auto_extraction_enabled", True),
        "deduplication_enabled": memory_raw.get("deduplication_enabled", True),
    }

    safety = {
        "langfuse_allow_pii": env_data.get("LANGFUSE_ALLOW_PII", "false"),
        "approval_required_tools": sorted(t.name for t in tools if t.requires_approval),
    }

    config_version = env_data.get("LANGFUSE_RELEASE") or prompt_version

    return AgentConfigSnapshot(
        agent_id="care-support-voice-agent",
        config_version=config_version,
        prompt_version=prompt_version,
        prompt_sha256=prompt_sha256,
        system_prompt_excerpt=anonymized_prompt[:1200],
        system_prompt_length=len(prompt_text),
        llm_model=llm_model,
        llm_settings=llm_settings,
        stt_model=stt_model,
        tts_model=tts_model,
        tools=tools,
        harness=harness,
        rag=rag,
        memory=memory,
        safety=safety,
        unknown_fields=sorted(set(unknown_fields)),
        snapshot_at=now,
    )
