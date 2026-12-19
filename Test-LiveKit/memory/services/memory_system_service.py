"""BaseMemoryService adapter targeting the new `services/memory-system` HTTP Gateway."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

import httpx

from database.config import MemorySettings
from memory.interfaces.memory_service import BaseMemoryService
from memory.models.memory import (
    ConversationMessage,
    MemoryCreate,
    MemoryRecord,
    MemorySearchResult,
    MemoryUpdate,
    ProcessConversationResult,
)
from memory.observability import NOOP_TRACER, MemoryTracer
from memory.services.extraction import MemoryExtractionService

logger = logging.getLogger("care-support-voice-agent.memory_system_service")


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


class MemorySystemService(BaseMemoryService):
    """Calls `services/memory-system` Gateway over HTTP with graceful fallback."""

    def __init__(
        self,
        *,
        settings: MemorySettings,
        extraction_service: MemoryExtractionService | None = None,
        fallback_service: BaseMemoryService | None = None,
        tracer: MemoryTracer | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._extraction = extraction_service
        self._fallback = fallback_service
        self._tracer = tracer or NOOP_TRACER
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=settings.memory_system_base_url,
            timeout=settings.memory_system_timeout_seconds,
        )

    def _headers(self, user_id: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._settings.memory_system_service_token}",
            "X-Authenticated-User-Id": user_id,
            "X-Request-Id": str(uuid.uuid4()),
        }

    def _to_memory_record(self, data: dict[str, Any], *, fallback_user_id: str) -> MemoryRecord:
        return MemoryRecord(
            id=uuid.UUID(str(data["id"])),
            user_id=str(data.get("user_id") or fallback_user_id),
            content=str(data.get("content") or ""),
            memory_type=str(data.get("memory_type") or "fact"),
            embedding_model=self._settings.embedding_model,
            embedding_dimension=self._settings.embedding_dimension,
            importance=float(data.get("importance", 0.7)),
            confidence=float(data.get("confidence", 0.9)),
            source_session_id=data.get("source_session_id"),
            version=int(data.get("version", 1)),
            created_at=_parse_dt(data.get("created_at")),
            updated_at=_parse_dt(data.get("updated_at")),
        )

    async def search_memory(
        self,
        user_id: str,
        query: str,
        *,
        limit: int | None = None,
        min_similarity: float | None = None,
    ) -> list[MemorySearchResult]:
        top_k = limit or self._settings.default_search_limit
        deadline_ms = max(200, int(self._settings.search_timeout_seconds * 1000))
        payload = {
            "session_id": f"search-{uuid.uuid4().hex[:8]}",
            "query": query,
            "top_k": max(1, min(top_k, 50)),
            "deadline_ms": min(deadline_ms, 10000),
            "max_context_tokens": 1024,
        }
        try:
            resp = await self._client.post(
                "/v1/memories/search",
                headers=self._headers(user_id),
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()
            items = (body.get("data") or {}).get("items") or []
            now = datetime.now(timezone.utc)
            results: list[MemorySearchResult] = []
            for item in items:
                score = float(item.get("score") or 0.0)
                if min_similarity is not None and score < min_similarity:
                    continue
                results.append(
                    MemorySearchResult(
                        memory_id=uuid.UUID(str(item["id"])),
                        content=str(item.get("text") or ""),
                        memory_type=str(item.get("type") or "semantic"),
                        similarity_score=score,
                        created_at=now,
                        updated_at=now,
                    )
                )
            return results
        except Exception as exc:
            logger.warning("memory-system search failed (%s); falling back if available", exc)
            if self._fallback is not None:
                return await self._fallback.search_memory(
                    user_id, query, limit=limit, min_similarity=min_similarity
                )
            raise

    async def add_memory(self, memory: MemoryCreate) -> MemoryRecord:
        payload = {
            "content": memory.content,
            "memory_type": memory.memory_type,
            "source_session_id": memory.source_session_id,
            "importance": memory.importance,
            "confidence": memory.confidence,
        }
        try:
            resp = await self._client.post(
                "/v1/memories",
                headers=self._headers(memory.user_id),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            return self._to_memory_record(data, fallback_user_id=memory.user_id)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 422:
                raise ValueError(exc.response.text) from exc
            logger.warning("memory-system add_memory HTTP error (%s); falling back", exc)
            if self._fallback is not None:
                return await self._fallback.add_memory(memory)
            raise
        except Exception as exc:
            logger.warning("memory-system add_memory failed (%s); falling back", exc)
            if self._fallback is not None:
                return await self._fallback.add_memory(memory)
            raise

    async def get_memory(self, user_id: str, memory_id: uuid.UUID) -> MemoryRecord | None:
        try:
            resp = await self._client.get(
                f"/v1/memories/{memory_id}",
                headers=self._headers(user_id),
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            return self._to_memory_record(data, fallback_user_id=user_id)
        except Exception as exc:
            logger.warning("memory-system get_memory failed (%s); falling back", exc)
            if self._fallback is not None:
                return await self._fallback.get_memory(user_id, memory_id)
            raise

    async def update_memory(
        self, user_id: str, memory_id: uuid.UUID, patch: MemoryUpdate
    ) -> MemoryRecord | None:
        payload: dict[str, Any] = {}
        if patch.content is not None:
            payload["content"] = patch.content
        if patch.memory_type is not None:
            payload["memory_type"] = patch.memory_type
        if patch.importance is not None:
            payload["importance"] = patch.importance
        if patch.confidence is not None:
            payload["confidence"] = patch.confidence
        try:
            resp = await self._client.patch(
                f"/v1/memories/{memory_id}",
                headers=self._headers(user_id),
                json=payload,
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            return self._to_memory_record(data, fallback_user_id=user_id)
        except Exception as exc:
            logger.warning("memory-system update_memory failed (%s); falling back", exc)
            if self._fallback is not None:
                return await self._fallback.update_memory(user_id, memory_id, patch)
            raise

    async def delete_memory(
        self,
        user_id: str,
        memory_id: uuid.UUID,
        *,
        reason: str = "deleted",
        source_session_id: str | None = None,
    ) -> bool:
        try:
            resp = await self._client.delete(
                f"/v1/memories/{memory_id}",
                headers=self._headers(user_id),
            )
            if resp.status_code == 404:
                return False
            resp.raise_for_status()
            return True
        except Exception as exc:
            logger.warning("memory-system delete_memory failed (%s); falling back", exc)
            if self._fallback is not None:
                return await self._fallback.delete_memory(
                    user_id, memory_id, reason=reason, source_session_id=source_session_id
                )
            raise

    async def list_memories(self, user_id: str, *, limit: int = 100) -> list[MemoryRecord]:
        try:
            resp = await self._client.get(
                "/v1/memories",
                headers=self._headers(user_id),
                params={"limit": max(1, min(limit, 500))},
            )
            resp.raise_for_status()
            items = (resp.json().get("data") or {}).get("items") or []
            return [self._to_memory_record(item, fallback_user_id=user_id) for item in items]
        except Exception as exc:
            logger.warning("memory-system list_memories failed (%s); falling back", exc)
            if self._fallback is not None:
                return await self._fallback.list_memories(user_id, limit=limit)
            raise

    async def process_conversation(
        self,
        user_id: str,
        session_id: str,
        messages: list[ConversationMessage],
    ) -> ProcessConversationResult:
        result = ProcessConversationResult(session_id=session_id, user_id=user_id)
        if not messages:
            return result

        # 1. Persist conversation turns durably into services/memory-system via Outbox `/v1/events`
        saved = 0
        for idx, msg in enumerate(messages, start=1):
            event_payload = {
                "event_id": str(uuid.uuid4()),
                "schema_version": 1,
                "event_type": "conversation.turn_committed",
                "occurred_at": (msg.created_at or datetime.now(timezone.utc)).isoformat(),
                "user_id": user_id,
                "session_id": session_id,
                "turn_id": f"{session_id}-turn-{idx}",
                "agent_id": "care-support-voice-agent",
                "config_version": "runtime-v1",
                "owner_epoch": 1,
                "sequence": idx,
                "trace_id": msg.trace_id or uuid.uuid4().hex,
                "payload": {
                    "sequence": idx,
                    "role": msg.role,
                    "content": msg.content,
                    "livekit_item_id": msg.livekit_item_id,
                },
            }
            try:
                resp = await self._client.post(
                    "/v1/events",
                    headers=self._headers(user_id),
                    json=event_payload,
                )
                resp.raise_for_status()
                saved += 1
            except Exception as exc:
                logger.warning("memory-system /v1/events failed (%s); falling back", exc)
                if self._fallback is not None:
                    return await self._fallback.process_conversation(user_id, session_id, messages)
                result.errors.append(f"event_ingest_failed:{type(exc).__name__}")
                return result
        result.saved_messages = saved

        # 2. Extract candidate memories using MemoryExtractionService and commit via `/v1/memories`
        if not self._settings.auto_extraction_enabled or self._extraction is None:
            return result

        try:
            extracted = await self._extraction.extract_from_messages(
                messages,
                user_messages_only=self._settings.user_messages_only,
                min_importance=self._settings.min_importance,
                min_confidence=self._settings.min_confidence,
                max_memories=self._settings.max_memories_per_extraction,
                allowed_types=self._settings.allowed_memory_types,
            )
            result.extracted_count = len(extracted)
            for cand in extracted:
                try:
                    rec = await self.add_memory(
                        MemoryCreate(
                            user_id=user_id,
                            content=cand.content,
                            memory_type=cand.memory_type,
                            importance=cand.importance,
                            confidence=cand.confidence,
                            source_session_id=session_id,
                        )
                    )
                    result.added_ids.append(rec.id)
                except ValueError:
                    # Policy-filtered (e.g., sensitive credential)
                    result.noop_count += 1
        except Exception as exc:
            logger.warning("memory-system conversation extraction failed: %s", exc)
            result.errors.append(f"extraction_failed:{type(exc).__name__}")

        return result

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()
