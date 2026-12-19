"""Non-destructive Passthrough / Shadow / Active bridge between LiveKit Agent and Conversation Controller SDK."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, Awaitable, Callable

from conversation_controller import (
    Action,
    ActionArbiter,
    ActionType,
    AdaptationProfile,
    AgentState,
    ConversationControllerSDK,
    DecisionContext,
    DecisionResult,
    Event,
    EventType,
    ExecutionGuard,
    FeatureMode,
    GuardLimits,
    GuardVerdict,
    InMemorySessionRepository,
    RedisSessionRepository,
    RuleBasedController,
    SessionHandle,
    SessionRequest,
    StaticConfigProvider,
    UserState,
)
from controller_config_service import DEFAULT_AGENT_ID, build_sdk_config

logger = logging.getLogger("care-support-voice-agent.controller_bridge")


class ControllerSessionBridge:
    """Bridges LiveKit AgentSession callbacks to ConversationControllerSDK in Passthrough/Shadow mode.

    Guarantees:
    - Never blocks or breaks standard LiveKit voice/text conversations.
    - Shadow decisions are recorded for observability only (`should_execute=False`).
    - All Redis/SDK errors degrade safely without raising into the live session.
    """

    def __init__(
        self,
        *,
        sdk: ConversationControllerSDK,
        handle: SessionHandle,
        controller: RuleBasedController,
        guard: ExecutionGuard,
        adaptation: AdaptationProfile | None = None,
        silence_prompt_cooldown_ms: int = 30_000,
    ) -> None:
        self._sdk = sdk
        self._handle = handle
        self._controller = controller
        self._guard = guard
        self._arbiter = ActionArbiter()
        self._adaptation = adaptation or AdaptationProfile()
        self._silence_prompt_cooldown_ms = max(5_000, int(silence_prompt_cooldown_ms))
        self._sequence: int = 0
        self.shadow_decisions: list[DecisionResult] = []
        self.executed_actions: list[Action] = []
        self.guard_verdicts: list[GuardVerdict] = []

        now = time.monotonic()
        self._user_state: UserState = UserState.IDLE
        self._agent_state: AgentState = AgentState.IDLE
        self._user_speech_started_at: float | None = None
        self._last_activity_at: float = now
        self._last_backchannel_at: float = now - 60.0
        self._last_silence_prompt_at: float = now - 60.0
        self._turn_backchannel_count: int = 0
        self._closing_requested: bool = False
        self._active_loop_task: asyncio.Task[Any] | None = None
        self._stop_event = asyncio.Event()

    @classmethod
    async def create(
        cls,
        *,
        session_id: str,
        user_id: str,
        room_id: str | None = None,
        agent_id: str = DEFAULT_AGENT_ID,
        redis_url: str | None = None,
        runtime_config: dict[str, Any] | None = None,
    ) -> "ControllerSessionBridge":
        cfg = build_sdk_config(agent_id=agent_id, runtime_config=runtime_config)
        cfg_payload = cfg.model_dump(mode="json")
        provider = StaticConfigProvider(
            {
                agent_id: cfg_payload,
                f"{agent_id}:{cfg.config_version}": cfg_payload,
            }
        )

        repo = (
            RedisSessionRepository(redis_url)
            if redis_url
            else InMemorySessionRepository()
        )
        sdk = ConversationControllerSDK(
            repository=repo,
            config_provider=provider,
            heartbeat_interval_seconds=5.0 if redis_url else 0,
        )
        await sdk.initialize()
        handle = await sdk.create_session(
            SessionRequest(
                session_id=session_id,
                agent_id=agent_id,
                user_id=user_id,
                room_id=room_id,
                config_version=cfg.config_version,
            )
        )
        controller = RuleBasedController(handle.config.controller)
        guard = ExecutionGuard(
            GuardLimits(
                max_session_seconds=float(handle.config.guard.max_session_seconds),
                max_turn_steps=handle.config.guard.max_turn_steps,
                max_repeat_same_call=handle.config.guard.max_repeat_tool_calls,
            )
        )
        silence_ms_env = os.getenv("CONTROLLER_SILENCE_PROMPT_MS", "").strip()
        silence_prompt_ms = 12_000
        if silence_ms_env.isdigit():
            silence_prompt_ms = max(3_000, min(30_000, int(silence_ms_env)))
        adaptation = AdaptationProfile(silence_prompt_ms=silence_prompt_ms)
        return cls(
            sdk=sdk,
            handle=handle,
            controller=controller,
            guard=guard,
            adaptation=adaptation,
        )

    @classmethod
    async def from_env_if_enabled(
        cls,
        *,
        session_id: str,
        user_id: str,
        room_id: str | None = None,
        runtime_config: dict[str, Any] | None = None,
    ) -> "ControllerSessionBridge | None":
        enabled = os.getenv("CONTROLLER_SDK_ENABLED", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        if not enabled:
            return None
        redis_url = os.getenv("CONTROLLER_REDIS_URL") or os.getenv("PHASE0_REDIS_URL") or None
        try:
            return await cls.create(
                session_id=session_id,
                user_id=user_id,
                room_id=room_id,
                redis_url=redis_url,
                runtime_config=runtime_config,
            )
        except Exception:
            logger.warning(
                "ConversationControllerSDK bridge initialization failed; continuing with standard LiveKit control",
                exc_info=True,
            )
            return None

    @property
    def handle(self) -> SessionHandle:
        return self._handle

    @property
    def has_active_features(self) -> bool:
        return any(
            mode == FeatureMode.ACTIVE
            for mode in self._handle.config.controller.features.values()
        )

    def _next_seq(self) -> int:
        self._sequence += 1
        return self._sequence

    def _emit_nowait(
        self,
        event_type: EventType,
        *,
        turn_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        try:
            ev = Event(
                event_type=event_type,
                session_id=self._handle.session_id,
                turn_id=turn_id,
                generation_id=self._handle._snapshot.generation_id,
                owner_epoch=self._handle.lease.owner_epoch,
                sequence=self._next_seq(),
                source="livekit_agent",
                payload=payload or {},
            )
            self._handle.dispatcher.publish(ev)
        except Exception:
            logger.debug("Controller bridge event publish skipped", exc_info=True)

    def on_agent_state_changed(self, *, old_state: str, new_state: str, turn_id: str | None = None) -> None:
        now = time.monotonic()
        self._last_activity_at = now
        if new_state == "thinking":
            self._agent_state = AgentState.THINKING
            self._emit_nowait(EventType.INFERENCE_STARTED, turn_id=turn_id)
        elif new_state == "speaking":
            self._agent_state = AgentState.SPEAKING
            self._emit_nowait(EventType.AGENT_SPEECH_STARTED, turn_id=turn_id)
        else:
            self._agent_state = AgentState.IDLE
            if old_state == "speaking" and new_state != "speaking":
                self._emit_nowait(EventType.AGENT_SPEECH_ENDED, turn_id=turn_id)

    def on_user_state_changed(self, *, old_state: str, new_state: str, turn_id: str | None = None) -> None:
        now = time.monotonic()
        self._last_activity_at = now
        normalized = (new_state or "").strip().lower()
        if normalized == "speaking":
            if self._user_state != UserState.SPEAKING:
                self._user_speech_started_at = now
                self._turn_backchannel_count = 0
            self._user_state = UserState.SPEAKING
            self._emit_nowait(EventType.USER_SPEECH_STARTED, turn_id=turn_id)
        elif normalized == "away":
            self._user_state = UserState.AWAY
            self._user_speech_started_at = None
        else:
            was_speaking = self._user_state == UserState.SPEAKING
            self._user_state = UserState.IDLE
            self._user_speech_started_at = None
            if was_speaking or (old_state or "").strip().lower() == "speaking":
                self._emit_nowait(EventType.USER_SPEECH_ENDED, turn_id=turn_id)

    def on_user_transcribed(self, *, is_final: bool, turn_id: str | None = None) -> None:
        self._last_activity_at = time.monotonic()
        if is_final:
            self._user_state = UserState.IDLE
            self._user_speech_started_at = None
            self._turn_backchannel_count = 0
        ev_type = EventType.TRANSCRIPT_FINAL if is_final else EventType.TRANSCRIPT_PARTIAL
        self._emit_nowait(ev_type, turn_id=turn_id)

    def on_tool_executed(
        self,
        *,
        tool_name: str,
        raw_arguments: Any,
        is_error: bool,
        turn_id: str | None = None,
    ) -> GuardVerdict:
        parsed_args: dict[str, Any] = {}
        if isinstance(raw_arguments, dict):
            parsed_args = raw_arguments
        elif isinstance(raw_arguments, str) and raw_arguments.strip():
            try:
                loaded = json.loads(raw_arguments)
                if isinstance(loaded, dict):
                    parsed_args = loaded
            except ValueError:
                parsed_args = {"raw": raw_arguments[:200]}

        verdict = self._guard.check_tool_call(
            tool_name=tool_name,
            arguments=parsed_args,
            turn_id=turn_id or "default",
            is_retry_after_transient_error=is_error,
        )
        self.guard_verdicts.append(verdict)
        ev_type = EventType.TOOL_FAILED if is_error else EventType.TOOL_COMPLETED
        self._emit_nowait(
            ev_type,
            turn_id=turn_id,
            payload={
                "tool": tool_name,
                "guard_decision": verdict.decision.value,
                "reason_code": verdict.reason_code,
            },
        )
        return verdict

    def evaluate_shadow_decision(
        self,
        *,
        user_state: UserState,
        agent_state: AgentState,
        user_speech_ms: int = 0,
        silence_ms: int = 0,
        since_last_backchannel_ms: int = 10_000,
        turn_backchannel_count: int = 0,
        turn_id: str | None = None,
    ) -> DecisionResult:
        snap = self._handle._snapshot
        ctx = DecisionContext(
            session_id=snap.session_id,
            turn_id=turn_id or snap.turn_id,
            generation_id=snap.generation_id,
            owner_epoch=snap.owner_epoch,
            expected_epoch=snap.owner_epoch,
            expected_generation_id=snap.generation_id,
            config_version=snap.config_version,
            user_state=user_state,
            agent_state=agent_state,
            user_speech_ms=user_speech_ms,
            silence_ms=silence_ms,
            since_last_backchannel_ms=since_last_backchannel_ms,
            turn_backchannel_count=turn_backchannel_count,
            safety_halted=snap.safety_halted,
        )
        result = self._controller.decide(ctx)
        self.shadow_decisions.append(result)
        return result

    def mark_closing(self) -> None:
        """Suppress proactive silence prompts once the user initiates a closing greeting."""
        self._closing_requested = True

    def evaluate_active_tick(
        self,
        *,
        now_mono: float | None = None,
        turn_id: str | None = None,
    ) -> DecisionResult:
        """Evaluate live state through RuleBasedController + ActionArbiter for Active execution."""
        if self._closing_requested:
            return DecisionResult(suppressed_reason="session_closing")
        now = time.monotonic() if now_mono is None else now_mono
        user_speech_ms = (
            int(max(0.0, (now - self._user_speech_started_at) * 1000.0))
            if self._user_state == UserState.SPEAKING and self._user_speech_started_at is not None
            else 0
        )
        silence_ms = (
            int(max(0.0, (now - self._last_activity_at) * 1000.0))
            if self._user_state in (UserState.IDLE, UserState.PAUSED)
            and self._agent_state == AgentState.IDLE
            else 0
        )
        since_last_bc_ms = int(max(0.0, (now - self._last_backchannel_at) * 1000.0))
        since_last_prompt_ms = int(max(0.0, (now - self._last_silence_prompt_at) * 1000.0))

        snap = self._handle._snapshot
        ctx = DecisionContext(
            session_id=snap.session_id,
            turn_id=turn_id or snap.turn_id,
            generation_id=snap.generation_id,
            owner_epoch=snap.owner_epoch,
            expected_epoch=snap.owner_epoch,
            expected_generation_id=snap.generation_id,
            config_version=snap.config_version,
            user_state=self._user_state,
            agent_state=self._agent_state,
            user_speech_ms=user_speech_ms,
            silence_ms=silence_ms,
            since_last_backchannel_ms=since_last_bc_ms,
            turn_backchannel_count=self._turn_backchannel_count,
            safety_halted=snap.safety_halted,
            adaptation=self._adaptation,
        )
        decision = self._controller.decide(ctx)
        if decision.candidate is None:
            return decision

        if not decision.should_execute:
            self.shadow_decisions.append(decision)
            return decision

        # Enforce silence prompt cooldown so we never spam prompts
        if (
            decision.candidate.action_type == ActionType.PROMPT
            and since_last_prompt_ms < self._silence_prompt_cooldown_ms
        ):
            return DecisionResult(
                candidate=decision.candidate,
                should_execute=False,
                feature_mode=decision.feature_mode,
                suppressed_reason="silence_prompt_cooldown",
            )

        selected = self._arbiter.arbitrate(
            [decision.candidate],
            expected_epoch=snap.owner_epoch,
            expected_generation_id=snap.generation_id,
            safety_halted=snap.safety_halted,
        )
        if selected is None:
            return DecisionResult(
                candidate=decision.candidate,
                should_execute=False,
                feature_mode=decision.feature_mode,
                suppressed_reason="arbiter_rejected",
            )

        if selected.action_type == ActionType.BACKCHANNEL:
            self._last_backchannel_at = now
            self._turn_backchannel_count += 1
        elif selected.action_type == ActionType.PROMPT:
            self._last_silence_prompt_at = now
            self._last_activity_at = now

        self.executed_actions.append(selected)
        return DecisionResult(
            candidate=selected,
            should_execute=True,
            feature_mode=decision.feature_mode,
        )

    def start_active_loop(
        self,
        on_action: Callable[[Action], Awaitable[None]],
        *,
        interval_seconds: float = 0.5,
    ) -> None:
        if self._active_loop_task is not None or not self.has_active_features:
            return

        async def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    res = self.evaluate_active_tick()
                    if res.should_execute and res.candidate is not None:
                        await on_action(res.candidate)
                except Exception:
                    logger.debug("Controller active loop tick error", exc_info=True)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=interval_seconds)
                except asyncio.TimeoutError:
                    pass

        self._active_loop_task = asyncio.create_task(_loop(), name="controller-active-loop")

    async def close(self, reason: str = "shutdown") -> None:
        self._stop_event.set()
        if self._active_loop_task is not None:
            self._active_loop_task.cancel()
            await asyncio.gather(self._active_loop_task, return_exceptions=True)
            self._active_loop_task = None
        try:
            await self._handle.close(reason=reason)
        finally:
            await self._sdk.shutdown()
