"""Session lifecycle, state, ownership lease, and checkpoint models (Design Section 5)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SessionStatus(str, Enum):
    CREATED = "CREATED"
    INITIALIZING = "INITIALIZING"
    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"
    RECOVERING = "RECOVERING"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    FAILED = "FAILED"


class UserState(str, Enum):
    IDLE = "IDLE"
    SPEAKING = "SPEAKING"
    PAUSED = "PAUSED"
    AWAY = "AWAY"


class AgentState(str, Enum):
    IDLE = "IDLE"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    INTERRUPTED = "INTERRUPTED"


class SessionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(..., min_length=1, max_length=128)
    agent_id: str = Field(..., min_length=1, max_length=128)
    user_id: str = Field(..., min_length=1, max_length=128)
    room_id: str | None = Field(default=None, max_length=128)
    config_version: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(..., min_length=1, max_length=128)
    room_id: str | None = Field(default=None, max_length=128)
    reason: str = Field(default="worker_failover", min_length=1, max_length=128)


class OwnerLease(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    worker_id: str
    lease_token: str
    owner_epoch: int = Field(..., ge=1)
    ttl_seconds: int = Field(..., ge=1)
    acquired_at: datetime = Field(default_factory=_utc_now)


class SessionSnapshot(BaseModel):
    """Canonical session state persisted in Redis `ccsdk:v1:{session_id}:state`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    agent_id: str
    user_id: str
    room_id: str | None = None
    status: SessionStatus = SessionStatus.CREATED
    worker_id: str
    owner_epoch: int = Field(default=1, ge=1)
    generation_id: int = Field(default=0, ge=0)
    revision: int = Field(default=0, ge=0)
    turn_id: str | None = None
    user_state: UserState = UserState.IDLE
    agent_state: AgentState = AgentState.IDLE
    config_version: str
    config_hash: str
    recovery_count: int = Field(default=0, ge=0)
    safety_halted: bool = False
    last_sequence: int = Field(default=-1, ge=-1)
    updated_at: datetime = Field(default_factory=_utc_now)


class SessionCheckpoint(BaseModel):
    """Recovery checkpoint persisted in Redis `ccsdk:v1:{session_id}:checkpoint`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    owner_epoch: int = Field(..., ge=1)
    generation_id: int = Field(..., ge=0)
    revision: int = Field(..., ge=0)
    config_version: str
    confirmed_turns: list[dict[str, Any]] = Field(default_factory=list)
    adaptation_profile: dict[str, Any] = Field(default_factory=dict)
    pending_tool_ids: list[str] = Field(default_factory=list)
    saved_at: datetime = Field(default_factory=_utc_now)
