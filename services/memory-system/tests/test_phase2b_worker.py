"""Phase 2-B real PostgreSQL + Redis Streams pipeline, fencing, XAUTOCLAIM, and DLQ tests."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import secrets
import subprocess
import sys
import uuid

import psycopg
import pytest
import redis
import redis.asyncio as aioredis

from agent_memory import (
    MemoryEventEnvelope,
    MemoryEventType,
    MemoryPostgresRepository,
    MemoryUpdateWorker,
    OutboxPublisher,
    TaskExecutionResult,
)

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

SERVICE_ROOT = Path(__file__).resolve().parent.parent
ADMIN_BASE_DSN = os.getenv(
    "PHASE0_TEST_DB_ADMIN_URL",
    "postgresql://sandbox_admin:sandbox_admin_dev_only@127.0.0.1:55432/postgres",
)
MEMORY_TEST_DB = "agent_memory_test"
MEMORY_DB_DSN = os.getenv(
    "MEMORY_TEST_DATABASE_URL",
    f"postgresql://sandbox_admin:sandbox_admin_dev_only@127.0.0.1:55432/{MEMORY_TEST_DB}",
)
REDIS_URL = os.getenv("PHASE0_REDIS_URL", "redis://127.0.0.1:56379/0")


def _pg_and_redis_ready() -> bool:
    try:
        with psycopg.connect(ADMIN_BASE_DSN, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        r = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2)
        try:
            return bool(r.ping())
        finally:
            r.close()
    except Exception:
        return False


@pytest.fixture(scope="module")
def migrated_db():
    if not _pg_and_redis_ready():
        pytest.skip("Phase 0 Docker Postgres/Redis not running")
    with psycopg.connect(ADMIN_BASE_DSN, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (MEMORY_TEST_DB,))
            if cur.fetchone() is None:
                cur.execute(f"CREATE DATABASE {MEMORY_TEST_DB}")
    env = dict(os.environ, MEMORY_DATABASE_URL=MEMORY_DB_DSN)
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    yield MEMORY_DB_DSN


async def test_outbox_to_streams_worker_idempotency_and_audit(migrated_db):
    pg = MemoryPostgresRepository(migrated_db)
    stream_key = f"am:v1:streams:p2b_{secrets.token_hex(4)}"
    group = f"grp-{secrets.token_hex(3)}"
    user_id = f"user-p2b-{secrets.token_hex(4)}"
    sid = f"sess-p2b-{secrets.token_hex(4)}"

    calls: list[tuple[uuid.UUID, int]] = []

    class RecordingProcessor:
        async def process(self, task, *, operation_id, fence):
            calls.append((operation_id, fence))
            return TaskExecutionResult(
                action="ADD",
                reason_code="extracted_semantic_fact",
                final_task_status="SUCCEEDED",
                provider_ref=f"mem0-{uuid.uuid4().hex[:8]}",
                change_summary={"type": "semantic"},
            )

    publisher = OutboxPublisher(pg_repo=pg, redis_url=REDIS_URL, stream_key=stream_key)
    worker = MemoryUpdateWorker(
        pg_repo=pg,
        redis_url=REDIS_URL,
        consumer_name="worker-a",
        processor=RecordingProcessor(),
        stream_key=stream_key,
        consumer_group=group,
        claim_min_idle_ms=0,
    )
    r_client = aioredis.from_url(REDIS_URL, decode_responses=True)

    try:
        ev = MemoryEventEnvelope(
            event_type=MemoryEventType.TURN_COMMITTED,
            user_id=user_id,
            session_id=sid,
            owner_epoch=1,
            sequence=1,
            config_version="cfg-v1",
            payload={"role": "user", "content": "毎朝ラジオ体操をしています"},
        )
        task_id, _, _ = await pg.ingest_event_transactional(ev)
        assert await pg.count_outbox_pending(task_id) == 1

        # 1) Outbox -> Redis Streams
        published = await publisher.publish_once()
        assert published >= 1
        assert await pg.count_outbox_pending(task_id) == 0

        # 2) Worker processes task -> PG SUCCEEDED + audit + Redis XACK
        handled = await worker.process_once(reclaim_pending=False)
        assert handled >= 1
        expected_op_id = uuid.uuid5(uuid.NAMESPACE_URL, f"agent-memory:op:{task_id}")
        assert sum(1 for op_id, _ in calls if op_id == expected_op_id) == 1

        task_view = await pg.get_task(task_id=task_id, user_id=user_id)
        assert task_view is not None
        assert task_view.status == "SUCCEEDED"
        assert await pg.count_audit_history(user_id) == 1

        pending_info = await r_client.xpending(stream_key, group)
        assert pending_info["pending"] == 0

        # 3) Duplicate redelivery of same task_id is idempotently ACKed without re-running processor
        await r_client.xadd(
            stream_key,
            {"task_id": str(task_id), "event_id": str(ev.event_id), "schema_version": "1"},
        )
        await worker.process_once(reclaim_pending=False)
        assert sum(1 for op_id, _ in calls if op_id == expected_op_id) == 1
        assert (await r_client.xpending(stream_key, group))["pending"] == 0
    finally:
        await r_client.delete(stream_key)
        await r_client.aclose()
        await publisher.close()
        await worker.close()
        await pg.close()


async def test_xautoclaim_recovery_user_fencing_and_dlq_dead_transition(migrated_db):
    pg = MemoryPostgresRepository(migrated_db)
    stream_key = f"am:v1:streams:p2b_rec_{secrets.token_hex(4)}"
    group = f"grp-rec-{secrets.token_hex(3)}"
    user_id = f"user-rec-{secrets.token_hex(4)}"
    sid = f"sess-rec-{secrets.token_hex(4)}"
    r_client = aioredis.from_url(REDIS_URL, decode_responses=True)

    try:
        # 1) Verify per-user write lock exclusivity & monotonic fence
        ev = MemoryEventEnvelope(
            event_type=MemoryEventType.SESSION_ENDED,
            user_id=user_id,
            session_id=sid,
            owner_epoch=1,
            sequence=1,
            config_version="cfg-v1",
        )
        task_id, _, _ = await pg.ingest_event_transactional(ev)

        f1 = await pg.acquire_user_write_lock(user_id=user_id, holder="worker-1", lease_seconds=30)
        assert f1 == 1
        # Different holder cannot acquire while lease is active
        assert await pg.acquire_user_write_lock(user_id=user_id, holder="worker-2", lease_seconds=30) is None
        assert await pg.release_user_write_lock(user_id=user_id, holder="worker-1", fence=1) is True

        f2 = await pg.acquire_user_write_lock(user_id=user_id, holder="worker-2", lease_seconds=30)
        assert f2 == 2
        await pg.release_user_write_lock(user_id=user_id, holder="worker-2", fence=2)

        # 2) Simulate Consumer-1 reading message and crashing before XACK -> Consumer-2 XAUTOCLAIMs
        await r_client.xgroup_create(stream_key, group, id="0", mkstream=True)
        await r_client.xadd(
            stream_key,
            {"task_id": str(task_id), "event_id": str(ev.event_id), "schema_version": "1"},
        )
        # Consumer-1 reads without ACK
        read_c1 = await r_client.xreadgroup(group, "crashed-worker-1", {stream_key: ">"}, count=1)
        assert len(read_c1) == 1

        # Consumer-2 fails twice (max_attempts=2) -> RETRY_WAIT then DEAD + ACK
        class AlwaysFailProcessor:
            async def process(self, task, *, operation_id, fence):
                raise RuntimeError("simulated_mem0_outage")

        worker2 = MemoryUpdateWorker(
            pg_repo=pg,
            redis_url=REDIS_URL,
            consumer_name="recovery-worker-2",
            processor=AlwaysFailProcessor(),
            stream_key=stream_key,
            consumer_group=group,
            max_attempts=2,
            claim_min_idle_ms=0,
        )
        try:
            # Attempt 1 via XAUTOCLAIM -> RETRY_WAIT (remains pending)
            await worker2.process_once(reclaim_pending=True)
            t1 = await pg.get_task(task_id=task_id, user_id=user_id)
            assert t1 is not None and t1.status == "RETRY_WAIT" and t1.attempt == 1
            assert (await r_client.xpending(stream_key, group))["pending"] == 1

            # Attempt 2 via XAUTOCLAIM -> DEAD (DLQ) and ACKed
            await worker2.process_once(reclaim_pending=True)
            t2 = await pg.get_task(task_id=task_id, user_id=user_id)
            assert t2 is not None and t2.status == "DEAD" and t2.attempt == 2
            assert t2.error_code == "RuntimeError"
            assert (await r_client.xpending(stream_key, group))["pending"] == 0
        finally:
            await worker2.close()
    finally:
        await r_client.delete(stream_key)
        await r_client.aclose()
        await pg.close()
