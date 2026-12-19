"""Integration tests for PostgresLongTermStore and /v1/memories CRUD + RRF search."""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import httpx
import psycopg
import pytest
import redis

from agent_memory.adapters.pg_long_term_store import PostgresLongTermStore
from agent_memory.adapters.redis_store import RedisMemoryStore
from agent_memory.api.app import create_app
from agent_memory.repositories.postgres import MemoryPostgresRepository

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

MEMORY_DB_DSN = os.getenv(
    "MEMORY_TEST_DATABASE_URL",
    "postgresql://sandbox_admin:sandbox_admin_dev_only@127.0.0.1:55432/agent_memory_test",
)
REDIS_URL = os.getenv("PHASE0_REDIS_URL", "redis://127.0.0.1:56379/0")


def _infra_ready() -> bool:
    try:
        with psycopg.connect(MEMORY_DB_DSN, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        r = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2)
        try:
            return bool(r.ping())
        finally:
            r.close()
    except Exception:
        return False


@pytest.mark.asyncio
async def test_pg_long_term_crud_and_hybrid_search():
    if not _infra_ready():
        pytest.skip("Test PG or Redis is not running")

    pg_repo = MemoryPostgresRepository(MEMORY_DB_DSN)
    redis_store = RedisMemoryStore(REDIS_URL)
    pg_store = PostgresLongTermStore(MEMORY_DB_DSN)
    await pg_store.ensure_schema()

    token = "test-memory-crud-token"
    app = create_app(
        pg_repo=pg_repo,
        redis_store=redis_store,
        long_term_store=pg_store,
        service_token=token,
    )

    user_a = f"user-a-{uuid.uuid4().hex[:8]}"
    user_b = f"user-b-{uuid.uuid4().hex[:8]}"
    headers_a = {"Authorization": f"Bearer {token}", "X-Authenticated-User-Id": user_a}
    headers_b = {"Authorization": f"Bearer {token}", "X-Authenticated-User-Id": user_b}

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Secret content must be rejected (422)
            bad = await client.post(
                "/v1/memories",
                headers=headers_a,
                json={"content": "私のパスワードは 12345 です", "memory_type": "fact"},
            )
            assert bad.status_code == 422

            # 2. Create memory for user A
            created = await client.post(
                "/v1/memories",
                headers=headers_a,
                json={
                    "content": "抹茶ラテが好きで、毎週土曜に近所のカフェへ行く",
                    "memory_type": "preference",
                    "source_session_id": "sess-crud-1",
                },
            )
            assert created.status_code == 201
            mem_data = created.json()["data"]
            mem_id = mem_data["id"]
            assert mem_data["memory_type"] == "preference"

            # 3. User B cannot see User A's memory
            other_get = await client.get(f"/v1/memories/{mem_id}", headers=headers_b)
            assert other_get.status_code == 404

            # 4. List + RRF Search returns User A's memory
            listed = await client.get("/v1/memories", headers=headers_a)
            assert listed.status_code == 200
            assert listed.json()["data"]["count"] >= 1

            searched = await client.post(
                "/v1/memories/search",
                headers=headers_a,
                json={"session_id": "sess-crud-1", "query": "抹茶ラテ", "top_k": 5},
            )
            assert searched.status_code == 200
            hits = searched.json()["data"]["items"]
            assert any(h["id"] == mem_id for h in hits)

            # 5. Update + Delete
            patched = await client.patch(
                f"/v1/memories/{mem_id}",
                headers=headers_a,
                json={"content": "ほうじ茶ラテも好きになった"},
            )
            assert patched.status_code == 200
            assert "ほうじ茶ラテ" in patched.json()["data"]["content"]

            deleted = await client.delete(f"/v1/memories/{mem_id}", headers=headers_a)
            assert deleted.status_code == 200
            after_del = await client.get(f"/v1/memories/{mem_id}", headers=headers_a)
            assert after_del.status_code == 404
    finally:
        await redis_store.close()
        await pg_store.close()
        await pg_repo.close()
