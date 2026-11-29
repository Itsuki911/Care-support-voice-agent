"""Mem0 OSS (mem0ai==2.2.1) implementation of BaseMemoryService with full compatibility layer.

Key guarantees:
- Disables Mem0 telemetry (MEM0_TELEMETRY=False) before importing mem0.
- Uses local PostgreSQL + pgvector (`mem0_memories`) and Ollama embeddings (NO reranker).
- Enforces strict per-user isolation (user_id cannot be overridden by metadata_filter).
- Preserves MemoryRecord / MemorySearchResult / ProcessConversationResult contracts and
  PostgreSQL `memory_history` audit trail (backend='mem0', external_memory_id=<uuid>).
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from database.config import BASE_DIR, MemorySettings, normalize_pg_connection_string
from database.connection import DatabaseManager
from memory.interfaces.memory_repository import BaseMemoryRepository
from memory.interfaces.memory_service import BaseMemoryService
from memory.models.memory import (
    ConsolidationAction,
    ConversationMessage,
    ExtractedMemory,
    MemoryCreate,
    MemoryRecord,
    MemorySearchResult,
    MemoryType,
    MemoryUpdate,
    ProcessConversationResult,
)
from memory.observability import NOOP_TRACER, MemoryTracer
from memory.providers.llm_extractor import OpenRouterMemoryLLM
from memory.services.extraction import MemoryExtractionService

logger = logging.getLogger("care-support-voice-agent.memory.mem0")


def _configure_mem0_env() -> str:
    """Disable Mem0 external telemetry and set workspace-local MEM0_DIR before import."""
    os.environ["MEM0_TELEMETRY"] = "False"
    mem0_dir = os.environ.get("MEM0_DIR") or str(BASE_DIR / ".mem0")
    os.environ["MEM0_DIR"] = mem0_dir
    os.makedirs(mem0_dir, exist_ok=True)
    return mem0_dir


def _parse_iso(value: Any, fallback: datetime | None = None) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return fallback or datetime.now(timezone.utc)


def _safe_uuid(raw: Any) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return uuid.uuid5(uuid.NAMESPACE_URL, f"mem0:{raw}")


def _sanitize_metadata_filter(metadata_filter: dict[str, Any] | None) -> dict[str, Any]:
    """Copy optional metadata filter while preventing user_id / entity scope override."""
    if not metadata_filter or not isinstance(metadata_filter, dict):
        return {}
    return {
        k: v
        for k, v in metadata_filter.items()
        if k not in ("user_id", "agent_id", "run_id")
    }


def _is_expired(expires_at: datetime | None, now: datetime) -> bool:
    return expires_at is not None and expires_at <= now


def build_mem0_config(settings: MemorySettings) -> dict[str, Any]:
    """Build a verified mem0ai==2.2.1 AsyncMemory config dict (no reranker, no telemetry)."""
    mem0_dir = _configure_mem0_env()
    dsn = normalize_pg_connection_string(settings.database_url)
    config: dict[str, Any] = {
        "version": "v1.1",
        "history_db_path": os.path.join(mem0_dir, "history.db"),
        "vector_store": {
            "provider": "pgvector",
            "config": {
                "collection_name": settings.mem0_collection_name,
                "embedding_model_dims": settings.embedding_dimension,
                "connection_string": dsn,
                "hnsw": True,
                "diskann": False,
                "minconn": 1,
                "maxconn": 5,
            },
        },
        "embedder": {
            "provider": "ollama",
            "config": {
                "model": settings.embedding_model,
                "embedding_dims": settings.embedding_dimension,
                "ollama_base_url": settings.ollama_base_url,
            },
        },
        "llm": {
            "provider": "openai",
            "config": {
                "model": settings.llm_model,
                "api_key": settings.llm_api_key or "not-configured",
                "openai_base_url": settings.llm_base_url,
                "temperature": settings.llm_temperature,
                "max_tokens": settings.llm_max_tokens,
            },
        },
    }
    if settings.custom_instructions.strip():
        config["custom_instructions"] = settings.custom_instructions.strip()
    return config


class Mem0MemoryService(BaseMemoryService):
    """Mem0 OSS adapter implementing BaseMemoryService with policy, isolation, and PG audit."""

    backend_name = "mem0"

    def __init__(
        self,
        *,
        settings: MemorySettings,
        db: DatabaseManager,
        repository: BaseMemoryRepository,
        extraction_service: MemoryExtractionService,
        consolidator: OpenRouterMemoryLLM,
        mem0_client: Any | None = None,
        tracer: MemoryTracer | None = None,
    ) -> None:
        self._settings = settings
        self._db = db
        self._repository = repository
        self._extraction = extraction_service
        self._consolidator = consolidator
        self._client = mem0_client
        self._client_lock = asyncio.Lock()
        self._user_locks: dict[str, asyncio.Lock] = {}
        self._tracer = tracer or NOOP_TRACER
        self._mem0_version = "2.2.1"

    def _lock_for_user(self, user_id: str) -> asyncio.Lock:
        lock = self._user_locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            self._user_locks[user_id] = lock
        return lock

    async def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        async with self._client_lock:
            if self._client is not None:
                return self._client
            _configure_mem0_env()
            import mem0
            from mem0 import AsyncMemory

            self._mem0_version = getattr(mem0, "__version__", "unknown")
            config = build_mem0_config(self._settings)
            self._client = await asyncio.to_thread(AsyncMemory.from_config, config)
            return self._client

    def _record_from_item(self, item: dict[str, Any], *, default_user_id: str) -> MemoryRecord:
        meta = dict(item.get("metadata") or {})
        now = datetime.now(timezone.utc)
        created_at = _parse_iso(meta.get("created_at") or item.get("created_at"), now)
        updated_at = _parse_iso(meta.get("updated_at") or item.get("updated_at"), created_at)
        expires_raw = meta.get("expires_at") or item.get("expiration_date")
        expires_at = _parse_iso(expires_raw, None) if expires_raw else None
        user_id = str(item.get("user_id") or meta.get("user_id") or default_user_id)
        content = str(item.get("memory") or item.get("data") or "").strip()
        return MemoryRecord(
            id=_safe_uuid(item.get("id")),
            user_id=user_id,
            content=content,
            memory_type=str(meta.get("memory_type") or MemoryType.FACT.value),
            embedding_model=str(meta.get("embedding_model") or self._settings.embedding_model),
            embedding_dimension=int(meta.get("embedding_dimension") or self._settings.embedding_dimension),
            importance=float(meta.get("importance", 0.5)),
            confidence=float(meta.get("confidence", 0.8)),
            source_session_id=meta.get("source_session_id"),
            version=int(meta.get("version", 1)),
            created_at=created_at,
            updated_at=updated_at,
            expires_at=expires_at,
        )

    def _search_result_from_item(self, item: dict[str, Any], *, default_user_id: str) -> MemorySearchResult:
        rec = self._record_from_item(item, default_user_id=default_user_id)
        raw_score = item.get("score")
        score = float(raw_score) if raw_score is not None else 0.0
        score = max(0.0, min(1.0, score))
        return MemorySearchResult(
            memory_id=rec.id,
            content=rec.content,
            memory_type=rec.memory_type,
            similarity_score=score,
            importance=rec.importance,
            confidence=rec.confidence,
            source_session_id=rec.source_session_id,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
        )

    async def _write_audit(
        self,
        *,
        user_id: str,
        action: str,
        external_memory_id: str,
        previous_content: str | None = None,
        new_content: str | None = None,
        reason: str | None = None,
        source_session_id: str | None = None,
    ) -> None:
        if not self._settings.audit_history_enabled:
            return
        try:
            await self._repository.ensure_user(user_id)
            async with self._db.session() as session:
                await session.execute(
                    text(
                        """
                        INSERT INTO memory_history
                            (id, memory_id, user_id, action, previous_content, new_content,
                             reason, source_session_id, backend, external_memory_id)
                        VALUES
                            (:id, NULL, :user_id, :action, :previous_content, :new_content,
                             :reason, :source_session_id, 'mem0', :external_memory_id)
                        """
                    ),
                    {
                        "id": uuid.uuid4(),
                        "user_id": user_id,
                        "action": action,
                        "previous_content": previous_content,
                        "new_content": new_content,
                        "reason": reason,
                        "source_session_id": source_session_id,
                        "external_memory_id": external_memory_id,
                    },
                )
        except Exception as exc:
            logger.warning("Failed to write Mem0 PostgreSQL audit entry: %s", exc)

    def _build_metadata(
        self,
        *,
        memory_type: str,
        importance: float,
        confidence: float,
        source_session_id: str | None,
        version: int,
        created_at: datetime,
        updated_at: datetime,
        expires_at: datetime | None,
    ) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "memory_type": memory_type,
            "importance": float(importance),
            "confidence": float(confidence),
            "source_session_id": source_session_id,
            "version": int(version),
            "embedding_model": self._settings.embedding_model,
            "embedding_dimension": self._settings.embedding_dimension,
            "created_at": created_at.isoformat(),
            "updated_at": updated_at.isoformat(),
        }
        if expires_at is not None:
            meta["expires_at"] = expires_at.isoformat()
        return meta

    async def _check_user_limit(self, user_id: str) -> bool:
        """Return True if adding a new memory is allowed under max_memories_per_user."""
        limit = self._settings.max_memories_per_user
        if limit is None:
            return True
        existing = await self.list_memories(user_id, limit=limit + 1)
        return len(existing) < limit

    async def search_memory(
        self,
        user_id: str,
        query: str,
        *,
        limit: int | None = None,
        min_similarity: float | None = None,
    ) -> list[MemorySearchResult]:
        cleaned = query.strip()
        if not cleaned:
            return []

        top_k = max(1, min(limit if limit is not None else self._settings.default_search_limit, 50))
        threshold = (
            min_similarity if min_similarity is not None else self._settings.similarity_threshold
        )
        filters: dict[str, Any] = {"user_id": user_id}
        filters.update(_sanitize_metadata_filter(self._settings.metadata_filter))

        with self._tracer.span(
            "memory.retrieval",
            user_id=user_id,
            memory_backend="mem0",
            mem0_version=self._mem0_version,
            embedding_model=self._settings.embedding_model,
            limit=top_k,
            min_similarity=threshold,
        ) as span:
            client = await self._get_client()
            raw = await asyncio.wait_for(
                client.search(
                    cleaned,
                    top_k=max(top_k * 2, top_k),
                    filters=filters,
                    threshold=threshold,
                    rerank=False,
                    show_expired=not self._settings.exclude_expired_memories,
                ),
                timeout=self._settings.search_timeout_seconds,
            )
            items = raw.get("results", []) if isinstance(raw, dict) else list(raw or [])
            now = datetime.now(timezone.utc)
            results: list[MemorySearchResult] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                rec = self._record_from_item(item, default_user_id=user_id)
                if rec.user_id != user_id:
                    continue
                if self._settings.exclude_expired_memories and _is_expired(rec.expires_at, now):
                    continue
                sr = self._search_result_from_item(item, default_user_id=user_id)
                if sr.similarity_score < threshold:
                    continue
                results.append(sr)
                if len(results) >= top_k:
                    break
            span.set(result_count=len(results))
            return results

    async def search_memory_safe(
        self,
        user_id: str,
        query: str,
        *,
        limit: int | None = None,
        min_similarity: float | None = None,
    ) -> list[MemorySearchResult]:
        try:
            return await self.search_memory(
                user_id, query, limit=limit, min_similarity=min_similarity
            )
        except Exception as exc:
            logger.warning("Mem0 memory retrieval unavailable (continuing conversation): %s", exc)
            return []

    async def add_memory(self, memory: MemoryCreate) -> MemoryRecord:
        """Directly store a memory via Mem0 infer=False without LLM re-extraction."""
        now = datetime.now(timezone.utc)
        expires_at = memory.expires_at
        if expires_at is None and self._settings.default_ttl_days is not None:
            expires_at = now + timedelta(days=self._settings.default_ttl_days)

        if not await self._check_user_limit(memory.user_id):
            raise RuntimeError(
                f"max_memories_per_user ({self._settings.max_memories_per_user}) reached for user {memory.user_id}"
            )

        meta = self._build_metadata(
            memory_type=memory.memory_type,
            importance=memory.importance,
            confidence=memory.confidence,
            source_session_id=memory.source_session_id,
            version=1,
            created_at=now,
            updated_at=now,
            expires_at=expires_at,
        )
        exp_date = expires_at.strftime("%Y-%m-%d") if expires_at is not None else None

        with self._tracer.span(
            "memory.add",
            user_id=memory.user_id,
            memory_backend="mem0",
            mem0_version=self._mem0_version,
            memory_type=memory.memory_type,
        ) as span:
            client = await self._get_client()
            raw = await client.add(
                memory.content,
                user_id=memory.user_id,
                metadata=meta,
                infer=False,
                expiration_date=exp_date,
            )
            results = raw.get("results", []) if isinstance(raw, dict) else []
            created_id = _safe_uuid(results[0]["id"]) if results and isinstance(results[0], dict) and results[0].get("id") else uuid.uuid4()
            await self._write_audit(
                user_id=memory.user_id,
                action="ADD",
                external_memory_id=str(created_id),
                new_content=memory.content,
                reason="direct_add",
                source_session_id=memory.source_session_id,
            )
            span.set(memory_id=str(created_id))
            return MemoryRecord(
                id=created_id,
                user_id=memory.user_id,
                content=memory.content,
                memory_type=memory.memory_type,
                embedding_model=self._settings.embedding_model,
                embedding_dimension=self._settings.embedding_dimension,
                importance=memory.importance,
                confidence=memory.confidence,
                source_session_id=memory.source_session_id,
                version=1,
                created_at=now,
                updated_at=now,
                expires_at=expires_at,
            )

    async def get_memory(self, user_id: str, memory_id: uuid.UUID) -> MemoryRecord | None:
        client = await self._get_client()
        raw = await client.get(str(memory_id))
        if not raw or not isinstance(raw, dict):
            return None
        rec = self._record_from_item(raw, default_user_id="")
        if rec.user_id != user_id:
            return None
        return rec

    async def update_memory(
        self, user_id: str, memory_id: uuid.UUID, patch: MemoryUpdate
    ) -> MemoryRecord | None:
        existing = await self.get_memory(user_id, memory_id)
        if existing is None:
            return None

        now = datetime.now(timezone.utc)
        new_content = patch.content if patch.content is not None else existing.content
        new_type = patch.memory_type if patch.memory_type is not None else existing.memory_type
        new_imp = patch.importance if patch.importance is not None else existing.importance
        new_conf = patch.confidence if patch.confidence is not None else existing.confidence
        new_sess = patch.source_session_id if patch.source_session_id is not None else existing.source_session_id
        new_exp = patch.expires_at if patch.expires_at is not None else existing.expires_at
        new_version = existing.version + 1

        meta = self._build_metadata(
            memory_type=new_type,
            importance=new_imp,
            confidence=new_conf,
            source_session_id=new_sess,
            version=new_version,
            created_at=existing.created_at,
            updated_at=now,
            expires_at=new_exp,
        )
        exp_date = new_exp.strftime("%Y-%m-%d") if new_exp is not None else None

        client = await self._get_client()
        await client.update(
            str(memory_id),
            text=new_content,
            metadata=meta,
            expiration_date=exp_date,
        )
        await self._write_audit(
            user_id=user_id,
            action="UPDATE",
            external_memory_id=str(memory_id),
            previous_content=existing.content,
            new_content=new_content,
            reason=patch.reason or "updated",
            source_session_id=new_sess,
        )
        return MemoryRecord(
            id=memory_id,
            user_id=user_id,
            content=new_content,
            memory_type=new_type,
            embedding_model=self._settings.embedding_model,
            embedding_dimension=self._settings.embedding_dimension,
            importance=new_imp,
            confidence=new_conf,
            source_session_id=new_sess,
            version=new_version,
            created_at=existing.created_at,
            updated_at=now,
            expires_at=new_exp,
        )

    async def delete_memory(
        self,
        user_id: str,
        memory_id: uuid.UUID,
        *,
        reason: str = "deleted",
        source_session_id: str | None = None,
    ) -> bool:
        existing = await self.get_memory(user_id, memory_id)
        if existing is None:
            return False
        client = await self._get_client()
        await client.delete(str(memory_id))
        await self._write_audit(
            user_id=user_id,
            action="DELETE",
            external_memory_id=str(memory_id),
            previous_content=existing.content,
            reason=reason,
            source_session_id=source_session_id,
        )
        return True

    async def list_memories(self, user_id: str, *, limit: int = 100) -> list[MemoryRecord]:
        client = await self._get_client()
        fetch_limit = max(limit * 2, 100)
        raw = await client.get_all(
            filters={"user_id": user_id},
            limit=fetch_limit,
            show_expired=not self._settings.exclude_expired_memories,
        )
        items = raw.get("results", []) if isinstance(raw, dict) else list(raw or [])
        now = datetime.now(timezone.utc)
        records: list[MemoryRecord] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            rec = self._record_from_item(item, default_user_id=user_id)
            if rec.user_id != user_id:
                continue
            if self._settings.exclude_expired_memories and _is_expired(rec.expires_at, now):
                continue
            records.append(rec)
        records.sort(key=lambda r: r.updated_at, reverse=True)
        return records[:limit]

    async def list_conversation(
        self, user_id: str, session_id: str, *, limit: int = 100
    ) -> list[ConversationMessage]:
        return await self._repository.list_conversation_messages(
            user_id, session_id, limit=limit
        )

    async def process_conversation(
        self,
        user_id: str,
        session_id: str,
        messages: list[ConversationMessage],
    ) -> ProcessConversationResult:
        result = ProcessConversationResult(session_id=session_id, user_id=user_id)
        if not messages:
            return result

        with self._tracer.span(
            "memory.process_conversation",
            user_id=user_id,
            session_id=session_id,
            memory_backend="mem0",
            mem0_version=self._mem0_version,
            llm_model=self._settings.llm_model,
            memory_llm_mode=self._settings.memory_llm_mode,
            message_count=len(messages),
        ) as span:
            normalized = [
                m.model_copy(update={"user_id": user_id, "session_id": session_id})
                for m in messages
            ]
            saved = await self._repository.save_conversation_messages(normalized)
            result.saved_messages = len(saved)

            # Respect auto_extraction_enabled and infer (never dump raw messages when infer=False)
            if not self._settings.auto_extraction_enabled or not self._settings.infer:
                span.set(saved_messages=result.saved_messages, extracted_count=0, skipped_extraction=True)
                return result

            extraction_input = (
                [m for m in normalized if m.role == "user"]
                if self._settings.user_messages_only
                else normalized
            )
            if not extraction_input:
                return result

            try:
                raw_extracted = await self._extraction.extract(
                    extraction_input, session_id=session_id, raise_on_error=True
                )
            except Exception as exc:
                result.errors.append(f"extraction_error: {exc}")
                span.set_error(exc)
                span.set(saved_messages=result.saved_messages, extracted_count=0, error_count=len(result.errors))
                return result

            # Pre-persistence policy filtering
            allowed_types = set(self._settings.allowed_memory_types)
            filtered: list[ExtractedMemory] = []
            for cand in raw_extracted:
                if cand.importance < self._settings.min_importance:
                    continue
                if cand.confidence < self._settings.min_confidence:
                    continue
                if cand.memory_type not in allowed_types:
                    continue
                filtered.append(cand)
                if len(filtered) >= self._settings.max_memories_per_extraction:
                    break

            result.extracted_count = len(filtered)
            if not filtered:
                span.set(saved_messages=result.saved_messages, extracted_count=0)
                return result

            async with self._lock_for_user(user_id):
                for candidate in filtered:
                    try:
                        await self._consolidate_candidate(user_id, candidate, result)
                    except Exception as exc:
                        logger.warning("Mem0 consolidation failed for user %s: %s", user_id, exc)
                        result.errors.append(str(exc))

            span.set(
                saved_messages=result.saved_messages,
                extracted_count=result.extracted_count,
                added_count=len(result.added_ids),
                updated_count=len(result.updated_ids),
                deleted_count=len(result.deleted_ids),
                noop_count=result.noop_count,
                error_count=len(result.errors),
            )
            return result

    async def _consolidate_candidate(
        self,
        user_id: str,
        candidate: ExtractedMemory,
        result: ProcessConversationResult,
    ) -> None:
        existing = await self.search_memory(
            user_id,
            candidate.content,
            limit=5,
            min_similarity=0.35,
        )

        # Fast-path duplicate suppression
        if self._settings.deduplication_enabled:
            norm_cand = candidate.content.strip().lower()
            for item in existing:
                if item.content.strip().lower() == norm_cand:
                    result.noop_count += 1
                    return
                if item.similarity_score >= self._settings.deduplication_threshold:
                    result.noop_count += 1
                    return

        if not self._settings.auto_consolidation_enabled or not existing:
            rec = await self.add_memory(
                MemoryCreate(
                    user_id=user_id,
                    content=candidate.content,
                    memory_type=candidate.memory_type,
                    importance=candidate.importance,
                    confidence=candidate.confidence,
                    source_session_id=candidate.source_session_id,
                )
            )
            result.added_ids.append(rec.id)
            return

        decision = await self._consolidator.decide_consolidation(candidate, existing)
        valid_ids = {item.memory_id for item in existing}

        if decision.action == ConsolidationAction.ADD:
            rec = await self.add_memory(
                MemoryCreate(
                    user_id=user_id,
                    content=decision.merged_content or candidate.content,
                    memory_type=decision.memory_type or candidate.memory_type,
                    importance=decision.importance if decision.importance is not None else candidate.importance,
                    confidence=decision.confidence if decision.confidence is not None else candidate.confidence,
                    source_session_id=candidate.source_session_id,
                )
            )
            result.added_ids.append(rec.id)
        elif decision.action == ConsolidationAction.UPDATE:
            if not self._settings.auto_update_enabled or decision.target_memory_id not in valid_ids:
                result.noop_count += 1
                return
            updated = await self.update_memory(
                user_id,
                decision.target_memory_id,
                MemoryUpdate(
                    content=decision.merged_content or candidate.content,
                    memory_type=decision.memory_type or candidate.memory_type,
                    importance=decision.importance if decision.importance is not None else candidate.importance,
                    confidence=decision.confidence if decision.confidence is not None else candidate.confidence,
                    source_session_id=candidate.source_session_id,
                    reason=decision.reason or "consolidated_update",
                ),
            )
            if updated is not None:
                result.updated_ids.append(updated.id)
            else:
                result.noop_count += 1
        elif decision.action == ConsolidationAction.DELETE:
            if (
                not self._settings.auto_delete_enabled
                or not self._settings.contradiction_detection
                or decision.target_memory_id not in valid_ids
            ):
                result.noop_count += 1
                return
            deleted = await self.delete_memory(
                user_id,
                decision.target_memory_id,
                reason=decision.reason or "consolidated_delete",
                source_session_id=candidate.source_session_id,
            )
            if deleted:
                result.deleted_ids.append(decision.target_memory_id)
            else:
                result.noop_count += 1
        else:
            result.noop_count += 1
