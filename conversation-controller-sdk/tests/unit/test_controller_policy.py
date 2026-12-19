"""Unit tests for RuleBasedController (Passthrough/Shadow/Active) and ActionArbiter."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from conversation_controller import (
    Action,
    ActionArbiter,
    ActionPriority,
    ActionType,
    AgentState,
    ControllerConfig,
    DecisionContext,
    FeatureMode,
    RuleBasedController,
    UserState,
)


def _ctx(**overrides) -> DecisionContext:
    base = dict(
        session_id="sess-1",
        turn_id="turn-1",
        generation_id=1,
        owner_epoch=1,
        expected_epoch=1,
        expected_generation_id=1,
        config_version="v3",
        user_state=UserState.SPEAKING,
        agent_state=AgentState.IDLE,
        user_speech_ms=2500,
        silence_ms=0,
        since_last_backchannel_ms=5000,
        turn_backchannel_count=0,
        safety_halted=False,
    )
    base.update(overrides)
    return DecisionContext(**base)


def test_controller_modes_passthrough_shadow_active():
    # Passthrough -> no candidate emitted
    c_pass = RuleBasedController(
        ControllerConfig(features={"backchannel": FeatureMode.PASSTHROUGH})
    )
    r_pass = c_pass.decide(_ctx())
    assert r_pass.candidate is None
    assert r_pass.should_execute is False

    # Shadow -> candidate emitted for telemetry, but should_execute=False
    c_shadow = RuleBasedController(
        ControllerConfig(features={"backchannel": FeatureMode.SHADOW})
    )
    r_shadow = c_shadow.decide(_ctx())
    assert r_shadow.candidate is not None
    assert r_shadow.candidate.action_type == ActionType.BACKCHANNEL
    assert r_shadow.should_execute is False

    # Active -> candidate emitted with should_execute=True
    c_active = RuleBasedController(
        ControllerConfig(features={"backchannel": FeatureMode.ACTIVE})
    )
    r_active = c_active.decide(_ctx())
    assert r_active.candidate is not None
    assert r_active.should_execute is True

    # Safety halt overrides everything with STOP
    r_halt = c_shadow.decide(_ctx(safety_halted=True))
    assert r_halt.candidate is not None
    assert r_halt.candidate.action_type == ActionType.STOP
    assert r_halt.should_execute is True


def test_action_arbiter_priority_freshness_and_fencing():
    now = datetime.now(timezone.utc)
    arbiter = ActionArbiter()

    stale_epoch_stop = Action(
        action_type=ActionType.STOP,
        source_policy="guard",
        priority=ActionPriority.SAFETY_STOP,
        session_id="sess-1",
        generation_id=2,
        owner_epoch=1,  # stale epoch
        reason_code="old",
        config_version="v3",
    )
    expired_reply = Action(
        action_type=ActionType.REQUEST_REPLY,
        source_policy="dialog",
        priority=ActionPriority.NORMAL_REPLY,
        session_id="sess-1",
        generation_id=2,
        owner_epoch=2,
        valid_until=now - timedelta(seconds=1),
        reason_code="expired",
        config_version="v3",
    )
    valid_backchannel = Action(
        action_type=ActionType.BACKCHANNEL,
        source_policy="bc",
        priority=ActionPriority.BACKCHANNEL,
        session_id="sess-1",
        generation_id=2,
        owner_epoch=2,
        valid_until=now + timedelta(seconds=5),
        reason_code="bc",
        config_version="v3",
    )
    valid_prompt = Action(
        action_type=ActionType.PROMPT,
        source_policy="silence",
        priority=ActionPriority.SILENCE_PROMPT,
        session_id="sess-1",
        generation_id=2,
        owner_epoch=2,
        reason_code="silence",
        config_version="v3",
    )

    chosen = arbiter.arbitrate(
        [stale_epoch_stop, expired_reply, valid_prompt, valid_backchannel],
        expected_epoch=2,
        expected_generation_id=2,
        now=now,
    )
    assert chosen is not None
    assert chosen.action_type == ActionType.BACKCHANNEL

    # When safety_halted=True, non-STOP actions are dropped
    assert (
        arbiter.arbitrate(
            [valid_backchannel, valid_prompt],
            expected_epoch=2,
            expected_generation_id=2,
            safety_halted=True,
            now=now,
        )
        is None
    )
