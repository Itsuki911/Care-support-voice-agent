"""PostgreSQL-backed LongTermStoreAdapter (durable mem0 schema storage with hybrid search)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from typing import Any
import uuid

from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agent_memory.adapters.mem0_adapter import LongTermHit, _tokenize
from agent_memory.repositories.postgres import normalize_async_pg_url


@dataclass(frozen=True)
class StoredLongTermMemory:
    mem0_id: uuid.UUID
    app_memory_id: uuid.UUID
    user_id: str
    memory_type: str
    text: str
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class PostgresLongTermStore:
    """Durable PostgreSQL store in `mem0.long_term_memories` matching `LongTermStoreAdapter`."""

    def __init__(self, database_url: str, *, engine: AsyncEngine | None = None) -> None:
        self._owns_engine = engine is None
        self._engine: AsyncEngine = engine or create_async_engine(
            normalize_async_pg_url(database_url),
            pool_pre_ping=True,
        )

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(sql_text("CREATE SCHEMA IF NOT EXISTS mem0"))
            await conn.execute(
                sql_text(
                    """
                    CREATE TABLE IF NOT EXISTS mem0.long_term_memories (
                        id UUID PRIMARY KEY,
                        user_id VARCHAR(128) NOT NULL,
                        app_memory_id UUID NOT NULL,
                        operation_id UUID NOT NULL UNIQUE,
                        memory_type VARCHAR(32) NOT NULL DEFAULT 'semantic',
                        content TEXT NOT NULL,
                        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        deleted_at TIMESTAMPTZ
                    )
                    """
                )
            )
            await conn.execute(
                sql_text(
                    """
                    CREATE INDEX IF NOT EXISTS ix_mem0_ltm_user_active
                    ON mem0.long_term_memories (user_id, updated_at DESC)
                    WHERE deleted_at IS NULL
                    """
                )
            )
            await conn.execute(
                sql_text(
                    """
                    CREATE INDEX IF NOT EXISTS ix_mem0_ltm_app_id
                    ON mem0.long_term_memories (user_id, app_memory_id)
                    """
                )
            )

    async def add_memory(
        self,
        *,
        user_id: str,
        text: str,
        memory_type: str,
        operation_id: uuid.UUID,
        app_memory_id: uuid.UUID,
        metadata: dict[str, Any] | None = None,
    ) -> uuid.UUID:
        meta = dict(metadata or {})
        meta.update(
            {
                "user_id": user_id,
                "app_memory_id": str(app_memory_id),
                "operation_id": str(operation_id),
                "memory_type": memory_type,
            }
        )
        mem0_id = uuid.uuid4()
        async with self._engine.begin() as conn:
            existing = (
                await conn.execute(
                    sql_text(
                        "SELECT id FROM mem0.long_term_memories WHERE operation_id = :op_id"
                    ),
                    {"op_id": operation_id},
                )
            ).first()
            if existing is not None:
                return existing.id

            await conn.execute(
                sql_text(
                    """
                    INSERT INTO mem0.long_term_memories (
                        id, user_id, app_memory_id, operation_id, memory_type, content, metadata
                    )
                    VALUES (
                        :id, :user_id, :app_memory_id, :op_id, :mtype, :content, CAST(:meta AS JSONB)
                    )
                    """
                ),
                {
                    "id": mem0_id,
                    "user_id": user_id,
                    "app_memory_id": app_memory_id,
                    "op_id": operation_id,
                    "mtype": memory_type,
                    "content": text,
                    "meta": json.dumps(meta, ensure_ascii=False),
                },
            )
        return mem0_id

    async def _fetch_active_user_rows(
        self, *, user_id: str, limit: int = 500
    ) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    sql_text(
                        """
                        SELECT id, user_id, app_memory_id, memory_type, content, metadata,
                               created_at, updated_at
                        FROM mem0.long_term_memories
                        WHERE user_id = :uid AND deleted_at IS NULL
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"uid": user_id, "lim": limit},
                )
            ).mappings().all()
            return [dict(r) for r in rows]

    async def search_semantic(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 10,
    ) -> list[LongTermHit]:
        rows = await self._fetch_active_user_rows(user_id=user_id, limit=500)
        q_tokens = _tokenize(query)
        hits: list[LongTermHit] = []
        for row in rows:
            content = str(row["content"] or "")
            rec_tokens = _tokenize(content)
            overlap = len(q_tokens & rec_tokens)
            union = len(q_tokens | rec_tokens) or 1
            score = overlap / union
            if score > 0:
                hits.append(
                    LongTermHit(
                        mem0_id=row["id"],
                        user_id=user_id,
                        text=content,
                        score=score,
                        metadata=dict(row["metadata"] or {}),
                    )
                )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]

    async def search_lexical(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 10,
    ) -> list[LongTermHit]:
        rows = await self._fetch_active_user_rows(user_id=user_id, limit=500)
        q_lower = query.strip().lower()
        hits: list[LongTermHit] = []
        for row in rows:
            content = str(row["content"] or "")
            text_lower = content.lower()
            score = 1.0 if q_lower and q_lower in text_lower else 0.0
            if score == 0.0:
                q_terms = [t for t in re.split(r"\s+", q_lower) if t]
                if q_terms:
                    matched = sum(1 for t in q_terms if t in text_lower)
                    score = matched / len(q_terms)
            if score > 0:
                hits.append(
                    LongTermHit(
                        mem0_id=row["id"],
                        user_id=user_id,
                        text=content,
                        score=score,
                        metadata=dict(row["metadata"] or {}),
                    )
                )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]

    async def list_memories(
        self,
        *,
        user_id: str,
        limit: int = 100,
    ) -> list[StoredLongTermMemory]:
        rows = await self._fetch_active_user_rows(user_id=user_id, limit=max(1, min(limit, 500)))
        return [
            StoredLongTermMemory(
                mem0_id=row["id"],
                app_memory_id=row["app_memory_id"],
                user_id=str(row["user_id"]),
                memory_type=str(row["memory_type"]),
                text=str(row["content"]),
                metadata=dict(row["metadata"] or {}),
                created_at=row["created_at"] or datetime.now(timezone.utc),
                updated_at=row["updated_at"] or datetime.now(timezone.utc),
            )
            for row in rows
        ]

    async def get_by_app_memory_id(
        self,
        *,
        user_id: str,
        app_memory_id: uuid.UUID,
    ) -> StoredLongTermMemory | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    sql_text(
                        """
                        SELECT id, user_id, app_memory_id, memory_type, content, metadata,
                               created_at, updated_at
                        FROM mem0.long_term_memories
                        WHERE user_id = :uid
                          AND (app_memory_id = :mid OR id = :mid)
                          AND deleted_at IS NULL
                        LIMIT 1
                        """
                    ),
                    {"uid": user_id, "mid": app_memory_id},
                )
            ).mappings().first()
            if row is None:
                return None
            return StoredLongTermMemory(
                mem0_id=row["id"],
                app_memory_id=row["app_memory_id"],
                user_id=str(row["user_id"]),
                memory_type=str(row["memory_type"]),
                text=str(row["content"]),
                metadata=dict(row["metadata"] or {}),
                created_at=row["created_at"] or datetime.now(timezone.utc),
                updated_at=row["updated_at"] or datetime.now(timezone.utc),
            )

    async def update_by_app_memory_id(
        self,
        *,
        user_id: str,
        app_memory_id: uuid.UUID,
        content: str | None = None,
        memory_type: str | None = None,
    ) -> StoredLongTermMemory | None:
        existing = await self.get_by_app_memory_id(user_id=user_id, app_memory_id=app_memory_id)
        if existing is None:
            return None
        new_content = content if content is not None else existing.text
        new_type = memory_type if memory_type is not None else existing.memory_type
        async with self._engine.begin() as conn:
            await conn.execute(
                sql_text(
                    """
                    UPDATE mem0.long_term_memories
                    SET content = :content,
                        memory_type = :mtype,
                        updated_at = NOW()
                    WHERE id = :id AND user_id = :uid AND deleted_at IS NULL
                    """
                ),
                {
                    "content": new_content,
                    "mtype": new_type,
                    "id": existing.mem0_id,
                    "uid": user_id,
                },
            )
        return await self.get_by_app_memory_id(user_id=user_id, app_memory_id=existing.app_memory_id)

    async def soft_delete_by_app_memory_id(
        self,
        *,
        user_id: str,
        app_memory_id: uuid.UUID,
    ) -> bool:
        async with self._engine.begin() as conn:
            res = await conn.execute(
                sql_text(
                    """
                    UPDATE mem0.long_term_memories
                    SET deleted_at = NOW(), updated_at = NOW()
                    WHERE user_id = :uid
                      AND (app_memory_id = :mid OR id = :mid)
                      AND deleted_at IS NULL
                    """
                ),
                {"uid": user_id, "mid": app_memory_id},
            )
            return bool(res.rowcount and res.rowcount > 0)

    async def close(self) -> None:
        if self._owns_engine:
            await self._engine.dispose()
