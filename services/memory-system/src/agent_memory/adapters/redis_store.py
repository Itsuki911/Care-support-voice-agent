"""Redis Working / Short-term memory store under `am:v1:` namespace (Design Section 7)."""

from __future__ import annotations

import re

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from agent_memory.contracts.events import ShortTermWindowPayload, WorkingStatePayload

MEMORY_REDIS_NAMESPACE = "am:v1"
DEFAULT_SESSION_TTL_SECONDS = 86400  # session end + 24h (Design Section 7)
_SAFE_SESSION_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")


def memory_key(session_id: str, suffix: str) -> str:
    if not _SAFE_SESSION_RE.fullmatch(session_id):
        raise ValueError(f"Invalid session_id: {session_id!r}")
    return f"{MEMORY_REDIS_NAMESPACE}:{session_id}:{suffix}"


class RedisMemoryStore:
    """Manages short-term and working memory in Redis without colliding with `ccsdk:v1:`."""

    def __init__(
        self,
        redis_url: str,
        *,
        socket_timeout: float = 1.0,
        default_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
    ) -> None:
        self._client = aioredis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=socket_timeout,
            socket_timeout=socket_timeout,
        )
        self._ttl = default_ttl_seconds

    async def set_working_state(
        self,
        *,
        user_id: str,
        session_id: str,
        payload: WorkingStatePayload,
        ttl_seconds: int | None = None,
    ) -> None:
        key = memory_key(session_id, "working")
        # Bind user_id inside stored envelope to prevent cross-user retrieval
        envelope = f'{{"user_id":"{user_id}","data":{payload.model_dump_json()}}}'
        await self._client.set(key, envelope, ex=ttl_seconds or self._ttl)

    async def get_working_state(
        self,
        *,
        user_id: str,
        session_id: str,
    ) -> WorkingStatePayload | None:
        import json

        key = memory_key(session_id, "working")
        raw = await self._client.get(key)
        if raw is None:
            return None
        doc = json.loads(raw)
        if doc.get("user_id") != user_id:
            return None
        return WorkingStatePayload.model_validate(doc["data"])

    async def set_short_term(
        self,
        *,
        user_id: str,
        session_id: str,
        payload: ShortTermWindowPayload,
        ttl_seconds: int | None = None,
    ) -> None:
        key = memory_key(session_id, "short")
        envelope = f'{{"user_id":"{user_id}","data":{payload.model_dump_json()}}}'
        await self._client.set(key, envelope, ex=ttl_seconds or self._ttl)

    async def get_short_term(
        self,
        *,
        user_id: str,
        session_id: str,
    ) -> ShortTermWindowPayload | None:
        import json

        key = memory_key(session_id, "short")
        raw = await self._client.get(key)
        if raw is None:
            return None
        doc = json.loads(raw)
        if doc.get("user_id") != user_id:
            return None
        return ShortTermWindowPayload.model_validate(doc["data"])

    async def delete_session_keys(self, session_id: str) -> None:
        await self._client.delete(
            memory_key(session_id, "working"),
            memory_key(session_id, "short"),
            memory_key(session_id, "summary"),
            memory_key(session_id, "config"),
        )

    async def health_check(self) -> bool:
        try:
            return bool(await self._client.ping())
        except RedisError:
            return False

    async def close(self) -> None:
        await self._client.aclose()
