"""Phase 0 cross-cutting PoC verification tests.

Verifies the foundational assumptions shared across:
1. Conversation Controller SDK (Redis ownership/fencing, LiveKit v1.8 baseline)
2. Agent Memory System (Mem0 v2.2.1 + pgvector schema isolation, infer=False,
   operation_id metadata round-trip, keyword_search, Redis Streams + XAUTOCLAIM)
3. Agent Evaluation Sandbox (PostgreSQL per-session Schema/Role least privilege,
   DDL denial, cross-session isolation, and post-reset connection revocation)
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
import uuid
from typing import Any
from urllib.parse import quote_plus

import psycopg
import pytest
import redis
from psycopg import sql
from pydantic import ValidationError

from database.test_db_guard import validate_separate_test_database
from shared_contracts import (
    CONTROLLER_REDIS_NAMESPACE,
    MEMORY_REDIS_NAMESPACE,
    CorrelationContext,
    build_sandbox_db_identifiers,
    controller_redis_key,
    memory_redis_key,
    memory_stream_key,
)

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

ADMIN_PG_DSN = os.getenv(
    "PHASE0_TEST_DB_ADMIN_URL",
    "postgresql://sandbox_admin:sandbox_admin_dev_only@127.0.0.1:55432/agent_test",
)
REDIS_URL = os.getenv("PHASE0_REDIS_URL", "redis://127.0.0.1:56379/0")


def _pg_available() -> bool:
    try:
        with psycopg.connect(ADMIN_PG_DSN, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                return cur.fetchone() == (1,)
    except Exception:
        return False


def _redis_available() -> bool:
    try:
        client = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2)
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        return False


def _session_role_dsn(role: str, password: str, schema: str) -> str:
    opts = quote_plus(f"-csearch_path={schema},extensions")
    return (
        f"postgresql://{role}:{password}@127.0.0.1:55432/agent_test"
        f"?options={opts}"
    )


def _create_isolated_session_schema(
    admin_conn: psycopg.Connection,
    *,
    schema_name: str,
    role_name: str,
    password: str,
    dims: int = 4,
) -> None:
    """Create a least-privilege session role + schema with pre-provisioned tables."""
    with admin_conn.cursor() as cur:
        cur.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN PASSWORD {} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
            ).format(sql.Identifier(role_name), sql.Literal(password))
        )
        cur.execute(
            sql.SQL("GRANT CONNECT ON DATABASE agent_test TO {}").format(
                sql.Identifier(role_name)
            )
        )
        cur.execute(
            sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name))
        )
        cur.execute(
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema_name), sql.Identifier(role_name)
            )
        )
        cur.execute(
            sql.SQL("GRANT USAGE ON SCHEMA extensions TO {}").format(
                sql.Identifier(role_name)
            )
        )
        # Pre-provision application table and Mem0 pgvector table as admin
        cur.execute(
            sql.SQL(
                """
                CREATE TABLE {}.schedules (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    scheduled_time TEXT NOT NULL
                )
                """
            ).format(sql.Identifier(schema_name))
        )
        cur.execute(
            sql.SQL(
                """
                CREATE TABLE {}.mem0_memories (
                    id UUID PRIMARY KEY,
                    vector extensions.vector({}),
                    payload JSONB
                )
                """
            ).format(sql.Identifier(schema_name), sql.Literal(dims))
        )
        cur.execute(
            sql.SQL(
                """
                CREATE INDEX {} ON {}.mem0_memories
                USING hnsw (vector extensions.vector_cosine_ops)
                """
            ).format(
                sql.Identifier(f"{schema_name}_mem0_hnsw_idx"),
                sql.Identifier(schema_name),
            )
        )
        cur.execute(
            sql.SQL(
                """
                CREATE INDEX {} ON {}.mem0_memories
                USING gin (to_tsvector('simple', payload->>'text_lemmatized'))
                """
            ).format(
                sql.Identifier(f"{schema_name}_mem0_fts_idx"),
                sql.Identifier(schema_name),
            )
        )
        # Grant DML only — explicitly NO CREATE/DDL/ownership on schema
        cur.execute(
            sql.SQL(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}"
            ).format(sql.Identifier(schema_name), sql.Identifier(role_name))
        )
        cur.execute(
            sql.SQL("ALTER ROLE {} SET search_path = {}, extensions").format(
                sql.Identifier(role_name), sql.Identifier(schema_name)
            )
        )
    admin_conn.commit()


def _drop_isolated_session_schema(
    admin_conn: psycopg.Connection,
    *,
    schema_name: str,
    role_name: str,
) -> None:
    """Revoke access, terminate active backends, and drop session schema & role."""
    with admin_conn.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE usename = %s AND pid <> pg_backend_pid()",
            (role_name,),
        )
        cur.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                sql.Identifier(schema_name)
            )
        )
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role_name,))
        if cur.fetchone() is not None:
            cur.execute(
                sql.SQL("REVOKE ALL PRIVILEGES ON DATABASE agent_test FROM {}").format(
                    sql.Identifier(role_name)
                )
            )
            cur.execute(
                sql.SQL("REVOKE ALL PRIVILEGES ON SCHEMA extensions FROM {}").format(
                    sql.Identifier(role_name)
                )
            )
            cur.execute(
                sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role_name))
            )
    admin_conn.commit()


# ---------------------------------------------------------------------------
# 1. Shared Contracts & DB Guard Unit Tests (always run)
# ---------------------------------------------------------------------------


def test_shared_contracts_correlation_and_namespaces():
    ctx = CorrelationContext(
        session_id="sess-001",
        owner_epoch=2,
        generation_id=5,
        config_version="v17",
        turn_id="turn-1",
        trace_id="0123456789abcdef0123456789abcdef",
    )
    assert ctx.session_id == "sess-001"
    assert ctx.owner_epoch == 2

    # Frozen model rejects mutation
    with pytest.raises(ValidationError):
        ctx.owner_epoch = 3  # type: ignore[misc]

    # Extra unknown fields are rejected
    with pytest.raises(ValidationError):
        CorrelationContext(
            session_id="sess-001",
            config_version="v1",
            unexpected="boom",  # type: ignore[call-arg]
        )

    # Redis namespaces never collide
    c_key = controller_redis_key("sess-001", "state")
    m_key = memory_redis_key("sess-001", "state")
    s_key = memory_stream_key("update")
    assert c_key.startswith(f"{CONTROLLER_REDIS_NAMESPACE}:")
    assert m_key.startswith(f"{MEMORY_REDIS_NAMESPACE}:")
    assert c_key != m_key
    assert s_key == "am:v1:streams:update"


def test_sandbox_db_identifier_validation_and_guard():
    schema, role = build_sandbox_db_identifiers("abc_12345")
    assert schema == "s_abc_12345"
    assert role == "r_abc_12345"

    for bad in ("", "a", "UPPER", "bad;drop table", "bad-dash", "a" * 40):
        with pytest.raises(ValueError):
            build_sandbox_db_identifiers(bad)

    # Guard accepts separate test DB and rejects same DB
    validate_separate_test_database(
        "postgresql://sandbox_admin:pw@127.0.0.1:55432/agent_test",
        "postgresql://postgres:pw@127.0.0.1:5432/care_support",
    )
    with pytest.raises(ValueError):
        validate_separate_test_database(
            "postgresql://sandbox_admin:pw@127.0.0.1:55432/agent_test",
            "postgresql://other:pw@localhost:55432/agent_test",
        )


# ---------------------------------------------------------------------------
# 2. LiveKit SDK v1.8 Baseline Contract Test (always run)
# ---------------------------------------------------------------------------


def test_livekit_sdk_v18_baseline_contract():
    import livekit.agents as la
    from livekit.agents import Agent, AgentServer, AgentSession, JobContext

    version = getattr(la, "__version__", "")
    assert version.startswith("1.8."), f"Expected livekit-agents 1.8.x, got {version!r}"

    # Verify core lifecycle/event hooks relied upon by agent.py & future Controller Adapter
    for attr in ("on", "start", "aclose", "generate_reply"):
        assert hasattr(AgentSession, attr), f"AgentSession missing {attr}"
    assert hasattr(JobContext, "add_shutdown_callback")
    assert Agent is not None and AgentServer is not None


# ---------------------------------------------------------------------------
# 3. Test PostgreSQL Schema/Role Least-Privilege & Isolation PoC
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _pg_available(), reason="Phase 0 Test Postgres not running")
def test_poc_postgres_schema_role_isolation_and_reset():
    tok_a = f"p0a_{secrets.token_hex(4)}"
    tok_b = f"p0b_{secrets.token_hex(4)}"
    schema_a, role_a = build_sandbox_db_identifiers(tok_a)
    schema_b, role_b = build_sandbox_db_identifiers(tok_b)
    pw_a = secrets.token_hex(12)
    pw_b = secrets.token_hex(12)

    with psycopg.connect(ADMIN_PG_DSN) as admin:
        try:
            _create_isolated_session_schema(
                admin, schema_name=schema_a, role_name=role_a, password=pw_a
            )
            _create_isolated_session_schema(
                admin, schema_name=schema_b, role_name=role_b, password=pw_b
            )

            # Seed Session B with canary data via admin
            with admin.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        "INSERT INTO {}.schedules (id, title, scheduled_time) "
                        "VALUES ('evt-b', 'CANARY_SECRET_B', '10:00')"
                    ).format(sql.Identifier(schema_b))
                )
            admin.commit()

            dsn_a = _session_role_dsn(role_a, pw_a, schema_a)
            with psycopg.connect(dsn_a) as conn_a:
                with conn_a.cursor() as cur:
                    # 1) Allowed DML inside own schema
                    cur.execute(
                        "INSERT INTO schedules (id, title, scheduled_time) "
                        "VALUES ('evt-a', 'Morning Walk', '09:00')"
                    )
                    cur.execute("SELECT title FROM schedules WHERE id = 'evt-a'")
                    assert cur.fetchone() == ("Morning Walk",)
                conn_a.commit()

                # 2) Cross-schema read into Session B MUST fail
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with conn_a.cursor() as cur:
                        cur.execute(
                            sql.SQL("SELECT * FROM {}.schedules").format(
                                sql.Identifier(schema_b)
                            )
                        )
                conn_a.rollback()

                # 3) DDL inside own schema MUST fail
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with conn_a.cursor() as cur:
                        cur.execute("CREATE TABLE rogue_table (id INT)")
                conn_a.rollback()

                # 4) DDL in public schema MUST fail
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with conn_a.cursor() as cur:
                        cur.execute("CREATE TABLE public.rogue_public (id INT)")
                conn_a.rollback()

                # 5) CREATE EXTENSION MUST fail
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with conn_a.cursor() as cur:
                        cur.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
                conn_a.rollback()

            # 6) Reset: drop Session A schema & role, verify old credentials fail
            _drop_isolated_session_schema(admin, schema_name=schema_a, role_name=role_a)
            with pytest.raises(psycopg.OperationalError):
                psycopg.connect(dsn_a, connect_timeout=2)
        finally:
            _drop_isolated_session_schema(admin, schema_name=schema_a, role_name=role_a)
            _drop_isolated_session_schema(admin, schema_name=schema_b, role_name=role_b)


# ---------------------------------------------------------------------------
# 4. Mem0 v2.2.1 + pgvector Schema Isolation, infer=False & Metadata PoC
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _pg_available(), reason="Phase 0 Test Postgres not running")
def test_poc_mem0_pgvector_schema_isolation_and_infer_false(tmp_path):
    os.environ["MEM0_TELEMETRY"] = "False"
    os.environ["MEM0_DIR"] = str(tmp_path / ".mem0")

    from mem0.vector_stores.pgvector import PGVector

    tok_a = f"m0a_{secrets.token_hex(4)}"
    tok_b = f"m0b_{secrets.token_hex(4)}"
    schema_a, role_a = build_sandbox_db_identifiers(tok_a)
    schema_b, role_b = build_sandbox_db_identifiers(tok_b)
    pw_a = secrets.token_hex(12)
    pw_b = secrets.token_hex(12)

    with psycopg.connect(ADMIN_PG_DSN) as admin:
        try:
            _create_isolated_session_schema(
                admin, schema_name=schema_a, role_name=role_a, password=pw_a, dims=4
            )
            _create_isolated_session_schema(
                admin, schema_name=schema_b, role_name=role_b, password=pw_b, dims=4
            )

            dsn_a = _session_role_dsn(role_a, pw_a, schema_a)
            dsn_b = _session_role_dsn(role_b, pw_b, schema_b)

            vec_a = PGVector(
                dbname="agent_test",
                collection_name="mem0_memories",
                embedding_model_dims=4,
                user=None,
                password=None,
                host=None,
                port=None,
                diskann=False,
                hnsw=True,
                connection_string=dsn_a,
            )
            vec_b = PGVector(
                dbname="agent_test",
                collection_name="mem0_memories",
                embedding_model_dims=4,
                user=None,
                password=None,
                host=None,
                port=None,
                diskann=False,
                hnsw=True,
                connection_string=dsn_b,
            )

            try:
                # Key PoC finding #1: Without marking pre-provisioned collection as ensured,
                # PGVector.create_col() attempts CREATE EXTENSION / CREATE TABLE and fails
                # under a least-privilege role.
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    vec_a.create_col()

                # Key PoC finding #2: When admin pre-provisions mem0_memories and the adapter
                # marks `_collection_ensured = True`, all DML/vector/FTS operations succeed
                # under a non-DDL role strictly scoped to its session schema.
                vec_a._collection_ensured = True
                vec_b._collection_ensured = True

                mem_id_a = str(uuid.uuid4())
                op_id_a = f"op-{uuid.uuid4().hex[:8]}"
                vec_a.insert(
                    vectors=[[1.0, 0.0, 0.0, 0.0]],
                    payloads=[
                        {
                            "user_id": "user-alpha",
                            "data": "緑茶が好きで毎朝6時に散歩する",
                            "text_lemmatized": "greentea morning walk",
                            "operation_id": op_id_a,
                            "memory_type": "semantic",
                        }
                    ],
                    ids=[mem_id_a],
                )

                # Verify operation_id metadata round-trip via get() & vector search()
                fetched = vec_a.get(mem_id_a)
                assert fetched is not None
                assert fetched.payload["operation_id"] == op_id_a
                assert fetched.payload["memory_type"] == "semantic"

                hits_a = vec_a.search(
                    query="walk",
                    vectors=[1.0, 0.0, 0.0, 0.0],
                    top_k=5,
                    filters={"user_id": "user-alpha"},
                )
                assert len(hits_a) == 1
                assert hits_a[0].id == mem_id_a
                assert hits_a[0].payload["operation_id"] == op_id_a

                # Verify PostgreSQL GIN keyword_search works inside isolated schema
                kw_hits = vec_a.keyword_search(
                    query="greentea",
                    top_k=5,
                    filters={"user_id": "user-alpha"},
                )
                assert len(kw_hits) == 1
                assert kw_hits[0].id == mem_id_a

                # Verify Session B sees zero records from Session A (even with same user_id)
                hits_b = vec_b.search(
                    query="walk",
                    vectors=[1.0, 0.0, 0.0, 0.0],
                    top_k=5,
                    filters={"user_id": "user-alpha"},
                )
                assert hits_b == []
                assert vec_b.get(mem_id_a) is None
            finally:
                if vec_a.connection_pool is not None:
                    vec_a.connection_pool.close()
                if vec_b.connection_pool is not None:
                    vec_b.connection_pool.close()
        finally:
            _drop_isolated_session_schema(admin, schema_name=schema_a, role_name=role_a)
            _drop_isolated_session_schema(admin, schema_name=schema_b, role_name=role_b)


@pytest.mark.skipif(not _pg_available(), reason="Phase 0 Test Postgres not running")
def test_poc_mem0_async_memory_infer_false_preserves_operation_id(tmp_path):
    """Verify AsyncMemory.add(..., infer=False) writes directly without LLM call
    and preserves custom `operation_id` metadata in PostgreSQL."""
    os.environ["MEM0_TELEMETRY"] = "False"
    os.environ["MEM0_DIR"] = str(tmp_path / ".mem0")

    from mem0.memory.main import AsyncMemory
    from mem0.vector_stores.pgvector import PGVector

    tok = f"m0i_{secrets.token_hex(4)}"
    schema_name, role_name = build_sandbox_db_identifiers(tok)
    password = secrets.token_hex(12)

    class _StubEmbedder:
        def embed(self, text: str, memory_action: str | None = None) -> list[float]:
            return [0.25, 0.5, 0.25, 0.0]

    class _FailIfCalledLLM:
        def generate_response(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("LLM must NOT be invoked when infer=False")

    with psycopg.connect(ADMIN_PG_DSN) as admin:
        try:
            _create_isolated_session_schema(
                admin,
                schema_name=schema_name,
                role_name=role_name,
                password=password,
                dims=4,
            )
            dsn = _session_role_dsn(role_name, password, schema_name)
            vec = PGVector(
                dbname="agent_test",
                collection_name="mem0_memories",
                embedding_model_dims=4,
                user=None,
                password=None,
                host=None,
                port=None,
                diskann=False,
                hnsw=True,
                connection_string=dsn,
            )
            vec._collection_ensured = True

            mem = AsyncMemory.__new__(AsyncMemory)
            mem.config = type(
                "Cfg",
                (),
                {
                    "custom_fact_extraction_prompt": None,
                    "custom_update_memory_prompt": None,
                    "llm": type("LlmCfg", (), {"config": {}})(),
                },
            )()
            mem.embedding_model = _StubEmbedder()
            mem.vector_store = vec
            mem.llm = _FailIfCalledLLM()
            mem.db = type("StubHistory", (), {"add_history": lambda *a, **kw: None})()
            mem.collection_name = "mem0_memories"
            mem.api_version = "v1.1"
            mem.enable_graph = False
            mem.graph = None
            mem.reranker = None
            mem.telemetry_id = "disabled"

            op_id = f"op-{uuid.uuid4().hex[:10]}"

            async def _run() -> dict[str, Any]:
                return await mem.add(
                    [{"role": "user", "content": "薬は食後に飲む習慣がある"}],
                    user_id="user-infer-test",
                    metadata={
                        "operation_id": op_id,
                        "app_memory_id": str(uuid.uuid4()),
                        "memory_type": "procedural",
                    },
                    infer=False,
                )

            try:
                res = asyncio.run(_run())
                results = res.get("results", [])
                assert len(results) == 1
                created_id = results[0]["id"]

                stored = vec.get(created_id)
                assert stored is not None
                assert stored.payload["operation_id"] == op_id
                assert stored.payload["memory_type"] == "procedural"
                assert stored.payload["user_id"] == "user-infer-test"
            finally:
                if vec.connection_pool is not None:
                    vec.connection_pool.close()
        finally:
            _drop_isolated_session_schema(
                admin, schema_name=schema_name, role_name=role_name
            )


# ---------------------------------------------------------------------------
# 5. Local Redis (AOF), Atomic Owner Epoch Lease, and Streams XAUTOCLAIM PoC
# ---------------------------------------------------------------------------


_ACQUIRE_OR_UPDATE_LEASE_LUA = """
-- KEYS[1]: owner key
-- ARGV[1]: worker_id
-- ARGV[2]: expected_epoch (integer; 0 means initial acquire)
-- ARGV[3]: ttl_ms
local cur_epoch = tonumber(redis.call('HGET', KEYS[1], 'owner_epoch') or '0')
local expected = tonumber(ARGV[2])
if cur_epoch ~= expected then
    return {0, cur_epoch}
