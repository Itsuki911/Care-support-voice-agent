"""Phase 2-C tests: LangGraph PG checkpointer interrupt/resume, RRF hybrid search, and approvals."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
import subprocess
import sys
import uuid

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
import psycopg
import pytest
import redis

from agent_memory import (
    InMemoryLongTermStore,
    MemoryEventEnvelope,
    MemoryEventType,
    MemoryPostgresRepository,
    RedisMemoryStore,
    build_memory_write_graph,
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


async def test_langgraph_postgres_checkpointer_interrupt_resume_and_secret_filter(migrated_db):
    """Real PostgreSQL AsyncPostgresSaver PoC + policy filter + approval interrupt/resume."""
    store = InMemoryLongTermStore()

    async with AsyncPostgresSaver.from_conn_string(migrated_db) as checkpointer:
        await checkpointer.setup()
        graph = build_memory_write_graph(store=store, checkpointer=checkpointer)

        # 1) Secret/credential candidate is blocked by policy filter (NOOP, zero side effects)
        res_secret = await graph.ainvoke(
            {
                "task_id": str(uuid.uuid4()),
                "operation_id": str(uuid.uuid4()),
                "user_id": "user-lg",
                "candidate_text": "銀行の暗証番号は1234です",
                "memory_type": "semantic",
            },
            config={"configurable": {"thread_id": f"th-sec-{secrets.token_hex(4)}"}},
        )
        assert res_secret["final_status"] == "NOOP"
        assert res_secret["reason_code"] == "forbidden_secret_attribute"
        assert res_secret.get("mem0_id") is None

        # 2) Procedural memory triggers LangGraph interrupt and persists checkpoint in PostgreSQL
        thread_id = f"th-proc-{secrets.token_hex(4)}"
        op_id = str(uuid.uuid4())
        cfg = {"configurable": {"thread_id": thread_id}}

        interrupted = await graph.ainvoke(
            {
                "task_id": str(uuid.uuid4()),
                "operation_id": op_id,
                "user_id": "user-lg",
                "candidate_text": "服薬リマインダーは毎朝8時に通知する手順",
                "memory_type": "procedural",
            },
            config=cfg,
        )
        assert "__interrupt__" in interrupted
        assert interrupted.get("mem0_id") is None

        # 3) Re-compile graph from scratch using same PG checkpointer & resume with approval=True
        graph_restarted = build_memory_write_graph(store=store, checkpointer=checkpointer)
        resumed = await graph_restarted.ainvoke(
            Command(resume={"approved": True}),
            config=cfg,
        )
        assert resumed["final_status"] == "SUCCEEDED"
        assert resumed["approval_decision"] == "APPROVED"
        assert resumed.get("mem0_id") is not None

        # 4) Rejection path produces NOOP with zero store write
        thread_rej = f"th-rej-{secrets.token_hex(4)}"
        cfg_rej = {"configurable": {"thread_id": thread_rej}}
        await graph.ainvoke(
            {
                "task_id": str(uuid.uuid4()),
                "operation_id": str(uuid.uuid4()),
                "user_id": "user-lg",
                "candidate_text": "重要手順の削除案",
                "memory_type": "procedural",
            },
            config=cfg_rej,
        )
        rejected = await graph.ainvoke(Command(resume={"approved": False}), config=cfg_rej)
        assert rejected["final_status"] == "NOOP"
        assert rejected["approval_decision"] == "REJECTED"
        assert rejected.get("mem0_id") is None


async def test_hybrid_search_expiry_isolation_timeout_degradation_and_approval_api(migrated_db):
    pg = MemoryPostgresRepository(migrated_db)
    redis_store = RedisMemoryStore(REDIS_URL)
    lt_store = InMemoryLongTermStore()
    token = "phase2c-token"
    app = create_app(
        pg_repo=pg,
        redis_store=redis_store,
        long_term_store=lt_store,
        service_token=token,
    )
    transport = httpx.ASGITransport(app=app)

    user_a = f"user-a-{secrets.token_hex(4)}"
    user_b = f"user-b-{secrets.token_hex(4)}"
    col = f"col_{secrets.token_hex(4)}"

    try:
        profile_id = await pg.ensure_embedding_profile(collection=col)

        # Register 3 memories: (1) active for user-a, (2) expired for user-a, (3) active for user-b
        m_active_app = uuid.uuid4()
        m_active_mem0 = await lt_store.add_memory(
            user_id=user_a,
            text="毎朝6時に近所の公園を散歩するのが好き",
            memory_type="semantic",
            operation_id=uuid.uuid4(),
            app_memory_id=m_active_app,
        )
        await pg.register_memory_record(
            memory_id=m_active_app,
            user_id=user_a,
            mem0_id=m_active_mem0,
            collection=col,
            memory_type="semantic",
            embedding_profile_id=profile_id,
            importance=0.9,
        )

        m_expired_app = uuid.uuid4()
        m_expired_mem0 = await lt_store.add_memory(
            user_id=user_a,
            text="古い公園の散歩メモ（期限切れ）",
            memory_type="episodic",
            operation_id=uuid.uuid4(),
            app_memory_id=m_expired_app,
        )
        await pg.register_memory_record(
            memory_id=m_expired_app,
            user_id=user_a,
            mem0_id=m_expired_mem0,
            collection=col,
            memory_type="episodic",
            embedding_profile_id=profile_id,
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )

        m_other_app = uuid.uuid4()
        m_other_mem0 = await lt_store.add_memory(
            user_id=user_b,
            text="別ユーザーの公園散歩の秘密",
            memory_type="semantic",
            operation_id=uuid.uuid4(),
            app_memory_id=m_other_app,
        )
        await pg.register_memory_record(
            memory_id=m_other_app,
            user_id=user_b,
            mem0_id=m_other_mem0,
            collection=col,
            memory_type="semantic",
            embedding_profile_id=profile_id,
        )

        auth_a = {"Authorization": f"Bearer {token}", "X-Authenticated-User-Id": user_a}
        async with httpx.AsyncClient(transport=transport, base_url="http://mem.local") as client:
            # 1) Hybrid search returns ONLY active user-a memory (0 expired, 0 cross-user leak)
            res = await client.post(
                "/v1/memories/search",
                json={"session_id": "s-search", "query": "公園 散歩", "top_k": 5, "deadline_ms": 1000},
                headers=auth_a,
            )
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["degraded"] is False
            assert len(data["items"]) == 1
            assert data["items"][0]["id"] == str(m_active_app)
            assert "毎朝6時" in data["context"]

            # 2) Search timeout triggers safe degradation (degraded=True, items=[], HTTP 200)
            lt_store.artificial_delay_seconds = 0.15
            res_slow = await client.post(
                "/v1/memories/search",
                json={"session_id": "s-search", "query": "公園", "top_k": 5, "deadline_ms": 20},
                headers=auth_a,
            )
            assert res_slow.status_code == 200
            assert res_slow.json()["status"] == "degraded"
            assert res_slow.json()["data"]["degraded"] is True
            assert res_slow.json()["data"]["items"] == []
            lt_store.artificial_delay_seconds = 0.0

            # 3) Approval decision API: request_hash mismatch -> 409, valid -> 200
            ev = MemoryEventEnvelope(
                event_type=MemoryEventType.MEMORY_UPDATE_REQUESTED,
                user_id=user_a,
                session_id=f"s-app-{secrets.token_hex(4)}",
                config_version="cfg-v1",
            )
            task_id, _, _ = await pg.ingest_event_transactional(ev)
            op_id = uuid.uuid4()
            await pg.record_operation_intent(
                operation_id=op_id, task_id=task_id, user_id=user_a, action="ADD"
            )
            approval_id = uuid.uuid4()
            await pg.create_approval(
                approval_id=approval_id,
                user_id=user_a,
                operation_id=op_id,
                action="procedural_add",
                request_hash="sha256-expected-hash",
            )

            bad_hash = await client.post(
                f"/v1/approvals/{approval_id}/decisions",
                json={
                    "decision": "APPROVED",
                    "approver_id": "admin-1",
                    "request_hash": "sha256-wrong-hash",
                },
                headers=auth_a,
            )
            assert bad_hash.status_code == 409

            ok_dec = await client.post(
                f"/v1/approvals/{approval_id}/decisions",
                json={
                    "decision": "APPROVED",
                    "approver_id": "admin-1",
                    "request_hash": "sha256-expected-hash",
                },
                headers=auth_a,
            )
            assert ok_dec.status_code == 200
            assert ok_dec.json()["data"]["status"] == "APPROVED"
    finally:
        await redis_store.close()
        await pg.close()
