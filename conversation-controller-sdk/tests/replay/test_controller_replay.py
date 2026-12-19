"""Deterministic replay test for RuleBasedController (Design Section 14)."""

from __future__ import annotations

from conversation_controller import (
    AgentState,
    ControllerConfig,
    DecisionContext,
    FeatureMode,
    RuleBasedController,
    UserState,
)


def _replay_trace(controller: RuleBasedController) -> list[tuple[str | None, bool, str | None]]:
    timeline = [
        DecisionContext(
            session_id="replay-1",
            turn_id="t1",
            generation_id=1,
            owner_epoch=1,
            expected_epoch=1,
            expected_generation_id=1,
            config_version="v3",
            user_state=UserState.SPEAKING,
            agent_state=AgentState.IDLE,
            user_speech_ms=1000,
            silence_ms=0,
        ),
        DecisionContext(
            session_id="replay-1",
            turn_id="t1",
            generation_id=1,
            owner_epoch=1,
            expected_epoch=1,
            expected_generation_id=1,
            config_version="v3",
            user_state=UserState.SPEAKING,
            agent_state=AgentState.IDLE,
            user_speech_ms=2200,
            silence_ms=0,
        ),
        DecisionContext(
            session_id="replay-1",
            turn_id="t1",
            generation_id=1,
            owner_epoch=1,
            expected_epoch=1,
            expected_generation_id=1,
            config_version="v3",
            user_state=UserState.IDLE,
            agent_state=AgentState.IDLE,
            user_speech_ms=0,
            silence_ms=7000,
        ),
        DecisionContext(
            session_id="replay-1",
            turn_id="t1",
            generation_id=1,
            owner_epoch=1,
            expected_epoch=1,
            expected_generation_id=1,
            config_version="v3",
            user_state=UserState.AWAY,
            agent_state=AgentState.IDLE,
            user_speech_ms=0,
            silence_ms=15000,
        ),
    ]
    outputs = []
    for ctx in timeline:
        res = controller.decide(ctx)
        outputs.append(
            (
                res.candidate.action_type.value if res.candidate else None,
                res.should_execute,
                res.suppressed_reason,
            )
        )
    return outputs


def test_controller_replay_is_100_percent_deterministic():
    cfg = ControllerConfig(
        features={
            "backchannel": FeatureMode.SHADOW,
            "silence_prompt": FeatureMode.ACTIVE,
        }
    )
    run1 = _replay_trace(RuleBasedController(cfg))
    run2 = _replay_trace(RuleBasedController(cfg))
    assert run1 == run2
    assert run1 == [
        (None, False, "backchannel_cooldown_or_cap"),
        ("BACKCHANNEL", False, None),
        ("PROMPT", True, None),
        (None, False, "no_action_needed"),
    ]
