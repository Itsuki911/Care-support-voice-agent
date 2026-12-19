"""PostgreSQL 6-schema repository with transactional Outbox ingestion (Design Section 6 & 11)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agent_memory.contracts.events import MemoryEventEnvelope, TaskStatusView


def normalize_async_pg_url(url: str) -> str:
    cleaned = url.strip()
    if cleaned.startswith("postgresql+psycopg://"):
        return cleaned
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    return cleaned


class MemoryPostgresRepository:
    """Handles transactional event/message/task/outbox ingestion and audit logging."""

    def __init__(self, database_url: str) -> None:
        self.database_url = normalize_async_pg_url(database_url)
        self._engine: AsyncEngine = create_async_engine(
            self.database_url,
            pool_pre_ping=True,
        )

    async def health_check(self) -> bool:
        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    async def ingest_event_transactional(
        self,
        event: MemoryEventEnvelope,
    ) -> tuple[uuid.UUID, str, bool]:
        """Atomically persist user/session, optional raw message, memory_task, and outbox.

        Returns `(task_id, task_status, deduplicated)`.
        """
        dedup_key = f"ev:{event.event_id}"

        async with self._engine.begin() as conn:
            # 1. Idempotency check by event_id / dedup_key
            existing = (
                await conn.execute(
                    text(
                        "SELECT id, status FROM queue.memory_tasks "
                        "WHERE event_id = :event_id OR dedup_key = :dedup_key"
                    ),
                    {"event_id": event.event_id, "dedup_key": dedup_key},
                )
            ).first()
            if existing is not None:
                return existing.id, str(existing.status), True

            # 2. Ensure user exists in identity.users
            await conn.execute(
                text(
                    """
                    INSERT INTO identity.users (id)
                    VALUES (:user_id)
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {"user_id": event.user_id},
            )

            # 3. Ensure logical session exists in runtime.sessions (enforcing owner_epoch)
            session_row = (
                await conn.execute(
                    text(
                        "SELECT id, user_id, owner_epoch FROM runtime.sessions "
                        "WHERE controller_session_id = :csid"
                    ),
                    {"csid": event.session_id},
                )
            ).first()

            if session_row is None:
                pg_session_id = uuid.uuid4()
                await conn.execute(
                    text(
                        """
                        INSERT INTO runtime.sessions (
                            id, user_id, controller_session_id, agent_id,
                            config_version, owner_epoch, state
                        )
                        VALUES (
                            :id, :user_id, :csid, :agent_id,
                            :config_version, :owner_epoch, 'ACTIVE'
                        )
                        """
                    ),
                    {
                        "id": pg_session_id,
                        "user_id": event.user_id,
                        "csid": event.session_id,
                        "agent_id": event.agent_id,
                        "config_version": event.config_version,
                        "owner_epoch": event.owner_epoch,
                    },
                )
            else:
                if str(session_row.user_id) != event.user_id:
                    raise PermissionError("Session belongs to a different user")
                if int(event.owner_epoch) < int(session_row.owner_epoch):
                    raise ValueError(
                        f"Stale owner_epoch {event.owner_epoch} < {session_row.owner_epoch}"
                    )
                pg_session_id = session_row.id
                if int(event.owner_epoch) > int(session_row.owner_epoch):
                    await conn.execute(
                        text(
                            "UPDATE runtime.sessions SET owner_epoch = :epoch "
                            "WHERE id = :id"
                        ),
                        {"epoch": event.owner_epoch, "id": pg_session_id},
                    )

            # 4. Persist raw conversation message when included in payload (separate from long-term memory)
            raw_content = event.payload.get("content")
            raw_role = event.payload.get("role")
            if isinstance(raw_content, str) and raw_content.strip() and raw_role in {
                "user",
                "assistant",
                "system",
                "tool",
            }:
                await conn.execute(
                    text(
                        """
                        INSERT INTO conversation.messages (
                            id, user_id, session_id, turn_id, sequence, role,
                            content, source_event_id, trace_id, livekit_item_id
                        )
                        VALUES (
                            :id, :user_id, :session_id, :turn_id, :sequence, :role,
                            :content, :source_event_id, :trace_id, :livekit_item_id
                        )
                        ON CONFLICT (source_event_id) DO NOTHING
                        """
                    ),
                    {
                        "id": uuid.uuid4(),
                        "user_id": event.user_id,
                        "session_id": pg_session_id,
                        "turn_id": event.turn_id or f"turn-{event.sequence}",
                        "sequence": event.sequence,
                        "role": raw_role,
                        "content": raw_content.strip(),
                        "source_event_id": event.event_id,
                        "trace_id": event.trace_id,
                        "livekit_item_id": event.payload.get("livekit_item_id"),
                    },
                )

            # 5. Insert durable task + outbox in the SAME PostgreSQL transaction (no raw secrets in outbox)
            task_id = uuid.uuid4()
            await conn.execute(
                text(
                    """
                    INSERT INTO queue.memory_tasks (
                        id, user_id, session_id, event_id, task_type,
                        dedup_key, config_version, status
                    )
                    VALUES (
                        :id, :user_id, :session_id, :event_id, :task_type,
                        :dedup_key, :config_version, 'ACCEPTED'
                    )
                    """
                ),
                {
                    "id": task_id,
                    "user_id": event.user_id,
                    "session_id": pg_session_id,
                    "event_id": event.event_id,
                    "task_type": event.event_type.value,
                    "dedup_key": dedup_key,
                    "config_version": event.config_version,
                },
            )

            outbox_payload = {
                "task_id": str(task_id),
                "event_id": str(event.event_id),
                "event_type": event.event_type.value,
                "schema_version": event.schema_version,
                "user_id": event.user_id,
                "session_id": str(pg_session_id),
                "config_version": event.config_version,
            }
            await conn.execute(
                text(
                    """
                    INSERT INTO queue.outbox (id, task_id, event_id, payload, status)
                    VALUES (:id, :task_id, :event_id, CAST(:payload AS JSONB), 'PENDING')
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "task_id": task_id,
                    "event_id": event.event_id,
                    "payload": json.dumps(outbox_payload, ensure_ascii=False),
                },
            )
            return task_id, "ACCEPTED", False

    async def get_task(self, *, task_id: uuid.UUID, user_id: str) -> TaskStatusView | None:
        """Fetch task status strictly scoped to the authenticated user_id."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT id, event_id, user_id, task_type, status, attempt, error_code
                        FROM queue.memory_tasks
                        WHERE id = :task_id AND user_id = :user_id
                        """
                    ),
                    {"task_id": task_id, "user_id": user_id},
                )
            ).first()
            if row is None:
                return None
            return TaskStatusView(
                task_id=row.id,
                event_id=row.event_id,
                user_id=str(row.user_id),
                task_type=str(row.task_type),
                status=str(row.status),
                attempt=int(row.attempt),
                error_code=row.error_code,
            )

    async def record_security_event(
        self,
        *,
        user_id: str | None,
        principal_id: str | None,
        event_type: str,
        target_ref: str | None,
        outcome: str,
        trace_id: str | None = None,
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO audit.security_events (
                        id, user_id, principal_id, event_type, target_ref, outcome, trace_id
                    )
                    VALUES (:id, :user_id, :principal_id, :event_type, :target_ref, :outcome, :trace_id)
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "principal_id": principal_id,
                    "event_type": event_type,
                    "target_ref": target_ref,
                    "outcome": outcome,
                    "trace_id": trace_id,
                },
            )

    async def count_outbox_pending(self, task_id: uuid.UUID) -> int:
        async with self._engine.connect() as conn:
            val = await conn.scalar(
                text("SELECT count(*) FROM queue.outbox WHERE task_id = :tid AND status = 'PENDING'"),
                {"tid": task_id},
            )
            return int(val or 0)

    # ------------------------------------------------------------------
    # Phase 2-B: Outbox publishing, user fencing locks, operations & audit
    # ------------------------------------------------------------------

    async def claim_pending_outbox(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """Select due PENDING outbox rows using FOR UPDATE SKIP LOCKED."""
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, task_id, event_id, payload, publish_attempt
                        FROM queue.outbox
                        WHERE status = 'PENDING' AND next_publish_at <= NOW()
                        ORDER BY created_at ASC
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                        """
                    ),
                    {"limit": limit},
                )
            ).mappings().all()
            return [dict(r) for r in rows]

    async def mark_outbox_published(self, *, outbox_id: uuid.UUID, stream_id: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE queue.outbox
                    SET status = 'PUBLISHED',
                        stream_id = :stream_id,
                        publish_attempt = publish_attempt + 1,
                        published_at = NOW()
                    WHERE id = :outbox_id
                    """
                ),
                {"outbox_id": outbox_id, "stream_id": stream_id},
            )
            await conn.execute(
                text(
                    """
                    UPDATE queue.memory_tasks
                    SET status = CASE WHEN status = 'ACCEPTED' THEN 'PUBLISHED' ELSE status END,
                        updated_at = NOW()
                    WHERE id = (SELECT task_id FROM queue.outbox WHERE id = :outbox_id)
                    """
                ),
                {"outbox_id": outbox_id},
            )

    async def acquire_user_write_lock(
        self,
        *,
        user_id: str,
        holder: str,
        lease_seconds: int = 30,
    ) -> int | None:
        """Atomically acquire per-user write lock and return monotonic fence token, or None if held."""
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO queue.user_write_locks (user_id, holder, fence, lease_until, updated_at)
                        VALUES (:user_id, :holder, 1, NOW() + make_interval(secs => :secs), NOW())
                        ON CONFLICT (user_id) DO UPDATE
                        SET holder = EXCLUDED.holder,
                            fence = queue.user_write_locks.fence + 1,
                            lease_until = NOW() + make_interval(secs => :secs),
                            updated_at = NOW()
                        WHERE queue.user_write_locks.lease_until <= NOW()
                           OR queue.user_write_locks.holder = EXCLUDED.holder
                        RETURNING fence
                        """
                    ),
                    {"user_id": user_id, "holder": holder, "secs": lease_seconds},
                )
            ).first()
            return int(row.fence) if row is not None else None

    async def release_user_write_lock(
        self,
        *,
        user_id: str,
        holder: str,
        fence: int,
    ) -> bool:
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text(
                    """
                    UPDATE queue.user_write_locks
                    SET lease_until = NOW() - INTERVAL '1 second',
                        updated_at = NOW()
                    WHERE user_id = :user_id AND holder = :holder AND fence = :fence
                    """
                ),
                {"user_id": user_id, "holder": holder, "fence": fence},
            )
            return (res.rowcount or 0) > 0

    async def get_task_for_worker(self, task_id: uuid.UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT id, user_id, session_id, event_id, task_type,
                               config_version, status, attempt, owner_token, error_code
                        FROM queue.memory_tasks
                        WHERE id = :task_id
                        """
                    ),
                    {"task_id": task_id},
                )
            ).mappings().first()
            return dict(row) if row is not None else None

    async def mark_task_running(
        self,
        *,
        task_id: uuid.UUID,
        owner_token: int,
        lease_seconds: int = 30,
    ) -> bool:
        """Transition non-terminal task to RUNNING; returns False if already terminal."""
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text(
                    """
                    UPDATE queue.memory_tasks
                    SET status = 'RUNNING',
                        attempt = attempt + 1,
                        owner_token = :owner_token,
                        lease_until = NOW() + make_interval(secs => :secs),
                        updated_at = NOW()
                    WHERE id = :task_id
                      AND status NOT IN ('SUCCEEDED', 'NOOP', 'DEAD', 'CANCELLED')
                    """
                ),
                {"task_id": task_id, "owner_token": owner_token, "secs": lease_seconds},
            )
            return (res.rowcount or 0) > 0

    async def record_operation_intent(
        self,
        *,
        operation_id: uuid.UUID,
        task_id: uuid.UUID,
        user_id: str,
        action: str,
        memory_id: uuid.UUID | None = None,
        expected_version: int | None = None,
    ) -> None:
        """Persist operation intent to `queue.operations` BEFORE any external side effect."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO queue.operations (
                        id, task_id, user_id, memory_id, action, expected_version, state
                    )
                    VALUES (
                        :id, :task_id, :user_id, :memory_id, :action, :expected_version, 'PENDING'
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "id": operation_id,
                    "task_id": task_id,
                    "user_id": user_id,
                    "memory_id": memory_id,
                    "action": action,
                    "expected_version": expected_version,
                },
            )

    async def complete_task_and_audit(
        self,
        *,
        operation_id: uuid.UUID,
        task_id: uuid.UUID,
        user_id: str,
        action: str,
        reason_code: str,
        final_task_status: str = "SUCCEEDED",
        provider_ref: str | None = None,
        change_summary: dict[str, Any] | None = None,
    ) -> None:
        """Atomically finalize operation ledger, append audit history, and mark task terminal."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE queue.operations
                    SET state = 'COMPLETED',
                        provider_ref = :provider_ref,
                        finished_at = NOW()
                    WHERE id = :op_id
                    """
                ),
                {"op_id": operation_id, "provider_ref": provider_ref},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO audit.memory_history (
                        id, user_id, operation_id, action, reason_code, change_summary
                    )
                    VALUES (
                        :id, :user_id, :op_id, :action, :reason_code, CAST(:summary AS JSONB)
                    )
                    ON CONFLICT (operation_id) DO NOTHING
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "op_id": operation_id,
                    "action": action,
                    "reason_code": reason_code,
                    "summary": json.dumps(change_summary or {}, ensure_ascii=False),
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE queue.memory_tasks
                    SET status = :status,
                        error_code = NULL,
                        updated_at = NOW()
                    WHERE id = :task_id
                    """
                ),
                {"status": final_task_status, "task_id": task_id},
            )

    async def fail_task_with_retry_or_dead(
        self,
        *,
        task_id: uuid.UUID,
        error_code: str,
        max_attempts: int = 3,
    ) -> str:
        """Record failure; transition to DEAD (DLQ) once attempt >= max_attempts, else RETRY_WAIT."""
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        UPDATE queue.memory_tasks
                        SET status = CASE WHEN attempt >= :max_attempts THEN 'DEAD' ELSE 'RETRY_WAIT' END,
                            error_code = :error_code,
                            next_run_at = NOW() + make_interval(secs => LEAST(300, POWER(2, attempt)::int)),
                            updated_at = NOW()
                        WHERE id = :task_id
                        RETURNING status
                        """
                    ),
                    {
                        "task_id": task_id,
                        "error_code": error_code[:64],
                        "max_attempts": max_attempts,
                    },
                )
            ).first()
            return str(row.status) if row is not None else "UNKNOWN"

    async def count_audit_history(self, user_id: str) -> int:
        async with self._engine.connect() as conn:
            val = await conn.scalar(
                text("SELECT count(*) FROM audit.memory_history WHERE user_id = :uid"),
                {"uid": user_id},
            )
            return int(val or 0)

    # ------------------------------------------------------------------
    # Phase 2-C: Memory registry, sources, embedding profiles, approvals
    # ------------------------------------------------------------------

    async def ensure_embedding_profile(
        self,
        *,
        provider: str = "ollama",
        model: str = "embeddinggemma-2:270m",
        dimension: int = 768,
        collection: str = "mem0_memories",
    ) -> uuid.UUID:
        async with self._engine.begin() as conn:
            existing = (
                await conn.execute(
                    text("SELECT id FROM memory.embedding_profiles WHERE collection = :col"),
                    {"col": collection},
                )
            ).first()
            if existing is not None:
                return existing.id
            pid = uuid.uuid4()
            await conn.execute(
                text(
                    """
                    INSERT INTO memory.embedding_profiles (id, provider, model, dimension, collection, status)
                    VALUES (:id, :provider, :model, :dim, :col, 'ACTIVE')
                    """
                ),
                {
                    "id": pid,
                    "provider": provider,
                    "model": model,
                    "dim": dimension,
                    "col": collection,
                },
            )
            return pid

    async def register_memory_record(
        self,
        *,
        memory_id: uuid.UUID,
        user_id: str,
        mem0_id: uuid.UUID,
        collection: str,
        memory_type: str,
        embedding_profile_id: uuid.UUID,
        importance: float = 0.6,
        confidence: float = 0.85,
        state: str = "ACTIVE",
        expires_at: Any | None = None,
        source_kind: str = "utterance",
        generation_method: str = "langgraph_rule",
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO identity.users (id) VALUES (:uid) ON CONFLICT (id) DO NOTHING"),
                {"uid": user_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO memory.memory_registry (
                        id, user_id, mem0_id, collection, type, state, version,
                        importance, confidence, embedding_profile_id, expires_at
                    )
                    VALUES (
                        :id, :user_id, :mem0_id, :collection, :type, :state, 1,
                        :importance, :confidence, :profile_id, :expires_at
                    )
                    ON CONFLICT (id) DO UPDATE
                    SET state = EXCLUDED.state,
                        version = memory.memory_registry.version + 1,
                        importance = EXCLUDED.importance,
                        confidence = EXCLUDED.confidence,
                        expires_at = EXCLUDED.expires_at,
                        updated_at = NOW()
                    """
                ),
                {
                    "id": memory_id,
                    "user_id": user_id,
                    "mem0_id": mem0_id,
                    "collection": collection,
                    "type": memory_type,
                    "state": state,
                    "importance": importance,
                    "confidence": confidence,
                    "profile_id": embedding_profile_id,
                    "expires_at": expires_at,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO memory.memory_sources (
                        id, memory_id, user_id, source_kind, generation_method, confidence
                    )
                    VALUES (:id, :memory_id, :user_id, :source_kind, :gen_method, :confidence)
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "memory_id": memory_id,
                    "user_id": user_id,
                    "source_kind": source_kind,
                    "gen_method": generation_method,
                    "confidence": confidence,
                },
            )

    async def get_active_registry_by_mem0_ids(
        self,
        *,
        user_id: str,
        mem0_ids: list[uuid.UUID],
        types: list[str] | None = None,
    ) -> dict[uuid.UUID, dict[str, Any]]:
        """Return ACTIVE, non-expired, non-deleted registry metadata strictly scoped to user_id."""
        if not mem0_ids:
            return {}
        async with self._engine.connect() as conn:
            params: dict[str, Any] = {"uid": user_id, "mids": mem0_ids}
            type_clause = ""
            if types:
                type_clause = " AND type = ANY(:types)"
                params["types"] = types
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT id, mem0_id, type, version, importance, confidence,
                               updated_at, expires_at
                        FROM memory.memory_registry
                        WHERE user_id = :uid
                          AND mem0_id = ANY(:mids)
                          AND state = 'ACTIVE'
                          AND deleted_at IS NULL
                          AND (expires_at IS NULL OR expires_at > NOW())
                          {type_clause}
                        """
                    ),
                    params,
                )
            ).mappings().all()
            return {row["mem0_id"]: dict(row) for row in rows}

    async def create_approval(
        self,
        *,
        approval_id: uuid.UUID,
        user_id: str,
        operation_id: uuid.UUID,
        action: str,
        request_hash: str,
        ttl_seconds: int = 3600,
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO audit.approvals (
                        id, user_id, operation_id, action, status, request_hash, expires_at
                    )
                    VALUES (
                        :id, :user_id, :op_id, :action, 'PENDING', :req_hash,
                        NOW() + make_interval(secs => :secs)
                    )
                    """
                ),
                {
                    "id": approval_id,
                    "user_id": user_id,
                    "op_id": operation_id,
                    "action": action,
                    "req_hash": request_hash,
                    "secs": ttl_seconds,
                },
            )

    async def decide_approval(
        self,
        *,
        approval_id: uuid.UUID,
        user_id: str,
        decision: str,
        approver_id: str,
        request_hash: str,
    ) -> dict[str, Any]:
        """Validate request_hash, expiry, and user_id, then record approval decision."""
        if decision not in ("APPROVED", "REJECTED"):
            raise ValueError(f"Invalid approval decision: {decision!r}")
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT id, user_id, operation_id, status, request_hash,
                               (expires_at <= NOW()) AS expired
                        FROM audit.approvals
                        WHERE id = :id AND user_id = :uid
                        FOR UPDATE
                        """
                    ),
                    {"id": approval_id, "uid": user_id},
                )
            ).mappings().first()
            if row is None:
                raise KeyError("Approval request not found in user scope")
            if row["request_hash"] != request_hash:
                raise ValueError("request_hash mismatch")
            if row["expired"]:
                raise ValueError("Approval request has expired")
            if row["status"] != "PENDING":
                raise ValueError(f"Approval already decided: {row['status']}")

            await conn.execute(
                text(
                    """
                    UPDATE audit.approvals
                    SET status = :status,
                        approver_id = :approver,
                        decided_at = NOW()
                    WHERE id = :id
                    """
                ),
                {"status": decision, "approver": approver_id, "id": approval_id},
            )
            return {
                "approval_id": str(approval_id),
                "operation_id": str(row["operation_id"]),
                "status": decision,
                "approver_id": approver_id,
            }

    async def soft_delete_registry_record(
        self,
        *,
        user_id: str,
        memory_id: uuid.UUID,
    ) -> bool:
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text(
                    """
                    UPDATE memory.memory_registry
                    SET state = 'DELETED', deleted_at = NOW(), updated_at = NOW()
                    WHERE user_id = :uid AND (id = :mid OR mem0_id = :mid) AND deleted_at IS NULL
                    """
                ),
                {"uid": user_id, "mid": memory_id},
            )
            return bool(res.rowcount and res.rowcount > 0)

    async def update_registry_record(
        self,
        *,
        user_id: str,
        memory_id: uuid.UUID,
        memory_type: str | None = None,
        importance: float | None = None,
        confidence: float | None = None,
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE memory.memory_registry
                    SET type = COALESCE(:mtype, type),
                        importance = COALESCE(:imp, importance),
                        confidence = COALESCE(:conf, confidence),
                        version = version + 1,
                        updated_at = NOW()
                    WHERE user_id = :uid AND (id = :mid OR mem0_id = :mid) AND deleted_at IS NULL
                    """
                ),
                {
                    "uid": user_id,
                    "mid": memory_id,
                    "mtype": memory_type,
                    "imp": importance,
                    "conf": confidence,
                },
            )

    async def close(self) -> None:
        await self._engine.dispose()
