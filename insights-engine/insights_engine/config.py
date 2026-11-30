"""Configuration management for insights-engine.

Falls back to ../Test-LiveKit/.env for shared credentials (Langfuse, PostgreSQL, OpenRouter)
without ever exposing secret values in API responses or LLM prompts.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_ROOT = Path(__file__).resolve().parents[1]
TEST_LIVEKIT_DIR = REPO_ROOT / "Test-LiveKit"


def _load_merged_env() -> dict[str, str]:
    merged: dict[str, str] = {}
    for candidate in [
        TEST_LIVEKIT_DIR / ".env",
        ENGINE_ROOT / ".env",
    ]:
        if candidate.is_file():
            for k, v in dotenv_values(candidate).items():
                if v is not None:
                    merged[k] = v.strip().strip('"').strip("'")
    for k, v in os.environ.items():
        merged[k] = v.strip().strip('"').strip("'")
    return merged


def _normalize_pg_url(raw: str | None) -> str:
    if not raw:
        return ""
    if raw.startswith("postgresql+psycopg://"):
        return raw.replace("postgresql+psycopg://", "postgresql://", 1)
    return raw


class InsightsSettings(BaseModel):
    """Runtime settings for the Insights engine."""

    # Langfuse Cloud (read-only)
    langfuse_base_url: str = "https://jp.cloud.langfuse.com"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_project_id: str = ""
    langfuse_sdk_version: str = "3.14.5"

    # Storage
    database_url: str = ""
    data_dir: Path = ENGINE_ROOT / "data"

    # Server
    host: str = "127.0.0.1"
    port: int = 8010

    # Topics Sync & Scatter
    coordinate_source: Literal["auto", "native", "local_umap", "unavailable"] = "auto"
    embedding_provider: Literal["ollama", "openrouter", "openai", "none"] = "ollama"
    embedding_model: str = "embeddinggemma-2:270m"
    ollama_base_url: str = "http://127.0.0.1:11434"
    embedding_batch_size: int = 32
    umap_n_neighbors: int = 10
    umap_min_dist: float = 0.15
    umap_random_seed: int = 42
    max_scatter_points: int = 500
    min_umap_samples: int = 4

    # Insights LLM (independent from Langfuse Cloud Topics models)
    llm_model: str = "anthropic/claude-haiku-5.5"
    llm_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: str = ""
    llm_temperature: float = 0.2
    llm_max_output_tokens: int = 2500
    llm_max_tool_calls: int = 6
    llm_max_iterations: int = 5
    llm_timeout_seconds: float = 60.0

    # Limits & Privacy
    max_traces_per_run: int = 1000
    page_size: int = 100
    run_timeout_seconds: int = 300
    job_poll_interval_seconds: float = 1.5
    allow_external_summary_llm: bool = True
    retention_days: int = 30
    excluded_trace_names: list[str] = Field(
        default_factory=lambda: ["insights_agent", "insights_report", "insights-engine"]
    )
    excluded_environments: list[str] = Field(
        default_factory=lambda: ["insights-internal"]
    )

    @property
    def langfuse_configured(self) -> bool:
        return bool(self.langfuse_base_url and self.langfuse_public_key and self.langfuse_secret_key)

    @property
    def llm_configured(self) -> bool:
        return bool(self.openrouter_api_key and self.llm_model and self.allow_external_summary_llm)

    def public_summary(self) -> dict[str, object]:
        """Return non-secret configuration safe for API responses and UI display."""
        return {
            "langfuse_base_url": self.langfuse_base_url,
            "langfuse_configured": self.langfuse_configured,
            "langfuse_sdk_version": self.langfuse_sdk_version,
            "coordinate_source": self.coordinate_source,
            "embedding_provider": self.embedding_provider,
            "embedding_model": self.embedding_model,
            "umap_n_neighbors": self.umap_n_neighbors,
            "umap_random_seed": self.umap_random_seed,
            "max_scatter_points": self.max_scatter_points,
            "llm_model": self.llm_model,
            "llm_configured": self.llm_configured,
            "llm_max_output_tokens": self.llm_max_output_tokens,
            "llm_max_tool_calls": self.llm_max_tool_calls,
            "llm_max_iterations": self.llm_max_iterations,
            "max_traces_per_run": self.max_traces_per_run,
            "retention_days": self.retention_days,
            "database_configured": bool(self.database_url),
        }


def load_settings() -> InsightsSettings:
    env = _load_merged_env()

    def _get(key: str, default: str = "") -> str:
        return env.get(key, default)

    def _int(key: str, default: int) -> int:
        raw = env.get(key)
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    def _float(key: str, default: float) -> float:
        raw = env.get(key)
        if not raw:
            return default
        try:
            return float(raw)
        except ValueError:
            return default

    def _bool(key: str, default: bool) -> bool:
        raw = env.get(key)
        if raw is None or raw == "":
            return default
        return raw.lower() in {"1", "true", "yes", "on"}

    db_url = _normalize_pg_url(_get("INSIGHTS_DATABASE_URL") or _get("DATABASE_URL"))
    data_dir_raw = _get("INSIGHTS_DATA_DIR")
    data_dir = Path(data_dir_raw).expanduser() if data_dir_raw else (ENGINE_ROOT / "data")
    if not data_dir.is_absolute():
        data_dir = (ENGINE_ROOT / data_dir).resolve()

    coord_src = _get("INSIGHTS_COORDINATE_SOURCE", "auto")
    if coord_src not in ("auto", "native", "local_umap", "unavailable"):
        coord_src = "auto"

    emb_provider = _get("INSIGHTS_EMBEDDING_PROVIDER", "ollama")
    if emb_provider not in ("ollama", "openrouter", "openai", "none"):
        emb_provider = "ollama"

    return InsightsSettings(
        langfuse_base_url=_get("LANGFUSE_BASE_URL") or _get("LANGFUSE_HOST") or "https://jp.cloud.langfuse.com",
        langfuse_public_key=_get("LANGFUSE_PUBLIC_KEY"),
        langfuse_secret_key=_get("LANGFUSE_SECRET_KEY"),
        langfuse_project_id=_get("INSIGHTS_LANGFUSE_PROJECT_ID"),
        database_url=db_url,
        data_dir=data_dir,
        host=_get("INSIGHTS_HOST", "127.0.0.1"),
        port=_int("INSIGHTS_PORT", 8010),
        coordinate_source=coord_src,  # type: ignore[arg-type]
        embedding_provider=emb_provider,  # type: ignore[arg-type]
        embedding_model=_get("INSIGHTS_EMBEDDING_MODEL") or _get("EMBEDDING_MODEL") or "embeddinggemma-2:270m",
        ollama_base_url=_get("INSIGHTS_OLLAMA_BASE_URL") or _get("OLLAMA_BASE_URL") or "http://127.0.0.1:11434",
        embedding_batch_size=_int("INSIGHTS_EMBEDDING_BATCH_SIZE", 32),
        umap_n_neighbors=_int("INSIGHTS_UMAP_N_NEIGHBORS", 10),
        umap_random_seed=_int("INSIGHTS_UMAP_RANDOM_SEED", 42),
        max_scatter_points=_int("INSIGHTS_MAX_SCATTER_POINTS", 500),
        llm_model=_get("INSIGHTS_LLM_MODEL") or _get("OPENROUTER_MODEL") or "anthropic/claude-haiku-5.5",
        llm_base_url=_get("INSIGHTS_LLM_BASE_URL", "https://openrouter.ai/api/v1"),
        openrouter_api_key=_get("OPENROUTER_API_KEY"),
        llm_temperature=_float("INSIGHTS_LLM_TEMPERATURE", 0.2),
        llm_max_output_tokens=_int("INSIGHTS_LLM_MAX_OUTPUT_TOKENS", 2500),
        llm_max_tool_calls=_int("INSIGHTS_LLM_MAX_TOOL_CALLS", 6),
        llm_max_iterations=_int("INSIGHTS_LLM_MAX_ITERATIONS", 5),
        max_traces_per_run=_int("INSIGHTS_MAX_TRACES_PER_RUN", 1000),
        run_timeout_seconds=_int("INSIGHTS_RUN_TIMEOUT_SECONDS", 300),
        job_poll_interval_seconds=_float("INSIGHTS_JOB_POLL_INTERVAL_SECONDS", 1.5),
        allow_external_summary_llm=_bool("INSIGHTS_ALLOW_EXTERNAL_SUMMARY_LLM", True),
        retention_days=_int("INSIGHTS_RETENTION_DAYS", 30),
    )


@lru_cache(maxsize=1)
def get_settings() -> InsightsSettings:
    return load_settings()
