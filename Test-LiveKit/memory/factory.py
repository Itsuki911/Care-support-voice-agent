"""Composition root for wiring PostgresMemoryService / Mem0MemoryService, MemoryManager, and Worker."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from database.config import MemorySettings
from database.connection import DatabaseManager
from memory.interfaces.memory_service import BaseMemoryService
from memory.observability import NOOP_TRACER, MemoryTracer
from memory.providers.llm_extractor import OpenRouterMemoryLLM
from memory.providers.ollama_embedding import OllamaEmbeddingProvider
from memory.repositories.postgres_repository import PostgresMemoryRepository
from memory.services.consolidation import MemoryConsolidationService
from memory.services.extraction import MemoryExtractionService
from memory.services.mem0_memory_service import Mem0MemoryService
from memory.services.memory_manager import MemoryManager, PostgresMemoryService
from memory.services.memory_system_service import MemorySystemService
from memory.services.retrieval import MemoryRetrievalService
from workers.memory_worker import MemoryBackgroundWorker


@dataclass
class MemoryRuntime:
    settings: MemorySettings
    db: DatabaseManager
    repository: PostgresMemoryRepository
    embedding_provider: OllamaEmbeddingProvider
    llm: OpenRouterMemoryLLM
    service: BaseMemoryService
    manager: MemoryManager
    worker: MemoryBackgroundWorker
    tracer: MemoryTracer = NOOP_TRACER

    @property
    def backend(self) -> str:
        return self.settings.memory_backend

    async def close(self, *, drain_timeout: float = 20.0) -> None:
        await self.worker.stop(drain_timeout=drain_timeout)
        close_fn = getattr(self.service, "close", None)
        if callable(close_fn):
            await close_fn()
        await self.db.close()


def create_memory_runtime(
    settings: MemorySettings | None = None,
    *,
    runtime_config: dict[str, Any] | None = None,
    tracer: MemoryTracer | None = None,
    mem0_client: Any | None = None,
) -> MemoryRuntime:
    """Build a local PostgreSQL + pgvector memory runtime (Legacy Postgres or Mem0 OSS)."""
    if settings is not None:
        cfg = settings.with_runtime_overrides(runtime_config) if runtime_config else settings
    else:
        cfg = MemorySettings.from_env(runtime_config=runtime_config)

    active_tracer = tracer or NOOP_TRACER
    db = DatabaseManager(cfg.database_url)
    repository = PostgresMemoryRepository(db)
    embedding_provider = OllamaEmbeddingProvider(
        base_url=cfg.ollama_base_url,
        model=cfg.embedding_model,
        dimension=cfg.embedding_dimension,
        timeout_seconds=cfg.ollama_timeout_seconds,
    )
    llm = OpenRouterMemoryLLM(
        api_key=cfg.llm_api_key,
        model=cfg.llm_model,
        base_url=cfg.llm_base_url,
        temperature=cfg.llm_temperature,
        max_tokens=cfg.llm_max_tokens,
        timeout_seconds=cfg.llm_timeout_seconds,
        custom_instructions=cfg.custom_instructions,
        tracer=active_tracer,
    )
    extraction = MemoryExtractionService(extractor=llm, tracer=active_tracer)

    service: BaseMemoryService
    if cfg.memory_backend == "memory_system":
        retrieval = MemoryRetrievalService(
            repository=repository,
            embedding_provider=embedding_provider,
            default_limit=cfg.default_search_limit,
            default_min_similarity=cfg.similarity_threshold,
            tracer=active_tracer,
        )
        consolidation = MemoryConsolidationService(
            repository=repository,
            embedding_provider=embedding_provider,
            consolidator=llm,
            tracer=active_tracer,
        )
        fallback_pg = PostgresMemoryService(
            repository=repository,
            embedding_provider=embedding_provider,
            retrieval_service=retrieval,
            extraction_service=extraction,
            consolidation_service=consolidation,
            tracer=active_tracer,
        )
        service = MemorySystemService(
            settings=cfg,
            extraction_service=extraction,
            fallback_service=fallback_pg,
            tracer=active_tracer,
        )
    elif cfg.memory_backend == "mem0":
        service = Mem0MemoryService(
            settings=cfg,
            db=db,
            repository=repository,
            extraction_service=extraction,
            consolidator=llm,
            mem0_client=mem0_client,
            tracer=active_tracer,
        )
    else:
        retrieval = MemoryRetrievalService(
            repository=repository,
            embedding_provider=embedding_provider,
            default_limit=cfg.default_search_limit,
            default_min_similarity=cfg.similarity_threshold,
            tracer=active_tracer,
        )
        consolidation = MemoryConsolidationService(
            repository=repository,
            embedding_provider=embedding_provider,
            consolidator=llm,
            tracer=active_tracer,
        )
        service = PostgresMemoryService(
            repository=repository,
            embedding_provider=embedding_provider,
            retrieval_service=retrieval,
            extraction_service=extraction,
            consolidation_service=consolidation,
            tracer=active_tracer,
        )

    manager = MemoryManager(service)
    worker = MemoryBackgroundWorker(manager, tracer=active_tracer)
    return MemoryRuntime(
        settings=cfg,
        db=db,
        repository=repository,
        embedding_provider=embedding_provider,
        llm=llm,
        service=service,
        manager=manager,
        worker=worker,
        tracer=active_tracer,
    )
