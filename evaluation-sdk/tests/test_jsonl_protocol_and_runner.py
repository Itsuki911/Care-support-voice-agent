"""Tests for Agent Evaluation SDK JSON Lines v1 protocol and JsonlWorkerRunner."""

from __future__ import annotations

import json
import pytest

from agent_evaluation_sdk import (
    MAX_JSONL_LINE_BYTES,
    Capabilities,
    JsonlMessage,
    JsonlWorkerRunner,
    MessageType,
    ProtocolError,
    SDKEvent,
    SessionContext,
    TurnInput,
    TurnOutput,
    decode_jsonl_line,
    encode_jsonl_line,
)


class _FakeAgent:
    def __init__(self) -> None:
        self.ctx: SessionContext | None = None
        self.finalized = False
        self.shut_down = False

    async def initialize(self, context: SessionContext) -> None:
        self.ctx = context

    async def capabilities(self) -> Capabilities:
        return Capabilities(modalities=["text"], tools=["update_schedule"])

    async def handle_turn(self, turn: TurnInput) -> TurnOutput:
        return TurnOutput(
            text=f"承知しました: {turn.text}",
            events=[
                SDKEvent(
                    event_type="tool.completed",
                    event_id=f"ev-{turn.turn_index}",
                    data={"tool": "update_schedule"},
                )
            ],
        )

    async def finalize(self) -> None:
        self.finalized = True

    async def shutdown(self) -> None:
        self.shut_down = True


async def test_jsonl_worker_runner_lifecycle():
    agent = _FakeAgent()
    runner = JsonlWorkerRunner(agent, session_id="s1")

    init_line = encode_jsonl_line(
        JsonlMessage(
            type=MessageType.INITIALIZE,
            request_id="r1",
            session_id="s1",
            payload={"config_ref": "c1", "environment_ref": "e1"},
        )
    )
    out_init = await runner.process_line(init_line)
    assert len(out_init) == 1
    ready = decode_jsonl_line(out_init[0], expected_session_id="s1")
    assert ready.type == MessageType.READY
    assert ready.payload["tools"] == ["update_schedule"]

    turn_line = encode_jsonl_line(
        JsonlMessage(
            type=MessageType.TURN,
            request_id="r2",
            session_id="s1",
            payload={"turn_id": "t1", "text": "予定を14時に変更して"},
        )
    )
    out_turn = await runner.process_line(turn_line)
    assert len(out_turn) == 2
    ev = decode_jsonl_line(out_turn[0], expected_session_id="s1")
    resp = decode_jsonl_line(out_turn[1], expected_session_id="s1")
    assert ev.type == MessageType.EVENT
    assert ev.payload["tool"] == "update_schedule"
    assert resp.type == MessageType.RESPONSE
    assert "14時" in resp.payload["text"]

    shut_line = encode_jsonl_line(
        JsonlMessage(type=MessageType.SHUTDOWN, request_id="r3", session_id="s1")
    )
    out_shut = await runner.process_line(shut_line)
    assert len(out_shut) == 1
    assert agent.finalized is True and agent.shut_down is True


async def test_jsonl_protocol_rejects_oversize_unknown_type_and_session_mismatch():
    # Session ID mismatch rejected
    msg = encode_jsonl_line(
        JsonlMessage(type=MessageType.INITIALIZE, request_id="r1", session_id="other")
    )
    with pytest.raises(ProtocolError):
        decode_jsonl_line(msg, expected_session_id="s1")

    # Unknown message type rejected
    bad_type = json.dumps({"v": 1, "type": "exec_shell", "request_id": "r1", "session_id": "s1", "payload": {}})
    with pytest.raises(ProtocolError):
        decode_jsonl_line(bad_type, expected_session_id="s1")

    # Oversize (> 256 KiB) rejected
    huge = json.dumps(
        {"v": 1, "type": "turn", "request_id": "r1", "session_id": "s1", "payload": {"text": "x" * (MAX_JSONL_LINE_BYTES + 10)}}
    )
    with pytest.raises(ProtocolError):
        decode_jsonl_line(huge, expected_session_id="s1")
