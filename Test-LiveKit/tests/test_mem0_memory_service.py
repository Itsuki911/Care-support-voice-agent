"""Unit and integration tests for Mem0MemoryService, factory switching, and runtime config."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from agent_runtime_config import load_runtime_config
from database.config import MemorySettings
from memory.factory import create_memory_runtime
from memory.models.memory import (
    ConsolidationAction,
    ConsolidationDecision,
    ConversationMessage,
    ExtractedMemory,
    MemoryCreate,
    MemorySearchResult,
    MemoryUpdate,
)
from memory.services.extraction import MemoryExtractionService
from memory.services.mem0_memory_service import Mem0MemoryService, build_mem0_config
from memory.services.memory_manager import PostgresMemoryService


class _FakeAsyncMemory:
    """In-memory stub matching mem0ai==2.2.1 AsyncMemory contract."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.add_calls: list[dict[str, Any]] = []
        self.search_calls: list[dict[str, Any]] = []

    async def add(
        self,
        messages: Any,
        *,
        user_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        infer: bool = True,
        expiration_date: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.add_calls.append(
            {
                "messages": messages,
                "user_id": user_id,
                "metadata": dict(metadata or {}),
                "infer": infer,
                "expiration_date": expiration_date,
            }
        )
        mid = str(uuid.uuid4())
        text = messages if isinstance(messages, str) else str(messages)
        self.items[mid] = {
            "id": mid,
            "memory": text,
            "user_id": user_id,
            "metadata": dict(metadata or {}),
            "expiration_date": expiration_date,
        }
        return {"results": [{"id": mid, "memory": text, "event": "ADD"}]}

    async def get(self, memory_id: str) -> dict[str, Any] | None:
        return self.items.get(str(memory_id))

    async def get_all(
        self,
        *,
        filters: dict[str, Any] | None = None,
        limit: int = 100,
        show_expired: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        uid = (filters or {}).get("user_id")
        res = [v for v in self.items.values() if uid is None or v.get("user_id") == uid]
        return {"results": res[:limit]}

    async def search(
        self,
        query: str,
        *,
        top_k: int = 20,
        filters: dict[str, Any] | None = None,
        threshold: float = 0.1,
        rerank: bool = False,
        show_expired: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.search_calls.append(
            {"query": query, "top_k": top_k, "filters": dict(filters or {}), "threshold": threshold, "rerank": rerank}
        )
        uid = (filters or {}).get("user_id")
        out = []
        for v in self.items.values():
            if uid is not None and v.get("user_id") != uid:
                continue
            # Simple lexical overlap score for deterministic testing
            q_low = query.lower()
            m_low = str(v["memory"]).lower()
            score = 0.95 if q_low == m_low else (0.85 if any(tok in m_low for tok in q_low.split()) else 0.4)
            if score >= threshold:
                out.append({**v, "score": score})
        out.sort(key=lambda x: x["score"], reverse=True)
        return {"results": out[:top_k]}

    async def update(
        self,
        memory_id: str,
        text: str | None = None,
        metadata: dict[str, Any] | None = None,
        expiration_date: Any = None,
    ) -> dict[str, Any]:
        entry = self.items[str(memory_id)]
        if text is not None:
            entry["memory"] = text
        if metadata is not None:
            entry["metadata"] = dict(metadata)
        entry["expiration_date"] = expiration_date
        return {"message": "Memory updated successfully!"}

    async def delete(self, memory_id: str) -> None:
        self.items.pop(str(memory_id), None)


class _FakeRepository:
    def __init__(self) -> None:
        self.saved_messages: list[ConversationMessage] = []
        self.ensured_users: list[str] = []

    async def ensure_user(self, user_id: str) -> None:
        self.ensured_users.append(user_id)

    async def save_conversation_messages(self, messages: list[ConversationMessage]) -> list[ConversationMessage]:
        self.saved_messages.extend(messages)
        return list(messages)

    async def list_conversation_messages(self, user_id: str, session_id: str, *, limit: int = 100) -> list[ConversationMessage]:
        return [m for m in self.saved_messages if m.user_id == user_id and m.session_id == session_id][:limit]


class _FakeDB:
    class _Ctx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, *args, **kwargs):
            return None

    def session(self):
        return self._Ctx()


class _FakeLLM:
    def __init__(self, extracted: list[ExtractedMemory] | None = None, decision: ConsolidationDecision | None = None) -> None:
        self.extracted = extracted or []
        self.decision = decision or ConsolidationDecision(action=ConsolidationAction.ADD, reason="new")
        self.extract_inputs: list[list[ConversationMessage]] = []

    async def extract_memories(self, messages: list[ConversationMessage], *, session_id: str) -> list[ExtractedMemory]:
        self.extract_inputs.append(list(messages))
        return list(self.extracted)

    async def decide_consolidation(
        self, candidate: ExtractedMemory, existing: list[MemorySearchResult]
    ) -> ConsolidationDecision:
        return self.decision


def _base_settings(**overrides: Any) -> MemorySettings:
    defaults: dict[str, Any] = dict(
        database_url="postgresql+psycopg://localhost:5432/care_support",
        ollama_base_url="http://127.0.0.1:11434",
        embedding_model="embeddinggemma-2:270m",
        embedding_dimension=768,
        default_search_limit=5,
        similarity_threshold=0.0,
        llm_base_url="https://openrouter.ai/api/v1",
        llm_api_key="test-key",
        llm_model="anthropic/claude-haiku-5.5",
        db_timeout_seconds=10.0,
        ollama_timeout_seconds=30.0,
        memory_backend="mem0",
    )
    defaults.update(overrides)
    return MemorySettings(**defaults)


def test_runtime_config_validation_and_reranker_rejection(tmp_path: Path) -> None:
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(
        json.dumps(
            {
                "model": "openai/gpt-6-luna",
                "memory": {
                    "memory_backend": "mem0",
                    "extraction_frequency": "session_end",
                    "memory_llm_mode": "inherit",
                    "top_k": 5,
                    "threshold": 0.3,
                    "allowed_memory_types": ["preference", "habit"],
                    "metadata_filter": {"memory_type": "preference"},
                },
            }
        ),
        encoding="utf-8",
    )
    loaded = load_runtime_config(cfg_file)
    assert loaded["memory"]["memory_backend"] == "mem0"

    # Resolve inherit mode -> adopts chat model while keeping Memory temperature
    resolved = _base_settings(memory_backend="postgres").with_runtime_overrides(loaded)
    assert resolved.memory_backend == "mem0"
    assert resolved.memory_llm_mode == "inherit"
    assert resolved.llm_model == "openai/gpt-6-luna"
    assert resolved.default_search_limit == 5
    assert resolved.similarity_threshold == 0.3

    # Reranker key in memory section MUST be rejected
    cfg_file.write_text(json.dumps({"memory": {"rerank": True}}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid memory settings"):
        load_runtime_config(cfg_file)

    # user_id override in metadata_filter MUST be rejected
    cfg_file.write_text(json.dumps({"memory": {"metadata_filter": {"user_id": "other"}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid memory metadata_filter"):
        load_runtime_config(cfg_file)


def test_mem0_config_disables_telemetry_and_has_no_reranker() -> None:
    cfg = build_mem0_config(_base_settings())
    assert os.environ.get("MEM0_TELEMETRY") == "False"
    assert "reranker" not in cfg
    assert cfg["vector_store"]["provider"] == "pgvector"
    assert cfg["vector_store"]["config"]["collection_name"] == "mem0_memories"
    assert cfg["vector_store"]["config"]["embedding_model_dims"] == 768
    assert cfg["embedder"]["provider"] == "ollama"
    assert cfg["llm"]["provider"] == "openai"


def test_factory_switches_between_postgres_and_mem0() -> None:
    rt_pg = create_memory_runtime(_base_settings(memory_backend="postgres"))
    assert rt_pg.backend == "postgres"
    assert isinstance(rt_pg.service, PostgresMemoryService)

    rt_mem0 = create_memory_runtime(_base_settings(memory_backend="mem0"), mem0_client=_FakeAsyncMemory())
    assert rt_mem0.backend == "mem0"
    assert isinstance(rt_mem0.service, Mem0MemoryService)


def test_mem0_service_crud_isolation_expiry_and_no_rerank() -> None:
    async def _run() -> None:
        fake_mem0 = _FakeAsyncMemory()
        repo = _FakeRepository()
        llm = _FakeLLM()
        svc = Mem0MemoryService(
            settings=_base_settings(metadata_filter={"user_id": "evil-override", "memory_type": "preference"}),
            db=_FakeDB(),  # type: ignore[arg-type]
            repository=repo,  # type: ignore[arg-type]
            extraction_service=MemoryExtractionService(extractor=llm),  # type: ignore[arg-type]
            consolidator=llm,  # type: ignore[arg-type]
            mem0_client=fake_mem0,
        )

        # Direct add uses infer=False
        rec_a = await svc.add_memory(
            MemoryCreate(user_id="user-a", content="緑茶が好き", memory_type="preference", importance=0.8, confidence=0.9)
        )
        assert fake_mem0.add_calls[-1]["infer"] is False

        # Expired memory for user-a
        await svc.add_memory(
            MemoryCreate(
                user_id="user-a",
                content="古い期限切れメモ",
                memory_type="fact",
                expires_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
        )
        # Another user's memory
        rec_b = await svc.add_memory(MemoryCreate(user_id="user-b", content="緑茶が好き", memory_type="preference"))

        # Strict user isolation on get / update / delete
        assert await svc.get_memory("user-a", rec_b.id) is None
        assert await svc.update_memory("user-a", rec_b.id, MemoryUpdate(content="改ざん")) is None
        assert await svc.delete_memory("user-a", rec_b.id) is False

        # Search enforces user_id, rerank=False, and excludes expired
        results = await svc.search_memory("user-a", "緑茶が好き", limit=5, min_similarity=0.3)
        assert len(results) == 1
        assert results[0].memory_id == rec_a.id
        assert fake_mem0.search_calls[-1]["rerank"] is False
        assert fake_mem0.search_calls[-1]["filters"]["user_id"] == "user-a"

        # List excludes expired
        listed = await svc.list_memories("user-a")
        assert [m.id for m in listed] == [rec_a.id]

        # Update increments version
        updated = await svc.update_memory("user-a", rec_a.id, MemoryUpdate(content="温かい緑茶が好き"))
        assert updated is not None
        assert updated.version == 2
        assert updated.content == "温かい緑茶が好き"

        # Delete removes memory
        assert await svc.delete_memory("user-a", rec_a.id) is True
        assert await svc.get_memory("user-a", rec_a.id) is None

    asyncio.run(_run())


def test_mem0_process_conversation_policies() -> None:
    async def _run() -> None:
        fake_mem0 = _FakeAsyncMemory()
        repo = _FakeRepository()
        extracted = [
            ExtractedMemory(content="低重要度メモ", memory_type="fact", importance=0.2, confidence=0.9),
            ExtractedMemory(content="毎朝6時に散歩する", memory_type="habit", importance=0.9, confidence=0.95),
            ExtractedMemory(content="許可外タイプ", memory_type="event", importance=0.9, confidence=0.95),
        ]
        llm = _FakeLLM(extracted=extracted)
        settings = _base_settings(
            min_importance=0.5,
            min_confidence=0.8,
            allowed_memory_types=("habit", "preference"),
            user_messages_only=True,
        )
        svc = Mem0MemoryService(
            settings=settings,
            db=_FakeDB(),  # type: ignore[arg-type]
            repository=repo,  # type: ignore[arg-type]
            extraction_service=MemoryExtractionService(extractor=llm),  # type: ignore[arg-type]
            consolidator=llm,  # type: ignore[arg-type]
            mem0_client=fake_mem0,
        )
        msgs = [
            ConversationMessage(user_id="u1", session_id="s1", role="user", content="毎朝6時に散歩しています"),
            ConversationMessage(user_id="u1", session_id="s1", role="assistant", content="健康的な習慣ですね"),
        ]
        res = await svc.process_conversation("u1", "s1", msgs)
        assert res.saved_messages == 2
        assert res.extracted_count == 1  # Only "habit" with importance>=0.5 passed filter
        assert len(res.added_ids) == 1
        assert all(m.role == "user" for m in llm.extract_inputs[0])

        # Duplicate suppression on second run -> NOOP
        res2 = await svc.process_conversation("u1", "s1", msgs)
        assert res2.noop_count == 1
        assert len(res2.added_ids) == 0

    asyncio.run(_run())
