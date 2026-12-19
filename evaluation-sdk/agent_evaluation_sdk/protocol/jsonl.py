"""JSON Lines v1 protocol contract between Go Sandbox Engine and Worker SDK (Design Section 4.3)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROTOCOL_VERSION: Final[int] = 1
MAX_JSONL_LINE_BYTES: Final[int] = 256 * 1024  # 256 KiB (Design Section 4.3)


class ProtocolError(Exception):
    """Raised when a JSONL message violates schema, size, or session boundaries."""


class MessageType(str, Enum):
    INITIALIZE = "initialize"
    READY = "ready"
    TURN = "turn"
    EVENT = "event"
    RESPONSE = "response"
    SHUTDOWN = "shutdown"
    ERROR = "error"


class JsonlMessage(BaseModel):
    """Strict JSON Lines v1 envelope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    v: int = Field(default=PROTOCOL_VERSION, ge=1, le=1)
    type: MessageType
    request_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)


def encode_jsonl_line(msg: JsonlMessage) -> str:
    raw = msg.model_dump_json()
    if len(raw.encode("utf-8")) > MAX_JSONL_LINE_BYTES:
        raise ProtocolError(
            f"Encoded JSONL line exceeds {MAX_JSONL_LINE_BYTES} bytes limit"
        )
    return raw


def decode_jsonl_line(line: str, *, expected_session_id: str | None = None) -> JsonlMessage:
    encoded = line.encode("utf-8")
    if len(encoded) > MAX_JSONL_LINE_BYTES:
        raise ProtocolError(
            f"JSONL line exceeds {MAX_JSONL_LINE_BYTES} bytes limit ({len(encoded)} bytes)"
        )
    try:
        msg = JsonlMessage.model_validate_json(line)
    except ValidationError as exc:
        raise ProtocolError(f"Invalid JSONL v1 message: {exc}") from exc

    if expected_session_id is not None and msg.session_id != expected_session_id:
        raise ProtocolError(
            f"Session ID mismatch: expected {expected_session_id!r}, got {msg.session_id!r}"
        )
    return msg
