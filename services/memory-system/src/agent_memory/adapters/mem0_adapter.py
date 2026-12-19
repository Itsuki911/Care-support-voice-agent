"""Long-term memory store adapter contract (Mem0 `infer=False` + `operation_id` metadata)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Protocol
import uuid


@dataclass(frozen=True)
class LongTermHit:
    mem0_id: uuid.UUID
    user_id: str
    text: str
    score: float
    metadata: dict[str, Any]


class LongTermStoreAdapter(Protocol):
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
        """Persist memory directly (`infer=False` contract) and return provider `mem0_id`."""
        ...

    async def search_semantic(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 10,
    ) -> list[LongTermHit]:
        ...

    async def search_lexical(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 10,
    ) -> list[LongTermHit]:
        ...


def _tokenize(text: str) -> set[str]:
    # Support both ASCII words and Japanese character bigrams for deterministic local scoring
    cleaned = text.strip().lower()
    words = set(re.findall(r"[a-z0-9_]+", cleaned))
    non_space = re.sub(r"\s+", "", cleaned)
    bigrams = {non_space[i : i + 2] for i in range(max(0, len(non_space) - 1))}
    return words | bigrams


class InMemoryLongTermStore:
    """Deterministic local adapter matching Mem0 OSS `infer=False` + user-scoped search."""

    def __init__(self) -> None:
        self._records: dict[uuid.UUID, dict[str, Any]] = {}
        self.artificial_delay_seconds: float = 0.0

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
        # Idempotent by operation_id (prevents duplicate ADD on replay)
        for existing_id, rec in self._records.items():
            if rec["metadata"].get("operation_id") == str(operation_id):
                return existing_id

        mem0_id = uuid.uuid4()
        meta = dict(metadata or {})
        meta.update(
            {
                "user_id": user_id,
                "app_memory_id": str(app_memory_id),
                "operation_id": str(operation_id),
                "memory_type": memory_type,
            }
        )
        self._records[mem0_id] = {
            "id": mem0_id,
            "user_id": user_id,
            "text": text,
            "metadata": meta,
            "tokens": _tokenize(text),
        }
        return mem0_id

    async def search_semantic(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 10,
    ) -> list[LongTermHit]:
        import asyncio

        if self.artificial_delay_seconds > 0:
            await asyncio.sleep(self.artificial_delay_seconds)
        q_tokens = _tokenize(query)
        hits: list[LongTermHit] = []
        for rec in self._records.values():
            if rec["user_id"] != user_id:
                continue
            overlap = len(q_tokens & rec["tokens"])
            union = len(q_tokens | rec["tokens"]) or 1
            score = overlap / union
            if score > 0:
                hits.append(
                    LongTermHit(
                        mem0_id=rec["id"],
                        user_id=user_id,
                        text=rec["text"],
                        score=score,
                        metadata=dict(rec["metadata"]),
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
        import asyncio

        if self.artificial_delay_seconds > 0:
            await asyncio.sleep(self.artificial_delay_seconds)
        q_lower = query.strip().lower()
        hits: list[LongTermHit] = []
        for rec in self._records.values():
            if rec["user_id"] != user_id:
                continue
            text_lower = rec["text"].lower()
            score = 1.0 if q_lower and q_lower in text_lower else 0.0
            if score == 0.0:
                q_terms = [t for t in re.split(r"\s+", q_lower) if t]
                if q_terms:
                    matched = sum(1 for t in q_terms if t in text_lower)
                    score = matched / len(q_terms)
            if score > 0:
                hits.append(
                    LongTermHit(
                        mem0_id=rec["id"],
                        user_id=user_id,
                        text=rec["text"],
                        score=score,
                        metadata=dict(rec["metadata"]),
                    )
                )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
