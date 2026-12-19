"""Immutable event contract for Conversation Controller SDK."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class EventType(str, Enum):
    # Session
    SESSION_STARTED = "SESSION_STARTED"
    SESSION_RECOVERED = "SESSION_RECOVERED"
    SESSION_CLOSING = "SESSION_CLOSING"
    SESSION_CLOSED = "SESSION_CLOSED"
    # Voice
    USER_SPEECH_STARTED = "USER_SPEECH_STARTED"
    USER_SPEECH_ENDED = "USER_SPEECH_ENDED"
    AGENT_SPEECH_STARTED = "AGENT_SPEECH_STARTED"
    AGENT_SPEECH_ENDED = "AGENT_SPEECH_ENDED"
    OVERLAP_DETECTED = "OVERLAP_DETECTED"
    # Transcript
    TRANSCRIPT_PARTIAL = "TRANSCRIPT_PARTIAL"
    TRANSCRIPT_FINAL = "TRANSCRIPT_FINAL"
    # Model
    INFERENCE_STARTED = "INFERENCE_STARTED"
    INFERENCE_COMPLETED = "INFERENCE_COMPLETED"
    INFERENCE_FAILED = "INFERENCE_FAILED"
    USAGE_REPORTED = "USAGE_REPORTED"
    # Tool
    TOOL_REQUESTED = "TOOL_REQUESTED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    TOOL_COMPLETED = "TOOL_COMPLETED"
    TOOL_FAILED = "TOOL_FAILED"
    # Safety / System
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    LOOP_DETECTED = "LOOP_DETECTED"
    TIMEOUT = "TIMEOUT"
    LEASE_LOST = "LEASE_LOST"
    QUEUE_OVERLOAD = "QUEUE_OVERLOAD"


class EventPriority(str, Enum):
    CRITICAL = "critical"
    REALTIME = "realtime"
    BACKGROUND = "background"


CRITICAL_EVENT_TYPES: frozenset[EventType] = frozenset(
    {
        EventType.LIMIT_EXCEEDED,
        EventType.LOOP_DETECTED,
        EventType.TIMEOUT,
        EventType.LEASE_LOST,
        EventType.QUEUE_OVERLOAD,
        EventType.APPROVAL_REQUIRED,
        EventType.SESSION_CLOSING,
    }
)

BACKGROUND_EVENT_TYPES: frozenset[EventType] = frozenset(
    {
        EventType.USAGE_REPORTED,
    }
)


def default_priority_for(event_type: EventType) -> EventPriority:
    if event_type in CRITICAL_EVENT_TYPES:
        return EventPriority.CRITICAL
    if event_type in BACKGROUND_EVENT_TYPES:
        return EventPriority.BACKGROUND
    return EventPriority.REALTIME


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Event(BaseModel):
    """Canonical immutable event envelope (Design Section 4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1, max_length=128)
    event_type: EventType
    session_id: str = Field(..., min_length=1, max_length=128)
    turn_id: str | None = Field(default=None, max_length=128)
    generation_id: int | None = Field(default=None, ge=0)
    owner_epoch: int = Field(..., ge=1)
    sequence: int = Field(..., ge=0)
    occurred_at: datetime = Field(default_factory=_utc_now)
    received_at: datetime = Field(default_factory=_utc_now)
    source: str = Field(..., min_length=1, max_length=128)
    trace_id: str | None = Field(default=None, max_length=64)
    span_id: str | None = Field(default=None, max_length=32)
    payload: dict[str, Any] = Field(default_factory=dict)

    @property
    def priority(self) -> EventPriority:
        return default_priority_for(self.event_type)


class PublishStatus(str, Enum):
    ACCEPTED = "accepted"
    DUPLICATE_IGNORED = "duplicate_ignored"
    STALE_EPOCH_REJECTED = "stale_epoch_rejected"
    STALE_GENERATION_REJECTED = "stale_generation_rejected"
    DROPPED_OVERLOAD = "dropped_overload"
    SAFETY_HALTED = "safety_halted"


class PublishResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str
    status: PublishStatus
    out_of_order: bool = False
    reason: str | None = None
