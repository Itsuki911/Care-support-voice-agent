"""Unit tests for ExecutionGuard limits, identical/alternating loops, and retries."""

from __future__ import annotations

from conversation_controller import (
    ExecutionGuard,
    GuardDecision,
    GuardLimits,
    fingerprint_tool_call,
)


def test_fingerprint_is_canonical_across_key_order():
    fp1 = fingerprint_tool_call("update_schedule", {"id": "e1", "time": "14:00"})
    fp2 = fingerprint_tool_call("update_schedule", {"time": "14:00", "id": "e1"})
    assert fp1 == fp2


def test_identical_loop_detection_and_transient_retry_allowance():
    guard = ExecutionGuard(
        GuardLimits(max_repeat_same_call=3, allowed_transient_retries=1)
    )
    # 1st call -> ALLOW
    v1 = guard.check_tool_call(tool_name="search_email", arguments={"q": "schedule"})
    assert v1.decision == GuardDecision.ALLOW

    # Legitimate transient retry does not count toward non-progress loop
    v_retry = guard.check_tool_call(
        tool_name="search_email",
        arguments={"q": "schedule"},
        is_retry_after_transient_error=True,
    )
    assert v_retry.decision == GuardDecision.WARN
    assert v_retry.reason_code == "legitimate_transient_retry"

    # 2nd non-progress repeat -> ALLOW
    v2 = guard.check_tool_call(tool_name="search_email", arguments={"q": "schedule"})
    assert v2.decision == GuardDecision.ALLOW

    # 3rd non-progress repeat -> WARN (approaching threshold)
    v3 = guard.check_tool_call(tool_name="search_email", arguments={"q": "schedule"})
    assert v3.decision == GuardDecision.WARN

    # 4th non-progress repeat -> STOP
    v4 = guard.check_tool_call(tool_name="search_email", arguments={"q": "schedule"})
    assert v4.decision == GuardDecision.STOP
    assert v4.reason_code == "identical_loop_detected"


def test_alternating_loop_and_approval_gate():
    guard = ExecutionGuard(
        GuardLimits(max_alternating_cycles=2),
        approval_required_tools=frozenset({"send_email"}),
    )
    assert guard.check_tool_call(tool_name="tool_a", arguments={"x": 1}).decision == GuardDecision.ALLOW
    assert guard.check_tool_call(tool_name="tool_b", arguments={"x": 2}).decision == GuardDecision.ALLOW
    assert guard.check_tool_call(tool_name="tool_a", arguments={"x": 1}).decision == GuardDecision.ALLOW
    # A -> B -> A -> B triggers PAUSE
    v_alt = guard.check_tool_call(tool_name="tool_b", arguments={"x": 2})
    assert v_alt.decision == GuardDecision.PAUSE
    assert v_alt.reason_code == "alternating_loop_detected"

    # Sensitive tool requires approval
    v_app = guard.check_tool_call(tool_name="send_email", arguments={"to": "a@example.com"})
    assert v_app.decision == GuardDecision.REQUIRE_APPROVAL


def test_hard_limits_timeout_budget_and_turn_steps():
    now = [100.0]
    guard = ExecutionGuard(
        GuardLimits(max_session_seconds=60.0, max_turn_steps=2),
        clock=lambda: now[0],
    )
    assert guard.check_tool_call(tool_name="t1", turn_id="turn-1").decision == GuardDecision.ALLOW
    assert guard.check_tool_call(tool_name="t2", turn_id="turn-1").decision == GuardDecision.ALLOW

    # Turn step limit -> hard STOP
    v_turn = guard.check_tool_call(tool_name="t3", turn_id="turn-1")
    assert v_turn.decision == GuardDecision.STOP
    assert v_turn.hard_limit is True
    assert v_turn.reason_code == "turn_step_limit"

    # Budget exhausted -> hard STOP
    v_budget = guard.check_tool_call(tool_name="t1", turn_id="turn-2", budget_exhausted=True)
    assert v_budget.decision == GuardDecision.STOP
    assert v_budget.hard_limit is True
    assert v_budget.reason_code == "budget_exhausted"

    # Session timeout -> hard STOP
    now[0] = 165.0
    v_time = guard.check_tool_call(tool_name="t1", turn_id="turn-2")
    assert v_time.decision == GuardDecision.STOP
    assert v_time.hard_limit is True
    assert v_time.reason_code == "session_timeout"
