"""Tests for voice conversation control telemetry, trace hierarchy repair, and dynamic user_id."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent import _build_voice_control_config, _extract_participant_user_id, _resolve_participant_user_id
from observability import bind_session_context, unbind_session_context, update_session_user_id
from session_monitor import SessionMonitor
from trace_export import ReportingExporter
from voice_telemetry import VoiceControlConfig, VoiceTurnTelemetryTracker, classify_llm_termination, is_likely_backchannel


def _make_provider():
    mem = InMemorySpanExporter()
    exporter = ReportingExporter(mem)
    provider = TracerProvider()
    provider.export_diagnostics = exporter
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, mem, exporter


def test_turn_detection_interruption_backchannel_false_interruption_and_inactivity():
    provider, mem, _ = _make_provider()
    away_called = {"count": 0}
    tracker = VoiceTurnTelemetryTracker(
        provider,
        "sess-voice-1",
        config=VoiceControlConfig(
            min_interruption_duration_s=0.6,
            min_interruption_words=2,
            false_interruption_timeout_s=2.0,
            user_away_timeout_s=15.0,
            away_check_in_enabled=True,
        ),
        get_user_id=lambda: "user-42",
        get_context_stats=lambda: {"message_count": 4, "total_chars": 120, "estimated_tokens": 60},
        on_away_detected=lambda: away_called.__setitem__("count", away_called["count"] + 1),
    )

    # 1. Turn detection + EOT prediction
    tracker.on_eot_prediction(SimpleNamespace(probability=0.92, threshold=0.7, inference_duration=0.04, delay=0.55))
    corr_id = tracker.on_user_turn_finalized(
        finalization_reason="eot_probability",
        end_of_utterance_delay_s=0.55,
        transcription_delay_s=0.18,
    )
    assert corr_id.startswith("turn-1-")

    # 2. Speech created & linked to the same correlation ID
    tracker.on_speech_created(
        SimpleNamespace(speech_handle=SimpleNamespace(id="speech-abc"), source="reply", user_initiated=True)
    )

    # 3. E2E latency (LLM + TTS + speaking start)
    tracker.on_metrics_collected(SimpleNamespace(metrics=SimpleNamespace(prompt_tokens=100, ttft=0.45, duration=1.1, cancelled=False)))
    tracker.on_metrics_collected(SimpleNamespace(metrics=SimpleNamespace(characters_count=40, ttfb=0.32, duration=1.5)))
    tracker.on_agent_state_changed(SimpleNamespace(old_state="thinking", new_state="speaking", created_at=1000.0))

    # 4. Backchannel detection while speaking
    assert is_likely_backchannel("はい") is True
    assert is_likely_backchannel("明日の予定を教えてください") is False
    tracker.on_overlapping_speech(
        SimpleNamespace(
            created_at=1001.0,
            detected_at=1000.8,
            overlap_started_at=1000.7,
            is_interruption=False,
            agent_ended=False,
            detection_delay=0.12,
            probability=0.15,
            speech_input="はい",
        )
    )

    # 5. Interruption candidate -> audio stops -> false interruption recovery
    tracker.on_user_state_changed(SimpleNamespace(old_state="listening", new_state="speaking", created_at=1002.0))
    tracker.on_agent_state_changed(SimpleNamespace(old_state="speaking", new_state="listening", created_at=1002.35))
    tracker.on_false_interruption(SimpleNamespace(resumed=True, created_at=1004.1))

    # 6. Long inactivity -> away -> user returns
    tracker.on_user_state_changed(SimpleNamespace(old_state="listening", new_state="away", created_at=1018.0))
    assert away_called["count"] == 1
    tracker.on_user_state_changed(SimpleNamespace(old_state="away", new_state="speaking", created_at=1025.0))

    spans = mem.get_finished_spans()
    by_name = {}
    for s in spans:
        by_name.setdefault(s.name, []).append(s)

    # Turn detection
    turn_span = by_name["voice.turn_detection"][0]
    assert turn_span.attributes["turn.correlation_id"] == corr_id
    assert turn_span.attributes["turn.finalization_reason"] == "eot_probability"
    assert turn_span.attributes["langfuse.user.id"] == "user-42"

    # Speech linked to same turn_correlation_id
    speech_span = by_name["voice.speech_linked"][0]
    assert speech_span.attributes["turn.correlation_id"] == corr_id
    assert speech_span.attributes["lk.speech_id"] == "speech-abc"

    # E2E latency + context metrics
    e2e_span = by_name["voice.e2e_latency"][0]
    assert e2e_span.attributes["e2e.llm_ttft_ms"] == 450.0
    assert e2e_span.attributes["e2e.tts_ttfb_ms"] == 320.0
    assert e2e_span.attributes["context.message_count"] == 4

    # Backchannel
    bc_span = by_name["voice.backchannel_detection"][0]
    assert bc_span.attributes["backchannel.classification"] == "backchannel"
    assert bc_span.attributes["backchannel.transcript_disposition"] == "discarded"
    assert bc_span.attributes["backchannel.audio_output_disposition"] == "continued"
    assert bc_span.attributes["backchannel.agent_ended"] is False

    # Interruption control
    int_span = by_name["voice.interruption_control"][0]
    assert int_span.attributes["interruption.speech_id"] == "speech-abc"
    assert int_span.attributes["interruption.candidate_to_stop_ms"] == 350.0

    # False interruption recovery
    fi_span = by_name["voice.false_interruption_recovery"][0]
    assert fi_span.attributes["false_interruption.resumed"] is True
    assert fi_span.attributes["false_interruption.speech_id"] == "speech-abc"
    assert fi_span.attributes["false_interruption.timeout_ms"] == 2000.0
    assert fi_span.attributes["false_interruption.pause_to_resume_ms"] == 1750.0

    # Inactivity detection (away + cleared)
    inact_spans = by_name["voice.inactivity_detection"]
    assert any(s.attributes.get("inactivity.transitioned_to_away") is True for s in inact_spans)
    assert any(s.attributes.get("inactivity.away_action") == "prompt_check_in" for s in inact_spans)
    assert any(s.attributes.get("inactivity.cleared_at") for s in inact_spans)


def test_llm_termination_classification():
    assert classify_llm_termination(interrupted=True) == ("barge_in_cancelled", "WARNING")
    assert classify_llm_termination(error=TimeoutError("timed out")) == ("timeout", "ERROR")
    assert classify_llm_termination(error=RuntimeError("429 rate limit exceeded")) == ("rate_limit", "ERROR")
    assert classify_llm_termination(cancelled=True, session_closing=True) == ("session_closed", "WARNING")


def test_dynamic_user_id_resolution_and_exporter_override():
    p_meta = SimpleNamespace(identity="browser-1", metadata='{"user_id": "caregiver-99"}')
    p_agent = SimpleNamespace(identity="agent-bot", metadata="")
    room = SimpleNamespace(remote_participants={"a": p_agent, "b": p_meta})
    assert _extract_participant_user_id(p_agent) is None
    assert _resolve_participant_user_id(room) == "caregiver-99"

    provider, mem, _ = _make_provider()
    token = bind_session_context("sess-dyn", user_id="default-user")
    try:
        update_session_user_id("caregiver-99", provider)
        tracer = provider.get_tracer("test")
        with tracer.start_as_current_span("child_span", attributes={"langfuse.user.id": "default-user"}):
            pass
    finally:
        unbind_session_context(token)

    finished = mem.get_finished_spans()
    assert finished[-1].attributes["langfuse.user.id"] == "caregiver-99"


def test_session_monitor_tool_io_metadata_respects_pii_policy():
    provider, mem, _ = _make_provider()
    mon = SessionMonitor(provider, "sess-pii", allow_pii=False, get_user_id=lambda: "u-1")
    mon.record_tool_execution(
        tool_name="search_web",
        arguments='{"query": "secret query"}',
        output="secret answer",
        is_error=False,
    )
    span = mem.get_finished_spans()[-1]
    assert span.name == "tool_execution_summary"
    assert span.attributes["tool.arg_keys"] == "query"
    assert span.attributes["content.redacted"] is True
    assert "langfuse.observation.input" not in span.attributes
    assert "langfuse.observation.output" not in span.attributes


def test_voice_control_config_defaults():
    cfg = _build_voice_control_config({})
    assert cfg.min_interruption_duration_s >= 0.5
    assert cfg.min_interruption_words >= 1
    assert cfg.resume_false_interruption is True
    assert cfg.false_interruption_timeout_s >= 1.0
