"""Content-safe lifecycle, approval, tool I/O metadata, and per-turn records attached to SDK traces."""
from __future__ import annotations

import json
from time import time_ns
from typing import Any, Callable

from opentelemetry import trace

from voice_telemetry import classify_llm_termination


def current_trace_context():
    """会話イベントの親となる有効な OTel コンテキストのみを記録する。"""
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None, None
    return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"


def _extract_arg_keys(raw_args: Any) -> list[str]:
    if isinstance(raw_args, dict):
        return sorted(str(k) for k in raw_args.keys())
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                return sorted(str(k) for k in parsed.keys())
        except ValueError:
            pass
    return []


class SessionMonitor:
    def __init__(
        self,
        provider,
        session_id,
        *,
        mode: str = "voice",
        allow_pii: bool = False,
        get_user_id: Callable[[], str] | None = None,
        get_turn_correlation_id: Callable[[], str | None] | None = None,
        voice_telemetry: Any | None = None,
    ):
        self.tracer = provider.get_tracer("care-support.level0") if provider else None
        self.session_id = session_id
        self.mode = mode
        self.allow_pii = allow_pii
        self._get_user_id = get_user_id
        self._get_turn_correlation_id = get_turn_correlation_id
        self._voice_telemetry = voice_telemetry
        self.tools = {}
        self.started = time_ns()
        self.usage = []

    def attrs(self) -> dict[str, Any]:
        base: dict[str, Any] = {"langfuse.session.id": self.session_id}
        if self._get_user_id is not None:
            uid = self._get_user_id()
            if uid:
                base["langfuse.user.id"] = uid
        if self._get_turn_correlation_id is not None:
            corr = self._get_turn_correlation_id()
            if corr:
                base["turn.correlation_id"] = corr
                base["langfuse.observation.metadata.turn_id"] = corr
        return base

    def tool_state(self, execution_id, tool, state):
        if self.tracer is None:
            return
        span = self.tools.get(execution_id)
        if span is None:
            span = self.tracer.start_span(
                "external_tool",
                attributes={
                    **self.attrs(),
                    "langfuse.observation.type": "tool",
                    "tool.name": tool,
                    "execution.id": execution_id,
                },
            )
            self.tools[execution_id] = span
        span.set_attribute("tool.state", state)
        span.add_event(state)
        if state == "approved":
            span.set_attribute("approval.obtained", True)
        if state in ("denied", "expired", "cancelled", "succeeded", "failed", "result_unknown"):
            if state in ("denied", "expired", "cancelled"):
                span.set_attribute("approval.obtained", False)
                if state in ("expired", "cancelled"):
                    span.set_status(trace.Status(trace.StatusCode.ERROR, f"Tool approval {state}"))
            elif state in ("failed", "result_unknown"):
                span.set_status(trace.Status(trace.StatusCode.ERROR, f"Tool execution {state}"))
            span.end()
            self.tools.pop(execution_id, None)

    def record_tool_execution(
        self,
        *,
        tool_name: str,
        arguments: Any,
        output: Any,
        is_error: bool,
    ) -> None:
        """Record tool I/O metadata (and content only when allow_pii is True)."""
        if self.tracer is None:
            return
        out_text = str(output or "")
        arg_text = str(arguments or "")
        arg_keys = _extract_arg_keys(arguments)
        attrs: dict[str, Any] = {
            **self.attrs(),
            "langfuse.observation.type": "tool",
            "tool.name": tool_name,
            "tool.arg_keys": ",".join(arg_keys),
            "tool.arg_char_count": len(arg_text),
            "tool.output_char_count": len(out_text),
            "tool.is_error": bool(is_error),
            "content.redacted": not self.allow_pii,
        }
        if self.allow_pii:
            attrs["langfuse.observation.input"] = arg_text[:2000]
            attrs["langfuse.observation.output"] = out_text[:4000]
        with self.tracer.start_as_current_span("tool_execution_summary", attributes=attrs) as span:
            if is_error:
                span.set_attribute("langfuse.observation.level", "ERROR")
                span.set_status(trace.Status(trace.StatusCode.ERROR, f"Tool {tool_name} returned error"))

    def bind(self, session, on_conversation_item=None):
        @session.on("session_usage_updated")
        def usage(ev):
            # Cumulative snapshots replace previous values; never sum them.
            self.usage = [item.model_dump() for item in ev.usage.model_usage]

        @session.on("conversation_item_added")
        def turn(ev):
            self.record_turn(ev.item, "conversation_turn")
            if on_conversation_item is not None:
                on_conversation_item(ev)

        @session.on("error")
        def error(ev):
            if self.tracer:
                err_obj = getattr(ev, "error", None)
                reason, level = classify_llm_termination(error=err_obj)
                with self.tracer.start_as_current_span(
                    "session_error",
                    attributes={
                        **self.attrs(),
                        "error.type": type(err_obj).__name__,
                        "error.termination_reason": reason,
                        "langfuse.observation.level": level,
                    },
                ) as span:
                    span.set_status(trace.Status(trace.StatusCode.ERROR, f"{reason}: {type(err_obj).__name__}"))

    def record_turn(self, item, name):
        if not self.tracer or getattr(item, "type", "") != "message":
            return
        text_content = getattr(item, "text_content", None)
        text = text_content() if callable(text_content) else str(text_content or "")
        attrs: dict[str, Any] = {
            **self.attrs(),
            "turn.id": item.id,
            "turn.role": item.role,
            "turn.state": "interrupted" if item.interrupted else "completed",
            "content.char_count": len(text),
            "content.redacted": not self.allow_pii,
        }
        if self.allow_pii and text:
            if item.role == "user":
                attrs["langfuse.observation.input"] = text[:4000]
            else:
                attrs["langfuse.observation.output"] = text[:4000]
        if item.interrupted and item.role == "assistant":
            attrs["llm.termination.reason"] = "barge_in_cancelled"
            attrs["langfuse.observation.level"] = "WARNING"
        for key, value in (item.metrics or {}).items():
            if isinstance(value, (int, float)):
                attrs[f"turn.metrics.{key}"] = value
        with self.tracer.start_as_current_span(name, attributes=attrs):
            pass

    def finish(self, session, reason):
        for span in self.tools.values():
            span.set_attribute("tool.state", "cancelled")
            span.end()
        self.tools.clear()
        if self.tracer:
            # End-of-session snapshot captures metrics populated after item_added.
            history_items = getattr(getattr(session, "history", None), "items", []) or []
            total_chars = 0
            for item in history_items:
                self.record_turn(item, "conversation_turn_final")
                tc = getattr(item, "text_content", None)
                total_chars += len(tc() if callable(tc) else str(tc or ""))
            summary_attrs: dict[str, Any] = {
                **self.attrs(),
                "session.mode": self.mode,
                "session.end_reason": reason,
                "usage.models": json.dumps(self.usage),
                "context.final_message_count": len(history_items),
                "context.final_total_chars": total_chars,
                "cost.stt": "unavailable",
                "cost.tts": "unavailable",
                "cost.other": "not_instrumented",
            }
            if self._voice_telemetry is not None:
                summary_attrs.update(self._voice_telemetry.summary_attributes())
            with self.tracer.start_as_current_span(
                "session_summary",
                start_time=self.started,
                attributes=summary_attrs,
            ) as span:
                if reason == "error":
                    span.set_status(trace.Status(trace.StatusCode.ERROR))
