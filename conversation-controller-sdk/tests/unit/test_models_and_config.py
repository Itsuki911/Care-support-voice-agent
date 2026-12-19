"""Unit tests for Event, Action, SDKConfig, and ConfigManager."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from conversation_controller import (
    Action,
    ActionPriority,
    ActionType,
    ConfigManager,
    ConfigValidationError,
    Event,
    EventPriority,
    EventType,
    FeatureMode,
    SDKConfig,
    StaticConfigProvider,
)


def test_event_and_action_immutability_and_priorities():
    ev_crit = Event(
        event_type=EventType.LOOP_DETECTED,
        session_id="sess-1",
        owner_epoch=1,
        sequence=1,
        source="guard",
    )
    ev_rt = Event(
        event_type=EventType.USER_SPEECH_STARTED,
        session_id="sess-1",
        owner_epoch=1,
        sequence=2,
        source="livekit",
    )
    ev_bg = Event(
        event_type=EventType.USAGE_REPORTED,
        session_id="sess-1",
        owner_epoch=1,
        sequence=3,
        source="usage",
    )
    assert ev_crit.priority == EventPriority.CRITICAL
    assert ev_rt.priority == EventPriority.REALTIME
    assert ev_bg.priority == EventPriority.BACKGROUND

    with pytest.raises(ValidationError):
        ev_rt.sequence = 99  # type: ignore[misc]

    action = Action(
        action_type=ActionType.BACKCHANNEL,
        source_policy="backchannel-v1",
        priority=ActionPriority.BACKCHANNEL,
        session_id="sess-1",
        generation_id=1,
        owner_epoch=1,
        reason_code="user_pause",
        config_version="v3",
    )
    assert ActionPriority.SAFETY_STOP < ActionPriority.USER_SPEECH_INTERRUPTION < action.priority


def test_sdk_config_validation_and_deterministic_hash():
    cfg1 = SDKConfig(config_version="v3", agent_id="care-voice-agent")
    cfg2 = SDKConfig(config_version="v3", agent_id="care-voice-agent")
    assert cfg1.config_hash() == cfg2.config_hash()
    assert cfg1.controller.features["backchannel"] == FeatureMode.SHADOW

    # Disabling mandatory safety limits is forbidden (Design Section 6)
    with pytest.raises(ValidationError):
        SDKConfig(
            config_version="v3",
            agent_id="care-voice-agent",
            guard={"enforce_safety_limits": False},  # type: ignore[arg-type]
        )

    # Invalid executor bounds rejected
    with pytest.raises(ValidationError):
        SDKConfig(
            config_version="v3",
            agent_id="care-voice-agent",
            executor={"min_workers": 8, "max_workers": 2},  # type: ignore[arg-type]
        )


async def test_config_manager_validates_agent_and_version():
    provider = StaticConfigProvider(
        {
            "care-voice-agent": {
                "schema_version": 1,
                "config_version": "v3",
                "agent_id": "care-voice-agent",
            },
            "bad-agent": {
                "schema_version": 1,
                "config_version": "v1",
                "agent_id": "other-agent",
            },
        }
    )
    mgr = ConfigManager(provider)
    cfg = await mgr.load_and_validate("care-voice-agent")
    assert cfg.config_version == "v3"

    with pytest.raises(ConfigValidationError):
        await mgr.load_and_validate("bad-agent")

    with pytest.raises(ConfigValidationError):
        await mgr.load_and_validate("care-voice-agent", version="v999")
