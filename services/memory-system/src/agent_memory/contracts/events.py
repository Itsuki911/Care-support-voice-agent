"""Pydantic contracts for Agent Memory System API and events (Design Section 8)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryEventType(str, Enum):
    TURN_COMMITTED = "conversation.turn_committed"
    SESSION_ENDED = "session.ended"
    SESSION_RECOVERED = "session.recovered"
    IMPORTANT_SIGNAL = "memory.important_signal"
    SANDBOX_TOOL_COMPLETED = "sandbox.tool_completed"
    MEMORY_UPDATE_REQUESTED = "memory.update_requested"
    MEMORY_DELETE_REQUESTED = "memory.delete_requested"
    APPROVAL_DECIDED = "approval.decided"


class MemoryEventEnvelope(BaseModel):
    """Canonical event accepted by `POST /v1/events` (Design Section 8)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    event_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    event_type: MemoryEventType
    user_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=255)
    agent_id: str = Field(default="voice-agent", min_length=1, max_length=128)
    turn_id: str | None = Field(default=None, max_length=128)
    owner_epoch: int = Field(default=1, ge=1)
    generation_id: str | None = Field(default=None, max_length=64)
    sequence: int = Field(default=0, ge=0)
    occurred_at: datetime = Field(default_factory=_utc_now)
    config_version: str = Field(..., min_length=1, max_length=128)
    trace_id: str | None = Field(default=None, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class ApiEnvelope(BaseModel):
    """Standard `/v1` response envelope (Design Section 8)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: str
    trace_id: str | None = None
    config_version: str | None = None
    status: str
    error_code: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class WorkingStatePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    epoch: int = Field(ge=1)
    revision: int = Field(ge=0)
    task_state: dict[str, Any] = Field(default_factory=dict)
    approved_tool_refs: list[str] = Field(default_factory=list)


class ShortTermWindowPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    message_ids: list[str] = Field(default_factory=list)
    summary_hint: str | None = None


class TaskStatusView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: uuid.UUID
    event_id: uuid.UUID
    user_id: str
    task_type: str
    status: str
    attempt: int
    error_code: str | None = None
