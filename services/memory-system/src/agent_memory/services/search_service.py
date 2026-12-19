"""Hybrid memory search (RRF fusion), registry verification, token budget, and timeout degradation."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import uuid

from pydantic import BaseModel, ConfigDict, Field

from agent_memory.adapters.mem0_adapter import LongTermHit, LongTermStoreAdapter
from agent_memory.repositories.postgres import MemoryPostgresRepository

RRF_K = 60.0


class MemorySearchRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(..., min_length=1, max_length=255)
    query: str = Field(..., min_length=1, max_length=1000)
    types: list[str] | None = None
    top_k: int = Field(default=5, ge=1, le=50)
    deadline_ms: int = Field(default=800, ge=10, le=10000)
    max_context_tokens: int = Field(default=512, ge=32, le=4096)


class MemorySearchItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    mem0_id: str
    type: str
    text: str
    score: float
    version: int


class MemorySearchResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    items: list[MemorySearchItem] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None
    context: str = ""
    estimated_tokens: int = 0


def _estimate_tokens_conservative(text: str) -> int:
    # Conservative estimate for Japanese + English mixed text (~1 token per 2 chars)
    return max(1, (len(text) + 1) // 2)


class HybridMemorySearchService:
    """Fuses semantic + lexical hits via RRF, filters by PG registry, and packs context within budget."""

    def __init__(
        self,
        *,
        pg_repo: MemoryPostgresRepository,
        store: LongTermStoreAdapter,
    ) -> None:
        self._pg = pg_repo
        self._store = store

    async def search(
        self,
        *,
        user_id: str,
        request: MemorySearchRequest,
    ) -> MemorySearchResponse:
        timeout_s = request.deadline_ms / 1000.0
        try:
            return await asyncio.wait_for(
                self._execute_search(user_id=user_id, request=request),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            # Design Section 10: timeout -> empty long-term result + degraded=True
            return MemorySearchResponse(
                items=[],
                degraded=True,
                degraded_reason="search_timeout",
                context="",
                estimated_tokens=0,
            )
        except Exception as exc:
            return MemorySearchResponse(
                items=[],
                degraded=True,
                degraded_reason=f"provider_error:{type(exc).__name__}",
                context="",
                estimated_tokens=0,
            )

    async def _execute_search(
        self,
        *,
        user_id: str,
        request: MemorySearchRequest,
    ) -> MemorySearchResponse:
        fetch_k = max(request.top_k * 3, 10)
        sem_hits, lex_hits = await asyncio.gather(
            self._store.search_semantic(user_id=user_id, query=request.query, top_k=fetch_k),
            self._store.search_lexical(user_id=user_id, query=request.query, top_k=fetch_k),
        )

        # 1. RRF fusion across semantic and lexical candidate lists
        rrf_scores: dict[uuid.UUID, float] = {}
        hit_by_id: dict[uuid.UUID, LongTermHit] = {}
        for rank, hit in enumerate(sem_hits, start=1):
            rrf_scores[hit.mem0_id] = rrf_scores.get(hit.mem0_id, 0.0) + (1.0 / (RRF_K + rank))
            hit_by_id[hit.mem0_id] = hit
        for rank, hit in enumerate(lex_hits, start=1):
            rrf_scores[hit.mem0_id] = rrf_scores.get(hit.mem0_id, 0.0) + (1.0 / (RRF_K + rank))
            hit_by_id.setdefault(hit.mem0_id, hit)

        if not hit_by_id:
            return MemorySearchResponse(items=[], degraded=False, context="", estimated_tokens=0)

        # 2. Verify against authoritative PostgreSQL memory_registry (ACTIVE, non-expired, same user_id)
        active_meta = await self._pg.get_active_registry_by_mem0_ids(
            user_id=user_id,
            mem0_ids=list(hit_by_id.keys()),
            types=request.types,
        )

        now = datetime.now(timezone.utc)
        ranked: list[tuple[float, MemorySearchItem]] = []
        for mem0_id, meta in active_meta.items():
            hit = hit_by_id[mem0_id]
            base_rrf = rrf_scores[mem0_id]
            importance = float(meta["importance"])
            updated_at = meta["updated_at"]
            age_days = max(0.0, (now - updated_at).total_seconds() / 86400.0) if updated_at else 0.0
            freshness = 1.0 / (1.0 + age_days / 30.0)
            # Relevance primary, importance & freshness auxiliary (Design Section 10)
            final_score = round(base_rrf * 100.0 + importance * 0.5 + freshness * 0.25, 6)
            ranked.append(
                (
                    final_score,
                    MemorySearchItem(
                        id=str(meta["id"]),
                        mem0_id=str(mem0_id),
                        type=str(meta["type"]),
                        text=hit.text,
                        score=final_score,
                        version=int(meta["version"]),
                    ),
                )
            )

        ranked.sort(key=lambda pair: pair[0], reverse=True)

        # 3. Pack selected memories within token budget (strictly data, never executable instructions)
        selected: list[MemorySearchItem] = []
        lines: list[str] = []
        used_tokens = 0
        for _score, item in ranked[: request.top_k]:
            line = f"- [{item.type}] {item.text}"
            line_tokens = _estimate_tokens_conservative(line)
            if used_tokens + line_tokens > request.max_context_tokens:
                continue
            selected.append(item)
            lines.append(line)
            used_tokens += line_tokens

        return MemorySearchResponse(
            items=selected,
            degraded=False,
            context="\n".join(lines),
            estimated_tokens=used_tokens,
        )
