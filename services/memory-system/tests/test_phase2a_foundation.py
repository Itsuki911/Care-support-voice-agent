"""Phase 2-A integration tests: 6-schema Alembic, FastAPI Gateway, PG Outbox, and Redis store."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import secrets
import subprocess
import sys
import uuid

import httpx
import psycopg
import pytest
import redis

from agent_memory import (
    MemoryPostgresRepository,
    RedisMemoryStore,
    create_app,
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


def _ensure_memory_test_db() -> None:
    with psycopg.connect(ADMIN_BASE_DSN, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (MEMORY_TEST_DB,))
            if cur.fetchone() is None:
                cur.execute(f"CREATE DATABASE {MEMORY_TEST_DB}")


def _run_alembic(*args: str) -> None:
    env = dict(os.environ)
    env["MEMORY_DATABASE_URL"] = MEMORY_DB_DSN
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"alembic {args} failed:\n{proc.stdout}\n{proc.stderr}"


@pytest.fixture(scope="module")
def migrated_db():
    if not _pg_and_redis_ready():
        pytest.skip("Phase 0 Docker Postgres/Redis not running")
    _ensure_memory_test_db()
    _run_alembic("downgrade", "base")
    _run_alembic("upgrade", "head")
    yield MEMORY_DB_DSN


def test_alembic_six_schemas_roundtrip(migrated_db):
    with psycopg.connect(migrated_db) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT schema_name FROM information_schema.schemata
                WHERE schema_name IN ('identity','memory','conversation','runtime','queue','audit')
                ORDER BY schema_name
                """
            )
            schemas = [row[0] for row in cur.fetchall()]
    assert schemas == ["audit", "conversation", "identity", "memory", "queue", "runtime"]

    # Verify clean downgrade and re-upgrade
    _run_alembic("downgrade", "base")
    _run_alembic("upgrade", "head")


async def test_gateway_health_event_outbox_idempotency_and_user_isolation(migrated_db):
    pg_repo = MemoryPostgresRepository(migrated_db)
    redis_store = RedisMemoryStore(REDIS_URL)
    token = "mem-service-secret-test"
    app = create_app(pg_repo=pg_repo, redis_store=redis_store, service_token=token)
    transport = httpx.ASGITransport(app=app)

    sid = f"memsess-{secrets.token_hex(4)}"
    ev_id = str(uuid.uuid4())

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://mem.local") as client:
            # 1) Health checks
            assert (await client.get("/v1/health/live")).status_code == 200
            ready = await client.get("/v1/health/ready")
            assert ready.status_code == 200
            assert ready.json()["postgres"] is True
            assert ready.json()["redis"] is True

            # 2) Auth and user-scope enforcement
            ev_body = {
                "schema_version": 1,
                "event_id": ev_id,
                "event_type": "conversation.turn_committed",
                "user_id": "user-a",
                "session_id": sid,
                "agent_id": "care-voice-agent",
                "turn_id": "turn-1",
                "owner_epoch": 2,
                "sequence": 1,
                "config_version": "cfg-v1",
                "trace_id": "0123456789abcdef0123456789abcdef",
                "payload": {
                    "role": "user",
                    "content": "毎朝6時に公園を散歩しています",
                },
            }
            assert (await client.post("/v1/events", json=ev_body)).status_code == 401

            # Body user_id (user-a) != authenticated user (user-b) -> 403 + security audit event
            mismatch = await client.post(
                "/v1/events",
                json=ev_body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Authenticated-User-Id": "user-b",
                },
            )
            assert mismatch.status_code == 403

            # 3) Valid event ingress -> 202 Accepted + durable task + outbox
            auth_a = {
                "Authorization": f"Bearer {token}",
                "X-Authenticated-User-Id": "user-a",
            }
            resp1 = await client.post("/v1/events", json=ev_body, headers=auth_a)
            assert resp1.status_code == 202
            body1 = resp1.json()
            task_id = uuid.UUID(body1["data"]["task_id"])
            assert body1["data"]["deduplicated"] is False
            assert await pg_repo.count_outbox_pending(task_id) == 1

            # 4) Duplicate event_id -> idempotent 202 returning same task_id, still 1 outbox row
            resp2 = await client.post("/v1/events", json=ev_body, headers=auth_a)
            assert resp2.status_code == 202
            assert resp2.json()["data"]["task_id"] == str(task_id)
            assert resp2.json()["data"]["deduplicated"] is True
            assert await pg_repo.count_outbox_pending(task_id) == 1

            # 5) Stale owner_epoch (< 2) rejected with 409 Conflict
            stale_ev = dict(ev_body, event_id=str(uuid.uuid4()), owner_epoch=1, sequence=2)
            resp_stale = await client.post("/v1/events", json=stale_ev, headers=auth_a)
            assert resp_stale.status_code == 409

            # 6) Task status readable by user-a, hidden (404) from user-b
            t_a = await client.get(f"/v1/tasks/{task_id}", headers=auth_a)
            assert t_a.status_code == 200
            assert t_a.json()["data"]["status"] == "ACCEPTED"

            auth_b = {
                "Authorization": f"Bearer {token}",
                "X-Authenticated-User-Id": "user-b",
            }
            t_b = await client.get(f"/v1/tasks/{task_id}", headers=auth_b)
            assert t_b.status_code == 404

            # 7) Redis working memory scoped to user-a, hidden from user-b
            put_w = await client.put(
                f"/v1/sessions/{sid}/working",
                json={"epoch": 2, "revision": 1, "task_state": {"step": "confirm_time"}},
                headers=auth_a,
            )
            assert put_w.status_code == 200

            get_a = await client.get(f"/v1/sessions/{sid}/working", headers=auth_a)
            assert get_a.status_code == 200
            assert get_a.json()["data"]["task_state"] == {"step": "confirm_time"}

            get_b = await client.get(f"/v1/sessions/{sid}/working", headers=auth_b)
            assert get_b.status_code == 404
    finally:
        await redis_store.delete_session_keys(sid)
        await redis_store.close()
        await pg_repo.close()
