"""Cross-system shared contracts established in Phase 0.

Provides immutable correlation IDs, non-colliding Redis key namespaces for
Conversation Controller SDK (`ccsdk:v1:`) and Agent Memory System (`am:v1:`),
and strict identifier validation for Sandbox Test DB session schemas/roles.
"""

from __future__ import annotations

import re
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONTROLLER_REDIS_NAMESPACE: Final[str] = "ccsdk:v1"
MEMORY_REDIS_NAMESPACE: Final[str] = "am:v1"

_SAFE_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
_SESSION_TOKEN_RE = re.compile(r"^[a-z0-9][a-z0-9_]{2,31}$")


def _validate_segment(value: str, field_name: str) -> str:
    if not _SAFE_SEGMENT_RE.fullmatch(value):
        raise ValueError(
            f"{field_name} must match {_SAFE_SEGMENT_RE.pattern!r}, got {value!r}"
        )
    return value


class CorrelationContext(BaseModel):
    """Canonical correlation metadata shared across Controller, Memory, and Sandbox."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(..., min_length=1, max_length=128)
    owner_epoch: int = Field(default=1, ge=1)
    generation_id: int = Field(default=0, ge=0)
    config_version: str = Field(..., min_length=1, max_length=128)
    turn_id: str | None = Field(default=None, max_length=128)
    request_id: str | None = Field(default=None, max_length=128)
    run_id: str | None = Field(default=None, max_length=128)
    trace_id: str | None = Field(default=None, max_length=64)
    span_id: str | None = Field(default=None, max_length=32)

    @field_validator("session_id", "config_version")
    @classmethod
    def _check_required_segments(cls, v: str, info) -> str:
        return _validate_segment(v, info.field_name)

    @field_validator("turn_id", "request_id", "run_id", "trace_id", "span_id")
    @classmethod
    def _check_optional_segments(cls, v: str | None, info) -> str | None:
        if v is None:
            return None
        return _validate_segment(v, info.field_name)


def controller_redis_key(session_id: str, suffix: str) -> str:
    """Build a Conversation Controller SDK Redis key under `ccsdk:v1:`."""
    sid = _validate_segment(session_id, "session_id")
    sfx = _validate_segment(suffix, "suffix")
    return f"{CONTROLLER_REDIS_NAMESPACE}:{sid}:{sfx}"


def memory_redis_key(session_id: str, suffix: str) -> str:
    """Build an Agent Memory System Redis key under `am:v1:`."""
    sid = _validate_segment(session_id, "session_id")
    sfx = _validate_segment(suffix, "suffix")
    return f"{MEMORY_REDIS_NAMESPACE}:{sid}:{sfx}"


def memory_stream_key(stream_name: str = "update") -> str:
    """Build an Agent Memory System Redis Streams key under `am:v1:streams:`."""
    name = _validate_segment(stream_name, "stream_name")
    return f"{MEMORY_REDIS_NAMESPACE}:streams:{name}"


def build_sandbox_db_identifiers(session_token: str) -> tuple[str, str]:
    """Return validated `(schema_name, role_name)` pair (`s_<token>`, `r_<token>`)."""
    if not _SESSION_TOKEN_RE.fullmatch(session_token):
        raise ValueError(
            f"session_token must match {_SESSION_TOKEN_RE.pattern!r}, got {session_token!r}"
        )
    return f"s_{session_token}", f"r_{session_token}"
