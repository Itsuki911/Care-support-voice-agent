"""Voice conversation control & E2E telemetry instrumentation for Langfuse/OTel.

Tracks and emits structured operational spans for:
1. Turn-taking & end-of-utterance detection (method, finalization reason, turn_correlation_id)
2. Interruption control (candidate detected -> decided -> audio stopped timestamps & elapsed ms)
3. Backchannel detection (backchannel / interruption / pending, overlap start/end, agent_ended,
   transcript disposition, audio output disposition)
4. False interruption recovery (agent_false_interruption detected_at, resumed, speech_id,
   paused_at, timeout_ms, resumed_at, pause_to_resume_ms)
5. Long inactivity / silence detection (timer start, timeout_seconds, expired_at, cleared_at,
   away transition, check-in / session-close action result)
6. E2E latency breakdown (user speech end -> STT final -> LLM TTFT -> TTS TTFB -> audio start)
   plus conversation context size metrics (message count, chars, estimated tokens)
7. LLM abnormal termination & cancellation classification
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4

from opentelemetry import trace as trace_api

logger = logging.getLogger("care-support-voice-agent.voice_telemetry")

# Common Japanese backchannel utterances (short acknowledgements)
_JP_BACKCHANNELS: frozenset[str] = frozenset(
    {
        "はい",
        "はい。",
        "うん",
        "うん。",
        "ええ",
        "ええ。",
        "なるほど",
        "なるほど。",
        "そうですね",
        "そうですね。",
        "わかります",
        "わかりました",
        "わかりました。",
        "ええと",
        "あー",
        "ああ",
        "ふむ",
        "ほう",
        "おー",
        "へー",
        "ok",
        "okay",
        "uh-huh",
        "yeah",
        "yes",
    }
)


def _iso_from_epoch(ts: float | None = None) -> str:
    val = time.time() if ts is None else ts
    return datetime.fromtimestamp(val, tz=timezone.utc).isoformat()


def classify_llm_termination(
    *,
    error: BaseException | object | None = None,
    cancelled: bool = False,
    interrupted: bool = False,
    session_closing: bool = False,
) -> tuple[str, str]:
    """Classify LLM termination into (reason_code, langfuse_level)."""
    if interrupted:
        return "barge_in_cancelled", "WARNING"
    if session_closing and cancelled:
        return "session_closed", "WARNING"
    if error is not None:
        name = type(error).__name__.lower()
        msg = str(error).lower()
        if "timeout" in name or "timed out" in msg or "timeout" in msg:
            return "timeout", "ERROR"
        if "ratelimit" in name or "429" in msg or "rate limit" in msg:
            return "rate_limit", "ERROR"
        if "auth" in name or "401" in msg or "403" in msg:
            return "auth_error", "ERROR"
        if "cancel" in name:
            return "barge_in_cancelled" if not session_closing else "session_closed", "WARNING"
        if "connection" in name or "network" in msg or "502" in msg or "503" in msg or "500" in msg:
            return "provider_error", "ERROR"
        return "provider_error", "ERROR"
    if cancelled:
        return "cancelled", "WARNING"
    return "completed", "DEFAULT"


def is_likely_backchannel(text: str) -> bool:
    """Lightweight heuristic for short Japanese/English backchannels."""
    cleaned = text.strip().lower().replace("　", "").replace(" ", "")
    if not cleaned:
        return False
    if cleaned in _JP_BACKCHANNELS:
        return True
    # Very short 1-4 char Japanese acknowledgement without question mark
    if len(cleaned) <= 4 and not cleaned.endswith(("?", "？")) and any(
        cleaned.startswith(prefix) for prefix in ("はい", "うん", "ええ", "ああ", "そう")
    ):
        return True
    return False


@dataclass
class VoiceControlConfig:
    """Runtime voice turn & interruption configuration snapshot for telemetry."""

    turn_detection_method: str = "vad_endpointing"
    min_endpointing_delay_s: float = 0.6
    max_endpointing_delay_s: float = 2.0
    min_interruption_duration_s: float = 0.6
    min_interruption_words: int = 2
    interruption_stop_timeout_s: float = 1.0
    false_interruption_timeout_s: float = 2.0
    resume_false_interruption: bool = True
    user_away_timeout_s: float = 15.0
    away_check_in_enabled: bool = False


@dataclass
class _TurnLatencyState:
    correlation_id: str
    speech_id: str | None = None
    user_speech_ended_at: float | None = None
    stt_final_at: float | None = None
    eot_delay_ms: float | None = None
    transcription_delay_ms: float | None = None
    llm_ttft_ms: float | None = None
    llm_duration_ms: float | None = None
    tts_ttfb_ms: float | None = None
    tts_duration_ms: float | None = None
    agent_speech_started_at: float | None = None
    context_message_count: int | None = None
    context_total_chars: int | None = None
    context_estimated_tokens: int | None = None
    emitted: bool = False


@dataclass
class _InterruptionCandidate:
    speech_id: str | None
    turn_correlation_id: str | None
    detected_at: float
    decided_at: float | None = None
    paused_at: float | None = None
    stopped_at: float | None = None
    user_ended_at: float | None = None
    overlap_started_at: float | None = None
    transcript_text: str = ""
    classification: str = "pending"
    forced_stop: bool = False


@dataclass
class _InactivityTimerState:
    started_at: float | None = None
    timeout_seconds: float = 15.0
    expired_at: float | None = None
    cleared_at: float | None = None
    transitioned_to_away: bool = False
    away_action: str = "none"
    away_action_result: str = "none"


class VoiceTurnTelemetryTracker:
    """Tracks voice turn-taking, interruptions, backchannels, false-interruption recovery,
    long inactivity, E2E latency, and LLM termination classification, emitting OTel spans.
    """

    def __init__(
        self,
        provider: Any | None,
        session_id: str,
        *,
        config: VoiceControlConfig | None = None,
        get_user_id: Callable[[], str] | None = None,
        get_context_stats: Callable[[], dict[str, int]] | None = None,
        on_away_detected: Callable[[], Any] | None = None,
        on_interruption_stop_timeout: Callable[[], Any] | None = None,
    ) -> None:
        self._tracer = provider.get_tracer("care-support.voice_telemetry") if provider else None
        self.session_id = session_id
        self.config = config or VoiceControlConfig()
        self._get_user_id = get_user_id
        self._get_context_stats = get_context_stats
        self._on_away_detected = on_away_detected
        self._on_interruption_stop_timeout = on_interruption_stop_timeout
        self._interruption_stop_timer: Any | None = None

        self._turn_seq = 0
        self._current_turn: _TurnLatencyState | None = None
        self._active_speech_id: str | None = None
        self._agent_state: str = "initializing"
        self._user_state: str = "listening"
        self._pending_interruption: _InterruptionCandidate | None = None
        self._last_paused_interruption: _InterruptionCandidate | None = None
        self._last_agent_paused_at: float | None = None
        self._last_candidate_detected_at: float | None = None
        self._inactivity = _InactivityTimerState(timeout_seconds=self.config.user_away_timeout_s)
        self._last_eot_prediction: dict[str, float] | None = None
        self._session_closing: bool = False

        # Counters for session summary
        self.interruption_count: int = 0
        self.false_interruption_count: int = 0
        self.false_interruption_resumed_count: int = 0
        self.backchannel_count: int = 0
        self.away_transition_count: int = 0
        self.llm_termination_counts: dict[str, int] = {}

    @property
    def current_turn_correlation_id(self) -> str | None:
        return self._current_turn.correlation_id if self._current_turn else None

    def _base_attrs(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {"langfuse.session.id": self.session_id}
        if self._get_user_id is not None:
            uid = self._get_user_id()
            if uid:
                attrs["langfuse.user.id"] = uid
        if self._current_turn is not None:
            attrs["turn.correlation_id"] = self._current_turn.correlation_id
            attrs["langfuse.observation.metadata.turn_id"] = self._current_turn.correlation_id
        return attrs

    def _emit_span(
        self,
        name: str,
        attributes: dict[str, Any],
        *,
        level: str = "DEFAULT",
        status_message: str | None = None,
    ) -> None:
        if self._tracer is None:
            return
        full_attrs = {**self._base_attrs(), **attributes}
        if level != "DEFAULT":
            full_attrs["langfuse.observation.level"] = level
        if status_message:
            full_attrs["langfuse.observation.status_message"] = status_message
        try:
            with self._tracer.start_as_current_span(name, attributes=full_attrs) as span:
                if level == "ERROR":
                    span.set_status(trace_api.Status(trace_api.StatusCode.ERROR, status_message or name))
        except Exception:
            logger.debug("Failed to emit voice telemetry span %s", name, exc_info=True)

    def _new_turn(self, *, ended_at: float | None = None) -> _TurnLatencyState:
        self._turn_seq += 1
        corr_id = f"turn-{self._turn_seq}-{uuid4().hex[:8]}"
        state = _TurnLatencyState(correlation_id=corr_id, user_speech_ended_at=ended_at or time.time())
        if self._get_context_stats is not None:
            try:
                stats = self._get_context_stats()
                state.context_message_count = stats.get("message_count")
                state.context_total_chars = stats.get("total_chars")
                state.context_estimated_tokens = stats.get("estimated_tokens")
            except Exception:
                pass
        self._current_turn = state
        return state

    # ------------------------------------------------------------------
    # 1. Turn-taking & End-of-Utterance Detection
    # ------------------------------------------------------------------
    def on_eot_prediction(self, event: Any) -> None:
        self._last_eot_prediction = {
            "probability": float(getattr(event, "probability", 0.0) or 0.0),
            "threshold": float(getattr(event, "threshold", 0.0) or 0.0),
            "inference_duration_ms": round(float(getattr(event, "inference_duration", 0.0) or 0.0) * 1000.0, 2),
            "delay_ms": round(float(getattr(event, "delay", 0.0) or 0.0) * 1000.0, 2),
        }

    def on_user_turn_finalized(
        self,
        *,
        finalization_reason: str,
        method: str | None = None,
        end_of_utterance_delay_s: float | None = None,
        transcription_delay_s: float | None = None,
        timestamp: float | None = None,
    ) -> str:
        """Record end-of-utterance decision and issue a unique turn_correlation_id."""
        now = timestamp or time.time()
        turn = self._new_turn(ended_at=now)
        if end_of_utterance_delay_s is not None:
            turn.eot_delay_ms = round(end_of_utterance_delay_s * 1000.0, 2)
        if transcription_delay_s is not None:
            turn.transcription_delay_ms = round(transcription_delay_s * 1000.0, 2)

        attrs: dict[str, Any] = {
            "langfuse.observation.type": "event",
            "turn.correlation_id": turn.correlation_id,
            "turn.detection_method": method or self.config.turn_detection_method,
            "turn.finalization_reason": finalization_reason,
            "turn.finalized_at": _iso_from_epoch(now),
            "turn.min_endpointing_delay_ms": round(self.config.min_endpointing_delay_s * 1000.0, 1),
            "turn.max_endpointing_delay_ms": round(self.config.max_endpointing_delay_s * 1000.0, 1),
        }
        if turn.eot_delay_ms is not None:
            attrs["turn.end_of_utterance_delay_ms"] = turn.eot_delay_ms
        if turn.transcription_delay_ms is not None:
            attrs["turn.transcription_delay_ms"] = turn.transcription_delay_ms
        if self._last_eot_prediction:
            attrs["turn.eot_probability"] = self._last_eot_prediction["probability"]
            attrs["turn.eot_threshold"] = self._last_eot_prediction["threshold"]
            attrs["turn.eot_inference_duration_ms"] = self._last_eot_prediction["inference_duration_ms"]
            self._last_eot_prediction = None

        self._emit_span("voice.turn_detection", attrs)
        return turn.correlation_id

    # ------------------------------------------------------------------
    # 2. Speech lifecycle & correlation
    # ------------------------------------------------------------------
    def on_speech_created(self, event: Any) -> None:
        handle = getattr(event, "speech_handle", None)
        speech_id = getattr(handle, "id", None) or f"speech-{uuid4().hex[:8]}"
        self._active_speech_id = str(speech_id)
        if self._current_turn is None:
            self._new_turn()
        assert self._current_turn is not None
        self._current_turn.speech_id = self._active_speech_id
        self._emit_span(
            "voice.speech_linked",
            {
                "langfuse.observation.type": "event",
                "turn.correlation_id": self._current_turn.correlation_id,
                "lk.speech_id": self._active_speech_id,
                "speech.source": str(getattr(event, "source", "unknown")),
                "speech.user_initiated": bool(getattr(event, "user_initiated", False)),
            },
        )

    # ------------------------------------------------------------------
    # 3. User / Agent State Changes (Interruption, Inactivity, E2E)
    # ------------------------------------------------------------------
    def on_user_state_changed(self, event: Any) -> None:
        old_state = str(getattr(event, "old_state", ""))
        new_state = str(getattr(event, "new_state", ""))
        now = float(getattr(event, "created_at", 0.0) or 0.0) or time.time()
        self._user_state = new_state

        # User starts speaking while agent is speaking -> interruption candidate
        if new_state == "speaking":
            if self._inactivity.started_at is not None and self._inactivity.cleared_at is None:
                self._clear_inactivity_timer(now, reason="user_speaking")
            if self._agent_state == "speaking" and self._pending_interruption is None:
                self._pending_interruption = _InterruptionCandidate(
                    speech_id=self._active_speech_id,
                    turn_correlation_id=self.current_turn_correlation_id,
                    detected_at=now,
                    overlap_started_at=now,
                )

        # User stops speaking -> end of utterance candidate
        elif old_state == "speaking" and new_state == "listening":
            if self._pending_interruption is not None:
                cand = self._pending_interruption
                cand.user_ended_at = now
                speech_dur_s = max(0.0, now - cand.detected_at)
                # If agent kept speaking without deciding to interrupt and user speech was
                # shorter than min_interruption_duration_s, clear stale candidate so normal
                # agent speech completion later is not misreported as a long interruption.
                if (
                    self._agent_state == "speaking"
                    and cand.decided_at is None
                    and speech_dur_s < self.config.min_interruption_duration_s
                ):
                    self._last_candidate_detected_at = cand.detected_at
                    self._pending_interruption = None
            else:
                self.on_user_turn_finalized(
                    finalization_reason="vad_end_of_speech",
                    timestamp=now,
                )

        # Transition to away (long silence timeout expired)
        if new_state == "away":
            self.away_transition_count += 1
            self._inactivity.expired_at = now
            self._inactivity.transitioned_to_away = True
            away_action = "prompt_check_in" if self.config.away_check_in_enabled else "none"
            away_result = "skipped"
            if self.config.away_check_in_enabled and self._on_away_detected is not None:
                try:
                    self._on_away_detected()
                    away_result = "triggered"
                except Exception:
                    away_result = "failed"
            self._inactivity.away_action = away_action
            self._inactivity.away_action_result = away_result
            self._emit_span(
                "voice.inactivity_detection",
                {
                    "langfuse.observation.type": "event",
                    "inactivity.timer_started_at": _iso_from_epoch(self._inactivity.started_at)
                    if self._inactivity.started_at
                    else "unknown",
                    "inactivity.timeout_seconds": self._inactivity.timeout_seconds,
                    "inactivity.expired_at": _iso_from_epoch(now),
                    "inactivity.cleared_at": "",
                    "inactivity.transitioned_to_away": True,
                    "inactivity.away_action": away_action,
                    "inactivity.away_action_result": away_result,
                },
                level="WARNING",
            )
        elif old_state == "away" and new_state != "away":
            self._clear_inactivity_timer(now, reason=f"returned_to_{new_state}")

    def _start_inactivity_timer(self, now: float) -> None:
        self._inactivity = _InactivityTimerState(
            started_at=now,
            timeout_seconds=self.config.user_away_timeout_s,
        )

    def _clear_inactivity_timer(self, now: float, *, reason: str) -> None:
        if self._inactivity.started_at is None:
            return
        self._inactivity.cleared_at = now
        elapsed_s = round(max(0.0, now - self._inactivity.started_at), 3)
        self._emit_span(
            "voice.inactivity_detection",
            {
                "langfuse.observation.type": "event",
                "inactivity.timer_started_at": _iso_from_epoch(self._inactivity.started_at),
                "inactivity.timeout_seconds": self._inactivity.timeout_seconds,
                "inactivity.expired_at": _iso_from_epoch(self._inactivity.expired_at)
                if self._inactivity.expired_at
                else "",
                "inactivity.cleared_at": _iso_from_epoch(now),
                "inactivity.elapsed_seconds": elapsed_s,
                "inactivity.clear_reason": reason,
                "inactivity.transitioned_to_away": self._inactivity.transitioned_to_away,
                "inactivity.away_action": self._inactivity.away_action,
                "inactivity.away_action_result": "user_returned"
                if self._inactivity.transitioned_to_away
                else self._inactivity.away_action_result,
            },
        )
        self._inactivity = _InactivityTimerState(timeout_seconds=self.config.user_away_timeout_s)

    def on_agent_state_changed(self, event: Any) -> None:
        old_state = str(getattr(event, "old_state", ""))
        new_state = str(getattr(event, "new_state", ""))
        now = float(getattr(event, "created_at", 0.0) or 0.0) or time.time()
        self._agent_state = new_state

        # Agent starts speaking -> record E2E audio start time & clear inactivity
        if new_state == "speaking":
            if self._current_turn is not None and self._current_turn.agent_speech_started_at is None:
                self._current_turn.agent_speech_started_at = now
                self._maybe_emit_e2e_latency()

        # Agent stops speaking
        if old_state == "speaking" and new_state != "speaking":
            self._cancel_interruption_stop_guard()
            self._last_agent_paused_at = now
            # If an interruption candidate was active, audio has now stopped
            if self._pending_interruption is not None:
                cand = self._pending_interruption
                stale_after_s = max(1.0, self.config.false_interruption_timeout_s)
                is_stale_untriggered = (
                    cand.decided_at is None
                    and cand.user_ended_at is not None
                    and (now - cand.user_ended_at) > stale_after_s
                )
                if is_stale_untriggered:
                    # User stopped speaking long before agent finished; agent completed normally.
                    self._last_candidate_detected_at = cand.detected_at
                    self._pending_interruption = None
                else:
                    cand.stopped_at = now
                    cand.paused_at = now
                    if cand.decided_at is None:
                        cand.decided_at = now
                    elapsed_ms = round(max(0.0, (cand.stopped_at - cand.detected_at) * 1000.0), 2)
                    self.interruption_count += 1
                    self._emit_span(
                        "voice.interruption_control",
                        {
                            "langfuse.observation.type": "event",
                            "interruption.speech_id": cand.speech_id or "",
                            "turn.correlation_id": cand.turn_correlation_id or "",
                            "interruption.detected_at": _iso_from_epoch(cand.detected_at),
                            "interruption.decided_at": _iso_from_epoch(cand.decided_at),
                            "interruption.stopped_at": _iso_from_epoch(cand.stopped_at),
                            "interruption.candidate_to_stop_ms": elapsed_ms,
                            "interruption.min_duration_ms": round(self.config.min_interruption_duration_s * 1000.0, 1),
                            "interruption.min_words": self.config.min_interruption_words,
                            "interruption.stop_timeout_ms": round(self.config.interruption_stop_timeout_s * 1000.0, 1),
                            "interruption.forced_stop": cand.forced_stop,
                        },
                        level="WARNING",
                    )
                    self._last_paused_interruption = cand
                    self._pending_interruption = None
            if new_state == "listening":
                self._start_inactivity_timer(now)
        elif new_state == "listening" and self._inactivity.started_at is None:
            self._start_inactivity_timer(now)

    # ------------------------------------------------------------------
    # 4. Backchannel & Overlapping Speech Detection
    # ------------------------------------------------------------------
    def on_overlapping_speech(self, event: Any) -> None:
        now = float(getattr(event, "created_at", 0.0) or 0.0) or time.time()
        detected_at = float(getattr(event, "detected_at", 0.0) or 0.0) or now
        overlap_started_at = float(getattr(event, "overlap_started_at", 0.0) or 0.0) or detected_at
        is_interruption = getattr(event, "is_interruption", None)
        agent_ended = bool(getattr(event, "agent_ended", False))
        detection_delay = getattr(event, "detection_delay", None)
        probability = getattr(event, "probability", None)
        speech_input = getattr(event, "speech_input", None)
        transcript_str = str(speech_input) if isinstance(speech_input, str) else ""

        if is_interruption is True:
            classification = "interruption"
            transcript_disp = "adopted"
            audio_disp = "stopped"
        elif is_interruption is False:
            classification = "backchannel"
            transcript_disp = "discarded"
            audio_disp = "continued"
            self.backchannel_count += 1
        else:
            if transcript_str and is_likely_backchannel(transcript_str):
                classification = "backchannel"
                transcript_disp = "discarded"
                audio_disp = "continued"
                self.backchannel_count += 1
            else:
                classification = "pending"
                transcript_disp = "held"
                audio_disp = "continued" if not agent_ended else "stopped"

        if self._pending_interruption is not None:
            self._pending_interruption.decided_at = now
            self._pending_interruption.overlap_started_at = overlap_started_at
            self._pending_interruption.classification = classification
            if classification == "backchannel":
                self._cancel_interruption_stop_guard()
                self._pending_interruption = None
            elif classification == "interruption":
                self._schedule_interruption_stop_guard()
        elif classification == "interruption" and self._agent_state == "speaking":
            self._pending_interruption = _InterruptionCandidate(
                speech_id=self._active_speech_id,
                turn_correlation_id=self.current_turn_correlation_id,
                detected_at=overlap_started_at,
                decided_at=now,
                overlap_started_at=overlap_started_at,
                classification="interruption",
            )
            self._schedule_interruption_stop_guard()

        attrs: dict[str, Any] = {
            "langfuse.observation.type": "event",
            "backchannel.classification": classification,
            "backchannel.overlap_started_at": _iso_from_epoch(overlap_started_at),
            "backchannel.overlap_ended_at": _iso_from_epoch(now),
            "backchannel.agent_ended": agent_ended,
            "backchannel.transcript_disposition": transcript_disp,
            "backchannel.audio_output_disposition": audio_disp,
            "backchannel.speech_id": self._active_speech_id or "",
        }
        if isinstance(detection_delay, (int, float)):
            attrs["backchannel.detection_delay_ms"] = round(float(detection_delay) * 1000.0, 2)
        if isinstance(probability, (int, float)):
            attrs["backchannel.probability"] = round(float(probability), 4)

        self._emit_span("voice.backchannel_detection", attrs)

    def on_user_transcript(self, *, transcript: str, is_final: bool, timestamp: float | None = None) -> None:
        now = timestamp or time.time()
        if is_final:
            if self._current_turn is not None and self._current_turn.stt_final_at is None:
                self._current_turn.stt_final_at = now

            # If user uttered a short backchannel while agent was speaking (without OverlappingSpeechEvent)
            if self._agent_state == "speaking" and is_likely_backchannel(transcript):
                self.backchannel_count += 1
                overlap_start = (
                    self._pending_interruption.overlap_started_at
                    if self._pending_interruption and self._pending_interruption.overlap_started_at
                    else now
                )
                self._emit_span(
                    "voice.backchannel_detection",
                    {
                        "langfuse.observation.type": "event",
                        "backchannel.classification": "backchannel",
                        "backchannel.overlap_started_at": _iso_from_epoch(overlap_start),
                        "backchannel.overlap_ended_at": _iso_from_epoch(now),
                        "backchannel.agent_ended": False,
                        "backchannel.transcript_disposition": "discarded",
                        "backchannel.audio_output_disposition": "continued",
                        "backchannel.speech_id": self._active_speech_id or "",
                        "backchannel.heuristic_matched": True,
                    },
                )

    # ------------------------------------------------------------------
    # 5. False Interruption Recovery
    # ------------------------------------------------------------------
    def on_false_interruption(self, event: Any) -> None:
        now = float(getattr(event, "created_at", 0.0) or 0.0) or time.time()
        resumed = bool(getattr(event, "resumed", False))
        self.false_interruption_count += 1
        if resumed:
            self.false_interruption_resumed_count += 1

        paused_cand = self._last_paused_interruption or self._pending_interruption
        speech_id = (paused_cand.speech_id if paused_cand else None) or self._active_speech_id or ""
        paused_at = (
            (paused_cand.paused_at if paused_cand and paused_cand.paused_at else None)
            or self._last_agent_paused_at
            or (paused_cand.detected_at if paused_cand else None)
            or self._last_candidate_detected_at
        )
        resumed_at = now if resumed else None
        pause_to_resume_ms = (
            round(max(0.0, (resumed_at - paused_at) * 1000.0), 2)
            if paused_at is not None and resumed_at is not None
            else None
        )

        attrs: dict[str, Any] = {
            "langfuse.observation.type": "event",
            "false_interruption.detected_at": _iso_from_epoch(now),
            "false_interruption.resumed": resumed,
            "false_interruption.speech_id": speech_id,
            "false_interruption.paused_at": _iso_from_epoch(paused_at) if paused_at else "",
            "false_interruption.timeout_ms": round(self.config.false_interruption_timeout_s * 1000.0, 1),
            "false_interruption.resumed_at": _iso_from_epoch(resumed_at) if resumed_at else "",
        }
        if pause_to_resume_ms is not None:
            attrs["false_interruption.pause_to_resume_ms"] = pause_to_resume_ms

        self._emit_span("voice.false_interruption_recovery", attrs, level="WARNING")
        self._last_paused_interruption = None
        self._pending_interruption = None

    # ------------------------------------------------------------------
    # 6. Metrics Collection (E2E Latency & LLM Cancellation)
    # ------------------------------------------------------------------
    def on_metrics_collected(self, event: Any) -> None:
        metrics = getattr(event, "metrics", event)
        if metrics is None:
            return
        if self._current_turn is None:
            self._new_turn()
        assert self._current_turn is not None

        # End-of-utterance metrics
        if hasattr(metrics, "end_of_utterance_delay"):
            eou = float(getattr(metrics, "end_of_utterance_delay", 0.0) or 0.0)
            tr_delay = float(getattr(metrics, "transcription_delay", 0.0) or 0.0)
            self._current_turn.eot_delay_ms = round(eou * 1000.0, 2)
            self._current_turn.transcription_delay_ms = round(tr_delay * 1000.0, 2)
            self.on_user_turn_finalized(
                finalization_reason="endpointing_metrics",
                end_of_utterance_delay_s=eou,
                transcription_delay_s=tr_delay,
            )

        # LLM metrics
        elif hasattr(metrics, "prompt_tokens") or hasattr(metrics, "ttft"):
            ttft = float(getattr(metrics, "ttft", 0.0) or 0.0)
            dur = float(getattr(metrics, "duration", 0.0) or 0.0)
            cancelled = bool(getattr(metrics, "cancelled", False))
            self._current_turn.llm_ttft_ms = round(ttft * 1000.0, 2)
            self._current_turn.llm_duration_ms = round(dur * 1000.0, 2)
            if cancelled:
                self.record_llm_termination(
                    cancelled=True,
                    interrupted=self._pending_interruption is not None or self._last_paused_interruption is not None,
                    session_closing=self._session_closing,
                    duration_ms=self._current_turn.llm_duration_ms,
                )

        # TTS metrics
        elif hasattr(metrics, "characters_count") or hasattr(metrics, "ttfb"):
            ttfb = float(getattr(metrics, "ttfb", 0.0) or 0.0)
            dur = float(getattr(metrics, "duration", 0.0) or 0.0)
            self._current_turn.tts_ttfb_ms = round(ttfb * 1000.0, 2)
            self._current_turn.tts_duration_ms = round(dur * 1000.0, 2)
            self._maybe_emit_e2e_latency()

    def record_llm_termination(
        self,
        *,
        error: BaseException | object | None = None,
        cancelled: bool = False,
        interrupted: bool = False,
        session_closing: bool = False,
        duration_ms: float | None = None,
        source: str = "llm",
    ) -> str:
        reason, level = classify_llm_termination(
            error=error,
            cancelled=cancelled,
            interrupted=interrupted,
            session_closing=session_closing,
        )
        self.llm_termination_counts[reason] = self.llm_termination_counts.get(reason, 0) + 1
        attrs: dict[str, Any] = {
            "langfuse.observation.type": "event",
            "llm.termination.reason": reason,
            "llm.termination.source": source,
            "llm.termination.cancelled": cancelled,
            "llm.termination.interrupted": interrupted,
            "llm.termination.speech_id": self._active_speech_id or "",
        }
        if error is not None:
            attrs["error.type"] = type(error).__name__
        if duration_ms is not None:
            attrs["llm.termination.duration_ms"] = duration_ms
        self._emit_span(
            "llm.termination",
            attrs,
            level=level,
            status_message=f"LLM terminated: {reason}",
        )
        return reason

    def _maybe_emit_e2e_latency(self) -> None:
        turn = self._current_turn
        if turn is None or turn.emitted:
            return
        if turn.agent_speech_started_at is None and turn.tts_ttfb_ms is None and turn.llm_ttft_ms is None:
            return
        turn.emitted = True

        attrs: dict[str, Any] = {
            "langfuse.observation.type": "span",
            "turn.correlation_id": turn.correlation_id,
            "lk.speech_id": turn.speech_id or "",
        }
        if turn.user_speech_ended_at and turn.agent_speech_started_at:
            attrs["e2e.total_response_ms"] = round(
                max(0.0, (turn.agent_speech_started_at - turn.user_speech_ended_at) * 1000.0), 2
            )
        if turn.user_speech_ended_at and turn.stt_final_at:
            attrs["e2e.stt_final_ms"] = round(
                max(0.0, (turn.stt_final_at - turn.user_speech_ended_at) * 1000.0), 2
            )
        if turn.eot_delay_ms is not None:
            attrs["e2e.eot_delay_ms"] = turn.eot_delay_ms
        if turn.transcription_delay_ms is not None:
            attrs["e2e.transcription_delay_ms"] = turn.transcription_delay_ms
        if turn.llm_ttft_ms is not None:
            attrs["e2e.llm_ttft_ms"] = turn.llm_ttft_ms
        if turn.llm_duration_ms is not None:
            attrs["e2e.llm_duration_ms"] = turn.llm_duration_ms
        if turn.tts_ttfb_ms is not None:
            attrs["e2e.tts_ttfb_ms"] = turn.tts_ttfb_ms
        if turn.tts_duration_ms is not None:
            attrs["e2e.tts_duration_ms"] = turn.tts_duration_ms
        if turn.context_message_count is not None:
            attrs["context.message_count"] = turn.context_message_count
        if turn.context_total_chars is not None:
            attrs["context.total_chars"] = turn.context_total_chars
        if turn.context_estimated_tokens is not None:
            attrs["context.estimated_tokens"] = turn.context_estimated_tokens

        self._emit_span("voice.e2e_latency", attrs)

    def _cancel_interruption_stop_guard(self) -> None:
        if self._interruption_stop_timer is not None:
            try:
                self._interruption_stop_timer.cancel()
            except Exception:
                pass
            self._interruption_stop_timer = None

    def _schedule_interruption_stop_guard(self) -> None:
        self._cancel_interruption_stop_guard()
        if self._on_interruption_stop_timeout is None or self._session_closing:
            return
        timeout_s = max(0.1, float(self.config.interruption_stop_timeout_s))
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        def _fire() -> None:
            self._interruption_stop_timer = None
            if self._session_closing or self._agent_state != "speaking":
                return
            if self._pending_interruption is not None:
                self._pending_interruption.forced_stop = True
            try:
                assert self._on_interruption_stop_timeout is not None
                self._on_interruption_stop_timeout()
            except Exception:
                logger.debug("Forced interruption stop callback failed", exc_info=True)

        self._interruption_stop_timer = loop.call_later(timeout_s, _fire)

    def mark_closing(self) -> None:
        self._session_closing = True
        self._cancel_interruption_stop_guard()

    def summary_attributes(self) -> dict[str, Any]:
        return {
            "voice.interruption_count": self.interruption_count,
            "voice.false_interruption_count": self.false_interruption_count,
            "voice.false_interruption_resumed_count": self.false_interruption_resumed_count,
            "voice.backchannel_count": self.backchannel_count,
            "voice.away_transition_count": self.away_transition_count,
            "voice.turn_count": self._turn_seq,
        }

    def bind(self, session: Any) -> None:
        """Register listeners on a LiveKit AgentSession safely."""
        if not hasattr(session, "on"):
            return

        @session.on("user_state_changed")
        def _on_user_state(ev: Any) -> None:
            self.on_user_state_changed(ev)

        @session.on("agent_state_changed")
        def _on_agent_state(ev: Any) -> None:
            self.on_agent_state_changed(ev)

        @session.on("speech_created")
        def _on_speech_created(ev: Any) -> None:
            self.on_speech_created(ev)

        @session.on("agent_false_interruption")
        def _on_false_interruption(ev: Any) -> None:
            self.on_false_interruption(ev)

        @session.on("overlapping_speech")
        def _on_overlapping_speech(ev: Any) -> None:
            self.on_overlapping_speech(ev)

        @session.on("eot_prediction")
        def _on_eot(ev: Any) -> None:
            self.on_eot_prediction(ev)

        @session.on("metrics_collected")
        def _on_metrics(ev: Any) -> None:
            self.on_metrics_collected(ev)

        @session.on("error")
        def _on_error(ev: Any) -> None:
            self.record_llm_termination(
                error=getattr(ev, "error", None),
                source=str(getattr(ev, "source", "session")),
                session_closing=self._session_closing,
            )
