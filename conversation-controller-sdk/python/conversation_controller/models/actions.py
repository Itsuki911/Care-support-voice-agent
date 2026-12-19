"""Immutable Action contract and priority order (Design Section 4 & 7.1)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum, IntEnum
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class ActionType(str, Enum):
    WAIT = "WAIT"
    BACKCHANNEL = "BACKCHANNEL"
    PROMPT = "PROMPT"
    REQUEST_REPLY = "REQUEST_REPLY"
    INTERRUPT_REQUEST = "INTERRUPT_REQUEST"
    STOP = "STOP"
    REQUEST_APPROVAL = "REQUEST_APPROVAL"
    NO_OP = "NO_OP"


class ActionPriority(IntEnum):
    """Lower numeric value = higher priority (Design D13)."""

    SAFETY_STOP = 1
    USER_SPEECH_INTERRUPTION = 2
    NORMAL_REPLY = 3
    BACKCHANNEL = 4
    SILENCE_PROMPT = 5


class Action(BaseModel):
    """Canonical immutable Action emitted by Controller / Guard."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1, max_length=128)
    action_type: ActionType
    source_policy: str = Field(..., min_length=1, max_length=128)
    priority: ActionPriority
    session_id: str = Field(..., min_length=1, max_length=128)
    turn_id: str | None = Field(default=None, max_length=128)
    generation_id: int = Field(..., ge=0)
    owner_epoch: int = Field(..., ge=1)
    valid_until: datetime | None = None
    reason_code: str = Field(..., min_length=1, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    config_version: str = Field(..., min_length=1, max_length=128)


class ActionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: str
    executed: bool
    reason: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
