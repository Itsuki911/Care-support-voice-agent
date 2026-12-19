"""Dedicated single-worker Redis Streams consumer with PG fencing, idempotency, and XAUTOCLAIM recovery."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Protocol
import uuid

import redis.asyncio as aioredis
from redis.exceptions import ResponseError

from agent_memory.repositories.postgres import MemoryPostgresRepository
from agent_memory.workers.outbox_publisher import DEFAULT_STREAM_KEY

logger = logging.getLogger("agent_memory.update_worker")

DEFAULT_CONSUMER_GROUP = "memory-update-v1"
TERMINAL_TASK_STATES = frozenset({"SUCCEEDED", "NOOP", "DEAD", "CANCELLED"})


@dataclass(frozen=True)
class TaskExecutionResult:
    action: str  # ADD | UPDATE | MERGE | DELETE | NOOP
    reason_code: str
    final_task_status: str = "SUCCEEDED"  # SUCCEEDED | NOOP
    provider_ref: str | None = None
    change_summary: dict[str, Any] | None = None


class MemoryTaskProcessor(Protocol):
    async def process(self, task: dict[str, Any], *, operation_id: uuid.UUID, fence: int) -> TaskExecutionResult:
        ...


class NoopTaskProcessor:
    """Default safe processor for Phase 2-B before LangGraph + Mem0 wiring in Phase 2-C."""

    async def process(
        self,
        task: dict[str, Any],
        *,
        operation_id: uuid.UUID,
        fence: int,
    ) -> TaskExecutionResult:
        del task, operation_id, fence
        return TaskExecutionResult(
            action="NOOP",
            reason_code="no_memory_change",
            final_task_status="NOOP",
        )


class MemoryUpdateWorker:
    """Consumes `am:v1:streams:update`, enforces per-user PG write locks, and ACKs only after PG commit."""

    def __init__(
        self,
        *,
        pg_repo: MemoryPostgresRepository,
        redis_url: str,
        consumer_name: str,
        processor: MemoryTaskProcessor | None = None,
        stream_key: str = DEFAULT_STREAM_KEY,
        consumer_group: str = DEFAULT_CONSUMER_GROUP,
        lease_seconds: int = 30,
        max_attempts: int = 3,
        claim_min_idle_ms: int = 60_000,
    ) -> None:
        self._pg = pg_repo
        self._redis = aioredis.from_url(redis_url, decode_responses=True)
        self._consumer_name = consumer_name
        self._processor = processor or NoopTaskProcessor()
        self._stream_key = stream_key
        self._group = consumer_group
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts
        self._claim_min_idle_ms = claim_min_idle_ms

    async def ensure_group(self) -> None:
        try:
            await self._redis.xgroup_create(
                self._stream_key,
                self._group,
                id="0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def process_once(
        self,
        *,
        count: int = 10,
        block_ms: int = 50,
        reclaim_pending: bool = True,
    ) -> int:
        """Process reclaimed pending entries and newly arrived stream entries."""
        await self.ensure_group()
        handled = 0

        if reclaim_pending:
            _, claimed, _ = await self._redis.xautoclaim(
                self._stream_key,
                self._group,
                self._consumer_name,
                min_idle_time=self._claim_min_idle_ms,
                start_id="0-0",
                count=count,
            )
            for msg_id, fields in claimed:
                await self._handle_stream_entry(msg_id, fields)
                handled += 1

        batches = await self._redis.xreadgroup(
            self._group,
            self._consumer_name,
            {self._stream_key: ">"},
            count=count,
            block=block_ms,
        )
        for _stream, entries in batches:
            for msg_id, fields in entries:
                await self._handle_stream_entry(msg_id, fields)
                handled += 1
        return handled

    async def _handle_stream_entry(self, msg_id: str, fields: dict[str, str]) -> None:
        raw_task_id = fields.get("task_id")
        if not raw_task_id:
            await self._redis.xack(self._stream_key, self._group, msg_id)
            return

        task_id = uuid.UUID(raw_task_id)
        task = await self._pg.get_task_for_worker(task_id)
        if task is None or task["status"] in TERMINAL_TASK_STATES:
            # Idempotent ACK: already terminal in PostgreSQL (Design Section 11)
            await self._redis.xack(self._stream_key, self._group, msg_id)
            return

        user_id = str(task["user_id"])
        fence = await self._pg.acquire_user_write_lock(
            user_id=user_id,
            holder=self._consumer_name,
            lease_seconds=self._lease_seconds,
        )
        if fence is None:
            # Another worker currently holds the per-user lock; leave pending for retry
            return

        try:
            started = await self._pg.mark_task_running(
                task_id=task_id,
                owner_token=fence,
                lease_seconds=self._lease_seconds,
            )
            if not started:
                await self._redis.xack(self._stream_key, self._group, msg_id)
                return

            # Deterministic stable operation_id per task attempt for idempotent ledger/audit
            op_id = uuid.uuid5(uuid.NAMESPACE_URL, f"agent-memory:op:{task_id}")
            await self._pg.record_operation_intent(
                operation_id=op_id,
                task_id=task_id,
                user_id=user_id,
                action="PROCESS",
            )

            result = await self._processor.process(task, operation_id=op_id, fence=fence)

            # Commit terminal state + audit in PG BEFORE sending Redis XACK
            await self._pg.complete_task_and_audit(
                operation_id=op_id,
                task_id=task_id,
                user_id=user_id,
                action=result.action,
                reason_code=result.reason_code,
                final_task_status=result.final_task_status,
                provider_ref=result.provider_ref,
                change_summary=result.change_summary,
            )
            await self._redis.xack(self._stream_key, self._group, msg_id)
        except Exception as exc:
            logger.warning("Task %s failed on attempt: %s", task_id, exc)
            next_status = await self._pg.fail_task_with_retry_or_dead(
                task_id=task_id,
                error_code=type(exc).__name__,
                max_attempts=self._max_attempts,
            )
            if next_status == "DEAD":
                # Terminal DLQ -> ACK stream message so it no longer blocks pending list
                await self._redis.xack(self._stream_key, self._group, msg_id)
        finally:
            await self._pg.release_user_write_lock(
                user_id=user_id,
                holder=self._consumer_name,
                fence=fence,
            )

    async def close(self) -> None:
        await self._redis.aclose()
