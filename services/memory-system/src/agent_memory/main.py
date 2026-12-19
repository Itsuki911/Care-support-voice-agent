"""Standalone runnable FastAPI + Outbox + Worker server for the Agent Memory System."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import os
import sys
from typing import Any
import uuid

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Pre-import psycopg.types.net before event loop starts (Windows psycopg 3 requirement)
import psycopg.types.net  # noqa: F401
import uvicorn

from agent_memory.adapters.pg_long_term_store import PostgresLongTermStore
from agent_memory.adapters.redis_store import RedisMemoryStore
from agent_memory.api.app import _to_canonical_memory_type, create_app
from agent_memory.graphs.write_graph import build_memory_write_graph
from agent_memory.repositories.postgres import MemoryPostgresRepository
from agent_memory.workers.outbox_publisher import OutboxPublisher
from agent_memory.workers.update_worker import (
    MemoryUpdateWorker,
    TaskExecutionResult,
)

logger = logging.getLogger("agent_memory.main")

DEFAULT_MEMORY_DB_URL = (
    "postgresql://sandbox_admin:sandbox_admin_dev_only@127.0.0.1:55432/agent_memory_test"
)
DEFAULT_MEMORY_REDIS_URL = "redis://127.0.0.1:56379/0"
DEFAULT_SERVICE_TOKEN = "dev-memory-token"


class LangGraphTaskProcessor:
    """Processes queued memory tasks using the LangGraph write workflow + PG registry."""

    def __init__(
        self,
        *,
        pg_repo: MemoryPostgresRepository,
        store: PostgresLongTermStore,
    ) -> None:
        self._pg = pg_repo
        self._store = store
        self._graph = build_memory_write_graph(store=store)

    async def process(
        self,
        task: dict[str, Any],
        *,
        operation_id: uuid.UUID,
        fence: int,
    ) -> TaskExecutionResult:
        del fence
        user_id = str(task["user_id"])
        task_id = str(task["id"])
        # Extract candidate text from linked conversation message if present
        candidate_text = ""
        memory_type = "semantic"
        importance = 0.65
        confidence = 0.85

        payload = task.get("payload") or {}
        if isinstance(payload, dict):
            candidate_text = str(payload.get("content") or payload.get("candidate_text") or "").strip()
            memory_type = _to_canonical_memory_type(str(payload.get("memory_type") or "semantic"))
            if "importance" in payload:
                importance = float(payload["importance"])
            if "confidence" in payload:
                confidence = float(payload["confidence"])

        if not candidate_text:
            return TaskExecutionResult(
                action="NOOP",
                reason_code="no_candidate_text",
                final_task_status="NOOP",
            )

        out = await self._graph.ainvoke(
            {
                "task_id": task_id,
                "operation_id": str(operation_id),
                "user_id": user_id,
                "candidate_text": candidate_text,
                "memory_type": memory_type,
                "importance": importance,
                "confidence": confidence,
                "requires_approval": False,
            }
        )
        if out.get("final_status") != "SUCCEEDED" or not out.get("mem0_id"):
            return TaskExecutionResult(
                action="NOOP",
                reason_code=str(out.get("reason_code") or "filtered_noop"),
                final_task_status="NOOP",
            )

        app_memory_id = uuid.UUID(str(out["app_memory_id"]))
        mem0_id = uuid.UUID(str(out["mem0_id"]))
        profile_id = await self._pg.ensure_embedding_profile(
            provider="local",
            model="hybrid_lexical_semantic",
            dimension=768,
            collection="mem0_long_term_v1",
        )
        await self._pg.register_memory_record(
            memory_id=app_memory_id,
            user_id=user_id,
            mem0_id=mem0_id,
            collection="mem0_long_term_v1",
            memory_type=str(out.get("memory_type") or "semantic"),
            embedding_profile_id=profile_id,
            importance=importance,
            confidence=confidence,
            state="ACTIVE",
            source_kind="conversation",
            generation_method="langgraph_worker",
        )
        return TaskExecutionResult(
            action="ADD",
            reason_code=str(out.get("reason_code") or "rule_accepted"),
            final_task_status="SUCCEEDED",
            provider_ref=str(mem0_id),
            change_summary={"app_memory_id": str(app_memory_id)},
        )


def build_runtime_app():
    db_url = os.getenv("MEMORY_DATABASE_URL") or DEFAULT_MEMORY_DB_URL
    redis_url = os.getenv("MEMORY_REDIS_URL") or DEFAULT_MEMORY_REDIS_URL
    service_token = os.getenv("MEMORY_SERVICE_TOKEN") or DEFAULT_SERVICE_TOKEN
    run_workers = os.getenv("MEMORY_RUN_WORKERS", "true").strip().lower() not in ("0", "false", "no")

    pg_repo = MemoryPostgresRepository(db_url)
    redis_store = RedisMemoryStore(redis_url)
    long_term_store = PostgresLongTermStore(db_url)
    publisher = OutboxPublisher(pg_repo=pg_repo, redis_url=redis_url)
    worker = MemoryUpdateWorker(
        pg_repo=pg_repo,
        redis_url=redis_url,
        consumer_name=f"memory-worker-{uuid.uuid4().hex[:8]}",
        processor=LangGraphTaskProcessor(pg_repo=pg_repo, store=long_term_store),
    )

    @asynccontextmanager
    async def lifespan(_app):
        await long_term_store.ensure_schema()
        stop_event = asyncio.Event()
        bg_tasks: list[asyncio.Task[Any]] = []

        async def _outbox_loop() -> None:
            while not stop_event.is_set():
                try:
                    await publisher.publish_once(limit=20)
                except Exception as exc:
                    logger.warning("Outbox publisher tick failed: %s", exc)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass

        async def _worker_loop() -> None:
            while not stop_event.is_set():
                try:
                    await worker.process_once(count=10, block_ms=200, reclaim_pending=True)
                except Exception as exc:
                    logger.warning("Memory update worker tick failed: %s", exc)
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        pass

        if run_workers:
            bg_tasks.append(asyncio.create_task(_outbox_loop(), name="memory-outbox-loop"))
            bg_tasks.append(asyncio.create_task(_worker_loop(), name="memory-worker-loop"))
            logger.info("Agent Memory System background workers started")

        try:
            yield
        finally:
            stop_event.set()
            for t in bg_tasks:
                t.cancel()
            if bg_tasks:
                await asyncio.gather(*bg_tasks, return_exceptions=True)
            await worker.close()
            await publisher.close()
            await redis_store.close()
            await long_term_store.close()
            await pg_repo.close()

    return create_app(
        pg_repo=pg_repo,
        redis_store=redis_store,
        long_term_store=long_term_store,
        service_token=service_token,
        lifespan=lifespan,
    )


app = build_runtime_app()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    host = os.getenv("MEMORY_SERVICE_HOST", "127.0.0.1")
    port = int(os.getenv("MEMORY_SERVICE_PORT", "8085"))
    config = uvicorn.Config(app, host=host, port=port, log_level="info", loop="none")
    server = uvicorn.Server(config)
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve())
    else:
        asyncio.run(server.serve())


if __name__ == "__main__":
    main()