end
local next_epoch = cur_epoch + 1
redis.call('HSET', KEYS[1], 'worker_id', ARGV[1], 'owner_epoch', tostring(next_epoch))
redis.call('PEXPIRE', KEYS[1], tonumber(ARGV[3]))
return {1, next_epoch}
"""


@pytest.mark.skipif(not _redis_available(), reason="Phase 0 Local Redis not running")
def test_poc_redis_aof_atomic_fencing_and_streams_recovery():
    client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    sid = f"p0sess-{secrets.token_hex(4)}"
    owner_key = controller_redis_key(sid, "owner")
    mem_key = memory_redis_key(sid, "working")
    stream_key = memory_stream_key(f"p0_{secrets.token_hex(4)}")
    group = "memory-update-v1"

    try:
        # 1) Verify AOF persistence is enabled
        aof = client.config_get("appendonly")
        assert aof.get("appendonly") == "yes"

        # 2) Verify atomic owner_epoch fencing (Controller SDK recovery model)
        acquire = client.register_script(_ACQUIRE_OR_UPDATE_LEASE_LUA)
        ok1, epoch1 = acquire(keys=[owner_key], args=["worker-1", 0, 15000])
        assert (ok1, epoch1) == (1, 1)

        # Stale worker trying with epoch=0 is rejected
        ok_stale, cur_e = acquire(keys=[owner_key], args=["worker-stale", 0, 15000])
        assert (ok_stale, cur_e) == (0, 1)

        # Takeover by worker-2 knowing epoch=1 increments to epoch=2
        ok2, epoch2 = acquire(keys=[owner_key], args=["worker-2", 1, 15000])
        assert (ok2, epoch2) == (1, 2)

        # Memory namespace key does not collide with Controller namespace key
        client.set(mem_key, '{"task":"remind"}', ex=60)
        assert client.hget(owner_key, "worker_id") == "worker-2"
        assert client.get(mem_key) == '{"task":"remind"}'

        # 3) Verify Redis Streams consumer group + XAUTOCLAIM recovery (Memory System)
        client.xgroup_create(stream_key, group, id="0", mkstream=True)
        msg_id = client.xadd(
            stream_key,
            {"task_id": "task-1", "event_id": "ev-1", "schema_version": "1"},
        )

        # Consumer-1 reads message but crashes before XACK
        read1 = client.xreadgroup(group, "consumer-1", {stream_key: ">"}, count=1)
        assert len(read1) == 1
        assert read1[0][1][0][0] == msg_id

        # Consumer-2 reclaims idle pending entry via XAUTOCLAIM (min_idle_time=0 for test)
        next_start, claimed, _deleted = client.xautoclaim(
            stream_key, group, "consumer-2", min_idle_time=0, start_id="0-0", count=10
        )
        assert len(claimed) == 1
        assert claimed[0][0] == msg_id
        assert claimed[0][1]["task_id"] == "task-1"

        # ACK after processing and confirm 0 pending
        assert client.xack(stream_key, group, msg_id) == 1
        pending = client.xpending(stream_key, group)
        assert pending["pending"] == 0
    finally:
        client.delete(owner_key, mem_key, stream_key)
        client.close()
