"""Tests for MemorySystemService HTTP adapter, factory wiring, and graceful fallback."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid

import httpx
import pytest

from database.config import MemorySettings
from memory.factory import create_memory_runtime
from memory.interfaces.memory_service import BaseMemoryService
from memory.models.memory import (
    ConversationMessage,
    MemoryCreate,
    MemoryRecord,
    MemorySearchResult,
    MemoryUpdate,
    ProcessConversationResult,
)
from memory.services.memory_system_service import MemorySystemService


class _StubFallbackService(BaseMemoryService):
    def __init__(self) -> None:
        self.called: list[str] = []

    async def search_memory(self, user_id, query, *, limit=None, min_similarity=None):
        self.called.append("search_memory")
        now = datetime.now(timezone.utc)
        return [
            MemorySearchResult(
                memory_id=uuid.uuid4(),
                content="fallback memory",
                memory_type="fact",
                similarity_score=0.9,
                created_at=now,
                updated_at=now,
            )
        ]

    async def add_memory(self, memory: MemoryCreate) -> MemoryRecord:
        self.called.append("add_memory")
        now = datetime.now(timezone.utc)
        return MemoryRecord(
            id=uuid.uuid4(),
            user_id=memory.user_id,
            content=memory.content,
            memory_type=memory.memory_type,
            embedding_model="test",
            embedding_dimension=768,
            importance=memory.importance,
            confidence=memory.confidence,
            created_at=now,
            updated_at=now,
        )

    async def get_memory(self, user_id, memory_id):
        self.called.append("get_memory")
        return None

    async def update_memory(self, user_id, memory_id, patch):
        self.called.append("update_memory")
        return None

    async def delete_memory(self, user_id, memory_id, *, reason="deleted", source_session_id=None):
        self.called.append("delete_memory")
        return True

    async def list_memories(self, user_id, *, limit=100):
        self.called.append("list_memories")
        return []

    async def process_conversation(self, user_id, session_id, messages):
        self.called.append("process_conversation")
        return ProcessConversationResult(session_id=session_id, user_id=user_id, saved_messages=len(messages))


def _make_settings(backend: str = "memory_system") -> MemorySettings:
    return MemorySettings(
        database_url="postgresql+psycopg://localhost:5432/care_support",
        ollama_base_url="http://127.0.0.1:11434",
        embedding_model="embeddinggemma-2:270m",
        embedding_dimension=768,
        default_search_limit=5,
        similarity_threshold=0.0,
        llm_base_url="https://openrouter.ai/api/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        db_timeout_seconds=5.0,
        ollama_timeout_seconds=5.0,
        memory_backend=backend,
        memory_system_base_url="http://memory-system.local",
        memory_system_service_token="test-token",
        memory_system_timeout_seconds=2.0,
    )


@pytest.mark.asyncio
async def test_memory_system_service_crud_and_events():
    created_id = str(uuid.uuid4())
    seen_paths: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append((request.method, request.url.path))
        assert request.headers.get("Authorization") == "Bearer test-token"
        assert request.headers.get("X-Authenticated-User-Id") == "u-1"

        if request.method == "POST" and request.url.path == "/v1/memories":
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                201,
                json={
                    "status": "ok",
                    "data": {
                        "id": created_id,
                        "user_id": "u-1",
                        "content": body["content"],
                        "memory_type": body["memory_type"],
                        "source_session_id": body.get("source_session_id"),
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    },
                },
            )
        if request.method == "POST" and request.url.path == "/v1/memories/search":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "data": {
                        "items": [
                            {
                                "id": created_id,
                                "mem0_id": str(uuid.uuid4()),
                                "type": "semantic",
                                "text": "コーヒーが好き",
                                "score": 0.92,
                                "version": 1,
                            }
                        ]
                    },
                },
            )
        if request.method == "GET" and request.url.path == "/v1/memories":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "data": {
                        "items": [
                            {
                                "id": created_id,
                                "user_id": "u-1",
                                "content": "コーヒーが好き",
                                "memory_type": "preference",
                                "created_at": datetime.now(timezone.utc).isoformat(),
                                "updated_at": datetime.now(timezone.utc).isoformat(),
                            }
                        ],
                        "count": 1,
                    },
                },
            )
        if request.method == "POST" and request.url.path == "/v1/events":
            body = json.loads(request.content.decode("utf-8"))
            assert body["event_type"] == "conversation.turn_committed"
            assert body["sequence"] >= 1
            return httpx.Response(
                202,
                json={"status": "accepted", "data": {"task_id": str(uuid.uuid4()), "task_status": "ACCEPTED"}},
            )
        if request.method == "DELETE" and request.url.path == f"/v1/memories/{created_id}":
            return httpx.Response(200, json={"status": "ok", "data": {"deleted": True}})
        return httpx.Response(404)

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://memory-system.local",
    )
    svc = MemorySystemService(settings=_make_settings(), http_client=client)
    try:
        rec = await svc.add_memory(
            MemoryCreate(user_id="u-1", content="コーヒーが好き", memory_type="preference")
        )
        assert str(rec.id) == created_id

        hits = await svc.search_memory("u-1", "コーヒー")
        assert len(hits) == 1
        assert hits[0].content == "コーヒーが好き"

        listed = await svc.list_memories("u-1", limit=5)
        assert len(listed) == 1

        proc = await svc.process_conversation(
            "u-1",
            "sess-1",
            [ConversationMessage(user_id="u-1", session_id="sess-1", role="user", content="こんにちは")],
        )
        assert proc.saved_messages == 1

        deleted = await svc.delete_memory("u-1", uuid.UUID(created_id))
        assert deleted is True
        assert ("POST", "/v1/events") in seen_paths
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_memory_system_service_graceful_fallback():
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    fallback = _StubFallbackService()
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(failing_handler),
        base_url="http://memory-system.local",
    )
    svc = MemorySystemService(
        settings=_make_settings(),
        fallback_service=fallback,
        http_client=client,
    )
    try:
        hits = await svc.search_memory("u-1", "test")
        assert len(hits) == 1
        assert hits[0].content == "fallback memory"
        assert "search_memory" in fallback.called
    finally:
        await client.aclose()


def test_factory_wires_memory_system_backend():
    runtime = create_memory_runtime(settings=_make_settings("memory_system"))
    assert runtime.backend == "memory_system"
    assert isinstance(runtime.service, MemorySystemService)
