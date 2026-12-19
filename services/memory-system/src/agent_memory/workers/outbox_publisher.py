"""Outbox Publisher: delivers durable PG queue.outbox rows to Redis Streams (Design Section 11)."""

from __future__ import annotations

import redis.asyncio as aioredis

from agent_memory.repositories.postgres import MemoryPostgresRepository

DEFAULT_STREAM_KEY = "am:v1:streams:update"


class OutboxPublisher:
    """Publishes PENDING PostgreSQL outbox rows to Redis Streams (IDs only, no raw secrets)."""

    def __init__(
        self,
        *,
        pg_repo: MemoryPostgresRepository,
        redis_url: str,
        stream_key: str = DEFAULT_STREAM_KEY,
        max_stream_len: int = 10_000,
    ) -> None:
        self._pg = pg_repo
        self._redis = aioredis.from_url(redis_url, decode_responses=True)
        self._stream_key = stream_key
        self._max_stream_len = max_stream_len

    async def publish_once(self, *, limit: int = 20) -> int:
        rows = await self._pg.claim_pending_outbox(limit=limit)
        published = 0
        for row in rows:
            payload = row["payload"] or {}
            fields = {
                "task_id": str(row["task_id"]),
                "event_id": str(row["event_id"]),
                "schema_version": str(payload.get("schema_version", 1)),
            }
            stream_id = await self._redis.xadd(
                self._stream_key,
                fields,
                maxlen=self._max_stream_len,
                approximate=True,
            )
            await self._pg.mark_outbox_published(
                outbox_id=row["id"],
                stream_id=str(stream_id),
            )
            published += 1
        return published

    async def close(self) -> None:
        await self._redis.aclose()
