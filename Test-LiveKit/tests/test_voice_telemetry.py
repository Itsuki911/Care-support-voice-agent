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
    assert cfg.max_endpointing_delay_s == 2.0
    assert cfg.interruption_stop_timeout_s == 1.0
    assert cfg.resume_false_interruption is True
    assert cfg.false_interruption_timeout_s >= 1.0


def test_interruption_stop_timeout_triggers_forced_stop():
    import asyncio

    async def _run():
        provider, mem, _ = _make_provider()
        forced_calls: list[bool] = []
        cfg = VoiceControlConfig(interruption_stop_timeout_s=0.1)
        tracker = VoiceTurnTelemetryTracker(
            provider,
            "sess-force-stop",
            config=cfg,
            on_interruption_stop_timeout=lambda: forced_calls.append(True),
        )
        tracker.on_agent_state_changed(SimpleNamespace(old_state="listening", new_state="speaking", created_at=100.0))
        tracker.on_user_state_changed(SimpleNamespace(old_state="listening", new_state="speaking", created_at=101.0))
        tracker.on_overlapping_speech(
            SimpleNamespace(is_interruption=True, overlap_started_at=101.0, detected_at=101.0, created_at=101.5)
        )
        await asyncio.sleep(0.15)
        assert forced_calls == [True]
        tracker.on_agent_state_changed(SimpleNamespace(old_state="speaking", new_state="listening", created_at=102.5))
        spans = [s for s in mem.get_finished_spans() if s.name == "voice.interruption_control"]
        assert len(spans) == 1
        assert spans[0].attributes["interruption.forced_stop"] is True
        assert spans[0].attributes["interruption.stop_timeout_ms"] == 100.0

    asyncio.run(_run())


def test_short_untriggered_user_speech_does_not_emit_stale_interruption():
    provider, mem, _ = _make_provider()
    cfg = VoiceControlConfig(min_interruption_duration_s=0.6, false_interruption_timeout_s=2.0)
    tracker = VoiceTurnTelemetryTracker(provider, "sess-stale", config=cfg)

    # Agent starts speaking at t=100.0
    tracker.on_agent_state_changed(SimpleNamespace(old_state="listening", new_state="speaking", created_at=100.0))
    # User makes a 59ms noise at t=104.0 -> stops at t=104.059 while agent keeps speaking
    tracker.on_user_state_changed(SimpleNamespace(old_state="listening", new_state="speaking", created_at=104.0))
    tracker.on_user_state_changed(SimpleNamespace(old_state="speaking", new_state="listening", created_at=104.059))
    # Agent finishes naturally 17.6s later at t=121.6
    tracker.on_agent_state_changed(SimpleNamespace(old_state="speaking", new_state="listening", created_at=121.6))

    interruption_spans = [s for s in mem.get_finished_spans() if s.name == "voice.interruption_control"]
    assert interruption_spans == []
    assert tracker.interruption_count == 0


def test_false_interruption_records_non_empty_paused_at():
    provider, mem, _ = _make_provider()
    tracker = VoiceTurnTelemetryTracker(provider, "sess-fi")

    tracker.on_agent_state_changed(SimpleNamespace(old_state="listening", new_state="speaking", created_at=200.0))
    tracker.on_agent_state_changed(SimpleNamespace(old_state="speaking", new_state="listening", created_at=202.0))
    tracker.on_false_interruption(SimpleNamespace(resumed=True, created_at=204.0))

    fi_spans = [s for s in mem.get_finished_spans() if s.name == "voice.false_interruption_recovery"]
    assert len(fi_spans) == 1
    assert fi_spans[0].attributes["false_interruption.paused_at"] != ""
    assert fi_spans[0].attributes["false_interruption.pause_to_resume_ms"] == 2000.0


def test_session_monitor_distinguishes_approval_vs_execution_failure():
    provider, mem, _ = _make_provider()
    mon = SessionMonitor(provider, "sess-tool-state", allow_pii=False)
    mon.tool_state("exec-1", "list_calendar_events", "pending")
    mon.tool_state("exec-1", "list_calendar_events", "approved")
    mon.tool_state("exec-1", "list_calendar_events", "running")
    mon.tool_state("exec-1", "list_calendar_events", "failed")

    span = mem.get_finished_spans()[-1]
    assert span.name == "external_tool"
    assert span.attributes["approval.obtained"] is True
    assert span.status.description == "Tool execution failed"


def test_post_session_pipeline_captures_all_tools_errors_and_voice_latencies():
    from evaluations.post_session_pipeline import build_voice_agent_eval_dataset

    trace_doc = {
        "totalCost": 0.002184,
        "observations": [
            {
                "id": "obs-cal",
                "name": "list_calendar_events",
                "type": "TOOL",
                "level": "ERROR",
                "latency": 3.411,
                "metadata": {"attributes.gen_ai.operation.name": "execute_tool", "attributes.lk.function_tool.is_error": True},
            },
            {
                "id": "obs-ext",
                "name": "external_tool",
                "type": "TOOL",
                "level": "ERROR",
                "latency": 6.814,
                "metadata": {"attributes.tool.name": "list_calendar_events", "attributes.tool.state": "failed", "attributes.approval.obtained": True},
            },
            {
                "id": "obs-summary",
                "name": "tool_execution_summary",
                "type": "TOOL",
                "level": "DEFAULT",
                "metadata": {"attributes.tool.name": "list_calendar_events"},
            },
            {
                "id": "obs-mem",
                "name": "save_memory",
                "type": "TOOL",
                "level": "DEFAULT",
                "latency": 0.12,
                "metadata": {"attributes.gen_ai.operation.name": "execute_tool"},
            },
            {
                "id": "obs-e2e",
                "name": "voice.e2e_latency",
                "type": "EVENT",
                "metadata": {
                    "attributes.e2e.total_response_ms": 2190.84,
                    "attributes.e2e.eot_delay_ms": 601.47,
                    "attributes.e2e.stt_final_ms": 62.01,
                },
            },
            {
                "id": "obs-turn",
                "name": "conversation_turn",
                "type": "EVENT",
                "metadata": {"attributes.turn.id": "turn-1", "attributes.turn.metrics.tts_node_ttfb": 0.478},
            },
            {
                "id": "obs-llm",
                "name": "llm_request",
                "type": "GENERATION",
                "timeToFirstToken": 1.25,
            },
        ],
    }
    dataset = build_voice_agent_eval_dataset(
        session_id="sess-eval-test",
        session_type="voice",
        transcript_doc={"turns": [{"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"}]},
        trace_doc=trace_doc,
    )
    sc = dataset["scenarios"][0]
    actual_by_name = {t["name"]: t for t in sc["tools"]["actual"]}
    assert set(actual_by_name.keys()) == {"list_calendar_events", "save_memory"}
    assert actual_by_name["list_calendar_events"]["status"] == "error"
    assert actual_by_name["list_calendar_events"]["approval_obtained"] is True
    assert actual_by_name["save_memory"]["status"] == "success"
    assert sc["reliability"]["error"] is True
    assert sc["latencies_ms"]["end_to_end"] == [2190.84]
    assert sc["latencies_ms"]["end_of_utterance"] == [601.47]
    assert sc["latencies_ms"]["stt"] == [62.01]
    assert sc["latencies_ms"]["tts_ttfb"] == [478.0]
    assert sc["latencies_ms"]["llm_ttft"] == [1250.0]
    assert sc["usage"]["cost_usd"] == 0.002184
