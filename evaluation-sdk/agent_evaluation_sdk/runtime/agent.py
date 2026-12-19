"""EvaluationAgent protocol and JSON Lines v1 worker runner (Design Section 9)."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from agent_evaluation_sdk.protocol.jsonl import (
    JsonlMessage,
    MessageType,
    ProtocolError,
    decode_jsonl_line,
    encode_jsonl_line,
)


class Capabilities(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    modalities: list[str] = Field(default_factory=lambda: ["text"])
    tools: list[str] = Field(default_factory=list)


class SessionContext(BaseModel):
    """Non-secret session context passed to EvaluationAgent.initialize()."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    session_id: str
    agent_version: str
    config_ref: str
    environment_ref: str
    clock_iso: str | None = None
    allowed_tools: list[str] = Field(default_factory=list)
    trace_id: str | None = None


class TurnInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    turn_id: str
    turn_index: int = Field(ge=0)
    text: str
    audio_ref: str | None = None


class SDKEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_type: str
    event_id: str
    data: dict[str, Any] = Field(default_factory=dict)


class TurnOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    audio_ref: str | None = None
    status: str = "ok"
    events: list[SDKEvent] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


class EvaluationAgent(Protocol):
    async def initialize(self, context: SessionContext) -> None:
        ...

    async def capabilities(self) -> Capabilities:
        ...

    async def handle_turn(self, turn: TurnInput) -> TurnOutput:
        ...

    async def finalize(self) -> None:
        ...

    async def shutdown(self) -> None:
        ...


class JsonlWorkerRunner:
    """Processes JSON Lines v1 commands against an EvaluationAgent instance."""

    def __init__(self, agent: EvaluationAgent, *, session_id: str) -> None:
        self._agent = agent
        self._session_id = session_id
        self._initialized = False
        self._turn_index = 0

    async def process_line(self, raw_line: str) -> list[str]:
        """Handle a single inbound JSONL line and return outbound JSONL lines."""
        msg = decode_jsonl_line(raw_line, expected_session_id=self._session_id)

        if msg.type == MessageType.INITIALIZE:
            ctx = SessionContext(
                run_id=str(msg.payload.get("run_id") or "run-local"),
                session_id=msg.session_id,
                agent_version=str(msg.payload.get("agent_version") or "v1"),
                config_ref=str(msg.payload.get("config_ref") or "default"),
                environment_ref=str(msg.payload.get("environment_ref") or "sandbox"),
                clock_iso=msg.payload.get("clock_iso"),
                allowed_tools=list(msg.payload.get("allowed_tools") or []),
                trace_id=msg.payload.get("trace_id"),
            )
            await self._agent.initialize(ctx)
            caps = await self._agent.capabilities()
            self._initialized = True
            ready = JsonlMessage(
                type=MessageType.READY,
                request_id=msg.request_id,
                session_id=msg.session_id,
                payload={"capabilities": caps.modalities, "tools": caps.tools},
            )
            return [encode_jsonl_line(ready)]

        if msg.type == MessageType.TURN:
            if not self._initialized:
                raise ProtocolError("Received 'turn' before 'initialize'")
            turn_in = TurnInput(
                turn_id=str(msg.payload.get("turn_id") or f"t{self._turn_index}"),
                turn_index=self._turn_index,
                text=str(msg.payload.get("text") or ""),
                audio_ref=msg.payload.get("audio_ref"),
            )
            self._turn_index += 1
            out = await self._agent.handle_turn(turn_in)
            lines: list[str] = []
            for ev in out.events:
                lines.append(
                    encode_jsonl_line(
                        JsonlMessage(
                            type=MessageType.EVENT,
                            request_id=msg.request_id,
                            session_id=msg.session_id,
                            payload={
                                "event_type": ev.event_type,
                                "event_id": ev.event_id,
                                **ev.data,
                            },
                        )
                    )
                )
            lines.append(
                encode_jsonl_line(
                    JsonlMessage(
                        type=MessageType.RESPONSE,
                        request_id=msg.request_id,
                        session_id=msg.session_id,
                        payload={
                            "text": out.text,
                            "audio_ref": out.audio_ref,
                            "status": out.status,
                            "metrics": out.metrics,
                        },
                    )
                )
            )
            return lines

        if msg.type == MessageType.SHUTDOWN:
            if self._initialized:
                await self._agent.finalize()
            await self._agent.shutdown()
            ack = JsonlMessage(
                type=MessageType.EVENT,
                request_id=msg.request_id,
                session_id=msg.session_id,
                payload={"event_type": "session.finalized"},
            )
            return [encode_jsonl_line(ack)]

        raise ProtocolError(f"Unsupported inbound message type: {msg.type.value!r}")
