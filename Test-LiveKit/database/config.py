"""OS-independent configuration for the Agent Memory system (Legacy Postgres & Mem0 OSS)."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

ALLOWED_MEMORY_TYPES: tuple[str, ...] = (
    "preference",
    "habit",
    "profile",
    "interest",
    "event",
    "topic",
    "fact",
)


def load_memory_env() -> None:
    """Load Test-LiveKit/.env without overriding explicit process environment variables."""
    load_dotenv(BASE_DIR / ".env", override=False)


def normalize_async_database_url(url: str) -> str:
    """Ensure SQLAlchemy uses the psycopg 3 async driver regardless of URL prefix."""
    cleaned = url.strip()
    if cleaned.startswith("postgresql+psycopg://"):
        return cleaned
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    return cleaned


def normalize_pg_connection_string(url: str) -> str:
    """Return a plain postgresql:// DSN suitable for psycopg / Mem0 PGVector."""
    cleaned = url.strip()
    if cleaned.startswith("postgresql+psycopg://"):
        return "postgresql://" + cleaned[len("postgresql+psycopg://") :]
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


@dataclass(frozen=True)
class MemorySettings:
    """Runtime settings for PostgreSQL / Mem0 memory storage, Ollama embeddings, and Memory LLM."""

    database_url: str
    ollama_base_url: str
    embedding_model: str
    embedding_dimension: int
    default_search_limit: int
    similarity_threshold: float
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    db_timeout_seconds: float
    ollama_timeout_seconds: float
    # Mem0 & extended memory runtime settings
    memory_backend: str = "postgres"  # "postgres" | "mem0" | "memory_system"
    mem0_collection_name: str = "mem0_memories"
    memory_system_base_url: str = "http://127.0.0.1:8085"
    memory_system_service_token: str = "dev-memory-token"
    memory_system_timeout_seconds: float = 5.0
    extraction_frequency: str = "session_end"  # "session_end" | "every_response"
    auto_extraction_enabled: bool = True
    auto_consolidation_enabled: bool = True
    search_mode: str = "on_demand"  # "on_demand" | "every_turn"
    memory_llm_mode: str = "independent"  # "independent" | "inherit"
    llm_provider: str = "openrouter"
    llm_temperature: float = 0.0
    llm_max_tokens: int = 2048
    llm_timeout_seconds: float = 30.0
    custom_instructions: str = ""
    search_timeout_seconds: float = 3.0
    metadata_filter: dict[str, Any] | None = None
    infer: bool = True
    min_importance: float = 0.5
    min_confidence: float = 0.8
    max_memories_per_extraction: int = 10
    allowed_memory_types: tuple[str, ...] = ALLOWED_MEMORY_TYPES
    user_messages_only: bool = True
    deduplication_enabled: bool = True
    deduplication_threshold: float = 0.90
    contradiction_detection: bool = True
    auto_update_enabled: bool = True
    auto_delete_enabled: bool = False
    default_ttl_days: int | None = None
    max_memories_per_user: int | None = None
    exclude_expired_memories: bool = True
    audit_history_enabled: bool = True

    @classmethod
    def from_env(
        cls,
        *,
        database_url_override: str | None = None,
        runtime_config: dict[str, Any] | None = None,
    ) -> "MemorySettings":
        load_memory_env()
        raw_db_url = (
            database_url_override
            or os.getenv("DATABASE_URL")
            or "postgresql+psycopg://localhost:5432/care_support"
        )
        raw_llm_key = os.getenv("LLM_API_KEY") or os.getenv("OPENROUTER_API_KEY") or ""
        raw_llm_model = os.getenv("MEMORY_LLM_MODEL") or os.getenv("OPENROUTER_MODEL") or "anthropic/claude-haiku-5.5"
        raw_llm_base = os.getenv("LLM_BASE_URL") or "https://openrouter.ai/api/v1"
        raw_backend = (os.getenv("MEMORY_BACKEND") or "postgres").strip().lower()
        if raw_backend not in ("postgres", "mem0", "memory_system"):
            raw_backend = "postgres"

        base = cls(
            database_url=normalize_async_database_url(raw_db_url),
            ollama_base_url=(os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434").rstrip("/"),
            embedding_model=(os.getenv("EMBEDDING_MODEL") or "embeddinggemma-2:270m").strip(),
            embedding_dimension=int(os.getenv("EMBEDDING_DIMENSION") or "768"),
            default_search_limit=int(os.getenv("MEMORY_SEARCH_LIMIT") or "5"),
            similarity_threshold=float(os.getenv("MEMORY_SIMILARITY_THRESHOLD") or "0.0"),
            llm_base_url=raw_llm_base.rstrip("/"),
            llm_api_key=raw_llm_key.strip(),
            llm_model=raw_llm_model.strip(),
            db_timeout_seconds=float(os.getenv("MEMORY_DB_TIMEOUT_SECONDS") or "10.0"),
            ollama_timeout_seconds=float(os.getenv("OLLAMA_TIMEOUT_SECONDS") or "30.0"),
            memory_backend=raw_backend,
            mem0_collection_name=(os.getenv("MEM0_COLLECTION_NAME") or "mem0_memories").strip(),
            memory_system_base_url=(
                os.getenv("MEMORY_SYSTEM_URL") or "http://127.0.0.1:8085"
            ).rstrip("/"),
            memory_system_service_token=(
                os.getenv("MEMORY_SERVICE_TOKEN") or "dev-memory-token"
            ).strip(),
            memory_system_timeout_seconds=float(
                os.getenv("MEMORY_SYSTEM_TIMEOUT_SECONDS") or "5.0"
            ),
        )
        if runtime_config:
            return base.with_runtime_overrides(runtime_config)
        return base

    def with_runtime_overrides(self, runtime_config: dict[str, Any]) -> "MemorySettings":
        """Apply validated .agent-runtime-config.json overrides safely without mutating self."""
        mem_cfg = runtime_config.get("memory") or {}
        if not isinstance(mem_cfg, dict):
            return self

        updates: dict[str, Any] = {}
        mapping = {
            "memory_backend": "memory_backend",
            "extraction_frequency": "extraction_frequency",
            "auto_extraction_enabled": "auto_extraction_enabled",
            "auto_consolidation_enabled": "auto_consolidation_enabled",
            "search_mode": "search_mode",
            "memory_llm_mode": "memory_llm_mode",
            "llm_provider": "llm_provider",
            "temperature": "llm_temperature",
            "max_tokens": "llm_max_tokens",
            "timeout_seconds": "llm_timeout_seconds",
            "custom_instructions": "custom_instructions",
            "top_k": "default_search_limit",
            "threshold": "similarity_threshold",
            "search_timeout_seconds": "search_timeout_seconds",
            "metadata_filter": "metadata_filter",
            "embedding_model": "embedding_model",
            "embedding_dimension": "embedding_dimension",
            "embedding_timeout": "ollama_timeout_seconds",
            "infer": "infer",
            "min_importance": "min_importance",
            "min_confidence": "min_confidence",
            "max_memories_per_extraction": "max_memories_per_extraction",
            "user_messages_only": "user_messages_only",
            "deduplication_enabled": "deduplication_enabled",
            "deduplication_threshold": "deduplication_threshold",
            "contradiction_detection": "contradiction_detection",
            "auto_update_enabled": "auto_update_enabled",
            "auto_delete_enabled": "auto_delete_enabled",
            "default_ttl_days": "default_ttl_days",
            "max_memories_per_user": "max_memories_per_user",
            "exclude_expired_memories": "exclude_expired_memories",
            "audit_history_enabled": "audit_history_enabled",
        }
        for src_key, dst_field in mapping.items():
            if src_key in mem_cfg:
                updates[dst_field] = mem_cfg[src_key]

        if "allowed_memory_types" in mem_cfg and isinstance(mem_cfg["allowed_memory_types"], list):
            updates["allowed_memory_types"] = tuple(str(t) for t in mem_cfg["allowed_memory_types"])

        # Resolve Memory LLM model according to memory_llm_mode (inherit vs independent)
        resolved_mode = str(updates.get("memory_llm_mode", self.memory_llm_mode))
        if resolved_mode == "inherit":
            chat_model = runtime_config.get("model") or os.getenv("OPENROUTER_MODEL") or self.llm_model
            updates["llm_model"] = str(chat_model).strip()
        elif "llm_model" in mem_cfg and mem_cfg["llm_model"]:
            updates["llm_model"] = str(mem_cfg["llm_model"]).strip()

        return replace(self, **updates)

    def to_safe_snapshot(self) -> dict[str, Any]:
        """Return a non-secret configuration snapshot for Langfuse/trace observability."""
        return {
            "memory_backend": self.memory_backend,
            "mem0_collection_name": self.mem0_collection_name,
            "memory_system_base_url": self.memory_system_base_url,
            "extraction_frequency": self.extraction_frequency,
            "auto_extraction_enabled": self.auto_extraction_enabled,
            "auto_consolidation_enabled": self.auto_consolidation_enabled,
            "search_mode": self.search_mode,
            "memory_llm_mode": self.memory_llm_mode,
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "llm_temperature": self.llm_temperature,
            "llm_max_tokens": self.llm_max_tokens,
            "default_search_limit": self.default_search_limit,
            "similarity_threshold": self.similarity_threshold,
            "embedding_model": self.embedding_model,
            "embedding_dimension": self.embedding_dimension,
            "infer": self.infer,
            "min_importance": self.min_importance,
            "min_confidence": self.min_confidence,
            "max_memories_per_extraction": self.max_memories_per_extraction,
            "allowed_memory_types": list(self.allowed_memory_types),
            "user_messages_only": self.user_messages_only,
            "deduplication_enabled": self.deduplication_enabled,
            "deduplication_threshold": self.deduplication_threshold,
            "contradiction_detection": self.contradiction_detection,
            "auto_update_enabled": self.auto_update_enabled,
            "auto_delete_enabled": self.auto_delete_enabled,
            "default_ttl_days": self.default_ttl_days,
            "max_memories_per_user": self.max_memories_per_user,
            "exclude_expired_memories": self.exclude_expired_memories,
            "audit_history_enabled": self.audit_history_enabled,
        }
