"""Rule-based Conversation Controller, personal adaptation bounds, and Action Arbiter (Design Section 7)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from conversation_controller.models.actions import Action, ActionPriority, ActionType
from conversation_controller.models.config import ControllerConfig, FeatureMode
from conversation_controller.models.session import AgentState, UserState


class AdaptationProfile(BaseModel):
    """Transparent per-user timing profile clamped within safe operating bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backchannel_min_speech_ms: int = Field(default=1800, ge=800, le=10000)
    backchannel_cooldown_ms: int = Field(default=4000, ge=1500, le=30000)
    max_backchannels_per_turn: int = Field(default=3, ge=1, le=6)
    silence_prompt_ms: int = Field(default=6000, ge=3000, le=30000)


class DecisionContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    turn_id: str | None = None
    generation_id: int = Field(ge=0)
    owner_epoch: int = Field(ge=1)
    expected_epoch: int = Field(ge=1)
    expected_generation_id: int = Field(ge=0)
    config_version: str
    user_state: UserState
    agent_state: AgentState
    user_speech_ms: int = Field(default=0, ge=0)
    silence_ms: int = Field(default=0, ge=0)
    since_last_backchannel_ms: int = Field(default=10_000, ge=0)
    turn_backchannel_count: int = Field(default=0, ge=0)
    safety_halted: bool = False
    adaptation: AdaptationProfile = Field(default_factory=AdaptationProfile)


class DecisionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate: Action | None = None
    should_execute: bool = False
    feature_mode: FeatureMode = FeatureMode.PASSTHROUGH
    suppressed_reason: str | None = None


class ControllerBackend(Protocol):
    def decide(self, context: DecisionContext) -> DecisionResult:
        ...


class RuleBasedController:
    """Deterministic Python baseline controller supporting Passthrough / Shadow / Active modes."""

    def __init__(self, config: ControllerConfig) -> None:
        self._config = config

    def _feature_mode(self, name: str) -> FeatureMode:
        return self._config.features.get(name, FeatureMode.PASSTHROUGH)

    def decide(self, context: DecisionContext) -> DecisionResult:
        # 1. Stale epoch / stale generation never emit custom actions
        if context.owner_epoch != context.expected_epoch:
            return DecisionResult(suppressed_reason="stale_epoch")
        if context.generation_id != context.expected_generation_id:
            return DecisionResult(suppressed_reason="stale_generation")

        # 2. Priority 1: Safety halt always overrides everything
        if context.safety_halted:
            stop_action = Action(
                action_type=ActionType.STOP,
                source_policy="safety_halt",
                priority=ActionPriority.SAFETY_STOP,
                session_id=context.session_id,
                turn_id=context.turn_id,
                generation_id=context.generation_id,
                owner_epoch=context.owner_epoch,
                reason_code="safety_halted",
                config_version=context.config_version,
            )
            return DecisionResult(
                candidate=stop_action,
                should_execute=True,
                feature_mode=FeatureMode.ACTIVE,
            )

        # 3. Never emit custom backchannel/prompt while agent is speaking or thinking
        if context.agent_state in (AgentState.SPEAKING, AgentState.THINKING):
            return DecisionResult(suppressed_reason="agent_busy")

        # 4. Priority 4: AI Backchannel during sustained user speech
        if context.user_state == UserState.SPEAKING:
            mode = self._feature_mode("backchannel")
            if mode == FeatureMode.PASSTHROUGH:
                return DecisionResult(feature_mode=mode, suppressed_reason="passthrough")
            prof = context.adaptation
            if (
                context.user_speech_ms >= prof.backchannel_min_speech_ms
                and context.since_last_backchannel_ms >= prof.backchannel_cooldown_ms
                and context.turn_backchannel_count < prof.max_backchannels_per_turn
            ):
                action = Action(
                    action_type=ActionType.BACKCHANNEL,
                    source_policy="rule_backchannel_v1",
                    priority=ActionPriority.BACKCHANNEL,
                    session_id=context.session_id,
                    turn_id=context.turn_id,
                    generation_id=context.generation_id,
                    owner_epoch=context.owner_epoch,
                    reason_code="sustained_user_speech",
                    parameters={"utterance": "はい"},
                    config_version=context.config_version,
                )
                return DecisionResult(
                    candidate=action,
                    should_execute=(mode == FeatureMode.ACTIVE),
                    feature_mode=mode,
                )
            return DecisionResult(feature_mode=mode, suppressed_reason="backchannel_cooldown_or_cap")

        # 5. Priority 5: Proactive prompt on extended silence (user IDLE/PAUSED, not AWAY)
        if context.user_state in (UserState.IDLE, UserState.PAUSED):
            mode = self._feature_mode("silence_prompt")
            if mode == FeatureMode.PASSTHROUGH:
                return DecisionResult(feature_mode=mode, suppressed_reason="passthrough")
            if context.silence_ms >= context.adaptation.silence_prompt_ms:
                action = Action(
                    action_type=ActionType.PROMPT,
                    source_policy="rule_silence_prompt_v1",
                    priority=ActionPriority.SILENCE_PROMPT,
                    session_id=context.session_id,
                    turn_id=context.turn_id,
                    generation_id=context.generation_id,
                    owner_epoch=context.owner_epoch,
                    reason_code="extended_silence",
                    parameters={"prompt_kind": "gentle_checkin"},
                    config_version=context.config_version,
                )
                return DecisionResult(
                    candidate=action,
                    should_execute=(mode == FeatureMode.ACTIVE),
                    feature_mode=mode,
                )

        return DecisionResult(suppressed_reason="no_action_needed")


class ActionArbiter:
    """Selects a single valid highest-priority Action after verifying freshness and fencing."""

    def arbitrate(
        self,
        candidates: list[Action],
        *,
        expected_epoch: int,
        expected_generation_id: int,
        safety_halted: bool = False,
        now: datetime | None = None,
    ) -> Action | None:
        current_time = now or datetime.now(timezone.utc)
        valid: list[Action] = []
        for action in candidates:
            if action.owner_epoch != expected_epoch:
                continue
            if action.generation_id != expected_generation_id:
                continue
            if action.valid_until is not None and action.valid_until <= current_time:
                continue
            if safety_halted and action.priority != ActionPriority.SAFETY_STOP:
                continue
            valid.append(action)

        if not valid:
            return None
        # Lowest ActionPriority enum value wins (1=SAFETY_STOP ... 5=SILENCE_PROMPT)
        valid.sort(key=lambda a: int(a.priority))
        return valid[0]
