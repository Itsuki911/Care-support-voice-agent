"""FastAPI Memory Gateway with service auth, user-scope enforcement, and Outbox ingress."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hmac
import os
import sys
from typing import Any
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from agent_memory.adapters.mem0_adapter import InMemoryLongTermStore, LongTermStoreAdapter
from agent_memory.adapters.redis_store import RedisMemoryStore
from agent_memory.contracts.events import (
    ApiEnvelope,
    MemoryEventEnvelope,
    WorkingStatePayload,
)
from agent_memory.graphs.write_graph import SENSITIVE_KEYWORDS
from agent_memory.repositories.postgres import MemoryPostgresRepository
from agent_memory.services.search_service import (
    HybridMemorySearchService,
    MemorySearchRequest,
)


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: str = Field(..., pattern="^(APPROVED|REJECTED)$")
    approver_id: str = Field(..., min_length=1, max_length=128)
    request_hash: str = Field(..., min_length=1, max_length=128)


class DirectMemoryCreateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    content: str = Field(..., min_length=1, max_length=4000)
    memory_type: str = Field(default="semantic", min_length=1, max_length=32)
    source_session_id: str | None = Field(default=None, max_length=255)
    importance: float = Field(default=0.7, ge=0.0, le=1.0)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DirectMemoryUpdateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    content: str | None = Field(default=None, min_length=1, max_length=4000)
    memory_type: str | None = Field(default=None, min_length=1, max_length=32)
    importance: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


def _to_canonical_memory_type(raw: str) -> str:
    lowered = (raw or "semantic").strip().lower()
    if lowered in ("episodic", "semantic", "procedural"):
        return lowered
    if lowered == "event":
        return "episodic"
    return "semantic"


def _serialize_stored_memory(rec: Any) -> dict[str, Any]:
    if isinstance(rec, dict):
        meta = dict(rec.get("metadata") or {})
        now_iso = datetime.now(timezone.utc).isoformat()
        return {
            "id": str(meta.get("app_memory_id") or rec["id"]),
            "mem0_id": str(rec["id"]),
            "user_id": str(rec["user_id"]),
            "content": str(rec["text"]),
            "memory_type": str(meta.get("legacy_memory_type") or meta.get("memory_type") or "semantic"),
            "canonical_type": str(meta.get("memory_type") or "semantic"),
            "source_session_id": meta.get("source_session_id"),
            "metadata": meta,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
    meta = dict(rec.metadata or {})
    return {
        "id": str(rec.app_memory_id),
        "mem0_id": str(rec.mem0_id),
        "user_id": str(rec.user_id),
        "content": str(rec.text),
        "memory_type": str(meta.get("legacy_memory_type") or rec.memory_type or "semantic"),
        "canonical_type": str(rec.memory_type or "semantic"),
        "source_session_id": meta.get("source_session_id"),
        "metadata": meta,
        "created_at": rec.created_at.isoformat(),
        "updated_at": rec.updated_at.isoformat(),
    }

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def create_app(
    *,
    pg_repo: MemoryPostgresRepository,
    redis_store: RedisMemoryStore,
    long_term_store: LongTermStoreAdapter | None = None,
    service_token: str | None = None,
    lifespan: Any | None = None,
) -> FastAPI:
    app = FastAPI(title="Agent Memory System Gateway", version="0.1.0", lifespan=lifespan)
    expected_token = service_token or os.getenv("MEMORY_SERVICE_TOKEN", "")
    active_store: Any = long_term_store or InMemoryLongTermStore()
    search_service = HybridMemorySearchService(
        pg_repo=pg_repo,
        store=active_store,
    )

    def require_service_auth(
        authorization: str | None = Header(default=None),
    ) -> str:
        if not expected_token:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="MEMORY_SERVICE_TOKEN is not configured",
            )
        if not authorization or not hmac.compare_digest(
            authorization.encode("utf-8"),
            f"Bearer {expected_token}".encode("utf-8"),
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid service credentials",
            )
        return "service-principal"

    def require_user_scope(
        _principal: str = Depends(require_service_auth),
        x_authenticated_user_id: str | None = Header(default=None),
    ) -> str:
        if not x_authenticated_user_id or not x_authenticated_user_id.strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Authenticated user scope header is required",
            )
        return x_authenticated_user_id.strip()

    @app.get("/v1/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/v1/health/ready")
    async def health_ready(response: Response) -> dict[str, object]:
        pg_ok = await pg_repo.health_check()
        redis_ok = await redis_store.health_check()
        ready = pg_ok and redis_ok
        if not ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "ready" if ready else "degraded",
            "postgres": pg_ok,
            "redis": redis_ok,
        }

    @app.post(
        "/v1/events",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=ApiEnvelope,
    )
    async def ingest_event(
        event: MemoryEventEnvelope,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        # Strict user-scope check (Design Section 8 & 13): body user_id MUST match credential scope
        if event.user_id != auth_user_id:
            await pg_repo.record_security_event(
                user_id=auth_user_id,
                principal_id="service-principal",
                event_type="user_scope_mismatch",
                target_ref=f"event:{event.event_id}",
                outcome="DENIED",
                trace_id=event.trace_id,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Event user_id does not match authenticated user scope",
            )

        try:
            task_id, task_status, deduplicated = await pg_repo.ingest_event_transactional(event)
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Failed to persist memory event durably",
            ) from exc

        return ApiEnvelope(
            request_id=req_id,
            trace_id=event.trace_id,
            config_version=event.config_version,
            status="accepted",
            data={
                "task_id": str(task_id),
                "task_status": task_status,
                "deduplicated": deduplicated,
            },
        )

    @app.get("/v1/tasks/{task_id}", response_model=ApiEnvelope)
    async def get_task(
        task_id: uuid.UUID,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        task = await pg_repo.get_task(task_id=task_id, user_id=auth_user_id)
        if task is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Task not found in user scope",
            )
        return ApiEnvelope(
            request_id=req_id,
            status="ok",
            data=task.model_dump(mode="json"),
        )

    @app.put("/v1/sessions/{session_id}/working", response_model=ApiEnvelope)
    async def put_working_state(
        session_id: str,
        payload: WorkingStatePayload,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        try:
            await redis_store.set_working_state(
                user_id=auth_user_id,
                session_id=session_id,
                payload=payload,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Redis working memory store unavailable",
            ) from exc
        return ApiEnvelope(request_id=req_id, status="ok", data={"session_id": session_id})

    @app.get("/v1/sessions/{session_id}/working", response_model=ApiEnvelope)
    async def get_working_state(
        session_id: str,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        state = await redis_store.get_working_state(
            user_id=auth_user_id,
            session_id=session_id,
        )
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Working state not found in user scope",
            )
        return ApiEnvelope(
            request_id=req_id,
            status="ok",
            data=state.model_dump(mode="json"),
        )

    @app.post("/v1/memories/search", response_model=ApiEnvelope)
    async def search_memories(
        body: MemorySearchRequest,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        result = await search_service.search(user_id=auth_user_id, request=body)
        return ApiEnvelope(
            request_id=req_id,
            status="degraded" if result.degraded else "ok",
            error_code=result.degraded_reason,
            data=result.model_dump(mode="json"),
        )

    @app.post("/v1/approvals/{approval_id}/decisions", response_model=ApiEnvelope)
    async def decide_approval(
        approval_id: uuid.UUID,
        body: ApprovalDecisionRequest,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        try:
            decided = await pg_repo.decide_approval(
                approval_id=approval_id,
                user_id=auth_user_id,
                decision=body.decision,
                approver_id=body.approver_id,
                request_hash=body.request_hash,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return ApiEnvelope(request_id=req_id, status="ok", data=decided)

    @app.get("/v1/memories", response_model=ApiEnvelope)
    async def list_memories(
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        rows = await active_store.list_memories(user_id=auth_user_id, limit=limit)
        items = [_serialize_stored_memory(r) for r in rows]
        return ApiEnvelope(request_id=req_id, status="ok", data={"items": items, "count": len(items)})

    @app.post("/v1/memories", status_code=status.HTTP_201_CREATED, response_model=ApiEnvelope)
    async def create_memory_direct(
        body: DirectMemoryCreateRequest,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        content = body.content.strip()
        if any(kw in content.lower() for kw in SENSITIVE_KEYWORDS):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Sensitive credential/secret content cannot be stored in long-term memory",
            )

        canonical_type = _to_canonical_memory_type(body.memory_type)
        app_memory_id = uuid.uuid4()
        op_id = uuid.uuid4()
        meta = dict(body.metadata)
        meta["legacy_memory_type"] = body.memory_type
        if body.source_session_id:
            meta["source_session_id"] = body.source_session_id

        mem0_id = await active_store.add_memory(
            user_id=auth_user_id,
            text=content,
            memory_type=canonical_type,
            operation_id=op_id,
            app_memory_id=app_memory_id,
            metadata=meta,
        )
        profile_id = await pg_repo.ensure_embedding_profile(
            provider="local",
            model="hybrid_lexical_semantic",
            dimension=768,
            collection="mem0_long_term_v1",
        )
        await pg_repo.register_memory_record(
            memory_id=app_memory_id,
            user_id=auth_user_id,
            mem0_id=mem0_id,
            collection="mem0_long_term_v1",
            memory_type=canonical_type,
            embedding_profile_id=profile_id,
            importance=body.importance,
            confidence=body.confidence,
            state="ACTIVE",
            source_kind="explicit_save",
            generation_method="direct_api",
        )
        stored = await active_store.get_by_app_memory_id(
            user_id=auth_user_id, app_memory_id=app_memory_id
        )
        data = _serialize_stored_memory(stored) if stored is not None else {
            "id": str(app_memory_id),
            "mem0_id": str(mem0_id),
            "user_id": auth_user_id,
            "content": content,
            "memory_type": body.memory_type,
            "canonical_type": canonical_type,
            "source_session_id": body.source_session_id,
            "metadata": meta,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        return ApiEnvelope(request_id=req_id, status="ok", data=data)

    @app.get("/v1/memories/{memory_id}", response_model=ApiEnvelope)
    async def get_memory_direct(
        memory_id: uuid.UUID,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        stored = await active_store.get_by_app_memory_id(
            user_id=auth_user_id, app_memory_id=memory_id
        )
        if stored is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
        return ApiEnvelope(request_id=req_id, status="ok", data=_serialize_stored_memory(stored))

    @app.patch("/v1/memories/{memory_id}", response_model=ApiEnvelope)
    async def update_memory_direct(
        memory_id: uuid.UUID,
        body: DirectMemoryUpdateRequest,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        if body.content and any(kw in body.content.lower() for kw in SENSITIVE_KEYWORDS):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Sensitive credential/secret content cannot be stored in long-term memory",
            )
        canonical_type = _to_canonical_memory_type(body.memory_type) if body.memory_type else None
        updated = await active_store.update_by_app_memory_id(
            user_id=auth_user_id,
            app_memory_id=memory_id,
            content=body.content.strip() if body.content else None,
            memory_type=canonical_type,
        )
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
        await pg_repo.update_registry_record(
            user_id=auth_user_id,
            memory_id=memory_id,
            memory_type=canonical_type,
            importance=body.importance,
            confidence=body.confidence,
        )
        return ApiEnvelope(request_id=req_id, status="ok", data=_serialize_stored_memory(updated))

    @app.delete("/v1/memories/{memory_id}", response_model=ApiEnvelope)
    async def delete_memory_direct(
        memory_id: uuid.UUID,
        request: Request,
        auth_user_id: str = Depends(require_user_scope),
    ) -> ApiEnvelope:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        deleted = await active_store.soft_delete_by_app_memory_id(
            user_id=auth_user_id, app_memory_id=memory_id
        )
        await pg_repo.soft_delete_registry_record(user_id=auth_user_id, memory_id=memory_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
        return ApiEnvelope(request_id=req_id, status="ok", data={"deleted": True, "id": str(memory_id)})

    return app
