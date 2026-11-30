"""FastAPI entrypoint for the Voice Agent Lab Insights Engine."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from insights_engine.agent.workflow import InsightsAgentWorkflow
from insights_engine.analytics.registry import AnalyticsRegistry
from insights_engine.analytics.topics.module import TopicsAnalyticsModule
from insights_engine.analytics.topics.sdk_adapter import LangfuseTopicsAdapter
from insights_engine.api.routes import router as insights_router
from insights_engine.config import InsightsSettings, load_settings
from insights_engine.jobs.worker import InsightsJobWorker
from insights_engine.storage.parquet_store import ParquetStore
from insights_engine.storage.postgres import InsightsRepository, create_repository

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@dataclass
class AppServices:
    settings: InsightsSettings
    repo: InsightsRepository
    parquet_store: ParquetStore
    adapter: LangfuseTopicsAdapter
    registry: AnalyticsRegistry
    topics_module: TopicsAnalyticsModule
    agent_workflow: InsightsAgentWorkflow
    worker: InsightsJobWorker


def create_app(
    *,
    settings: InsightsSettings | None = None,
    repo: InsightsRepository | None = None,
    adapter: LangfuseTopicsAdapter | None = None,
    llm_override: Any | None = None,
    embedder_override: Any | None = None,
    start_worker: bool = True,
) -> FastAPI:
    cfg = settings or load_settings()
    repository = repo or create_repository(cfg.database_url)
    parquet_store = ParquetStore(cfg.data_dir)
    topics_adapter = adapter or LangfuseTopicsAdapter(cfg)
    topics_module = TopicsAnalyticsModule(
        cfg,
        topics_adapter,
        parquet_store,
        embedder_override=embedder_override,
    )
    registry = AnalyticsRegistry()
    registry.register(topics_module)
    agent_workflow = InsightsAgentWorkflow(cfg, llm_override=llm_override)
    worker = InsightsJobWorker(
        settings=cfg,
        repo=repository,
        topics_module=topics_module,
        agent_workflow=agent_workflow,
    )
    services = AppServices(
        settings=cfg,
        repo=repository,
        parquet_store=parquet_store,
        adapter=topics_adapter,
        registry=registry,
        topics_module=topics_module,
        agent_workflow=agent_workflow,
        worker=worker,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.services = services
        if start_worker:
            worker.start()
        try:
            yield
        finally:
            if start_worker:
                await worker.stop()
            repository.close()

    app = FastAPI(
        title="Voice Agent Lab — Insights Engine",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.services = services
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:3000", "http://localhost:3000"],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.include_router(insights_router)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": "0.1.0", "modules": registry.list_modules()}

    return app


app = create_app()
