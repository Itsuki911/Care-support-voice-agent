"""Hierarchical Execution Guard and rule-based loop detector (Design Section 8)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class GuardDecision(str, Enum):
    ALLOW = "ALLOW"
    WARN = "WARN"
    PAUSE = "PAUSE"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    STOP = "STOP"


class GuardVerdict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: GuardDecision
    reason_code: str
    fingerprint: str
    hard_limit: bool = False
    session_steps: int = Field(ge=0)
    turn_steps: int = Field(ge=0)
    task_steps: int = Field(ge=0)
    repeat_count: int = Field(ge=0)


@dataclass
class GuardLimits:
    max_session_seconds: float = 7200.0
    max_session_steps: int = 200
    max_turn_steps: int = 30
    max_task_steps: int = 20
    max_repeat_same_call: int = 3
    max_alternating_cycles: int = 2
    history_window: int = 12
    allowed_transient_retries: int = 1


def fingerprint_tool_call(tool_name: str, arguments: dict[str, Any] | None = None) -> str:
    """Create a deterministic fingerprint from tool name + canonicalized arguments."""
    canonical = json.dumps(
        {"tool": tool_name.strip(), "args": arguments or {}},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


class ExecutionGuard:
    """Enforces session/turn/task limits and detects identical/alternating tool loops."""

    def __init__(
        self,
        limits: GuardLimits | None = None,
        *,
        approval_required_tools: frozenset[str] = frozenset(),
        clock: callable = time.monotonic,
    ) -> None:
        self._limits = limits or GuardLimits()
        self._approval_required_tools = set(approval_required_tools)
        self._clock = clock
        self._started_at: float = self._clock()
        self._session_steps: int = 0
        self._turn_steps: dict[str, int] = {}
        self._task_steps: dict[str, int] = {}
        # Store (fingerprint, made_progress)
        self._history: deque[tuple[str, bool]] = deque(maxlen=self._limits.history_window)
        self._retry_counts: dict[str, int] = {}

    def reset_clock(self) -> None:
        """Reset monotonic start time (e.g. after worker recovery re-evaluation)."""
        self._started_at = self._clock()

    def check_tool_call(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        turn_id: str = "default",
        task_id: str = "default",
        is_retry_after_transient_error: bool = False,
        made_progress: bool = False,
        budget_exhausted: bool = False,
    ) -> GuardVerdict:
        fp = fingerprint_tool_call(tool_name, arguments)
        elapsed = self._clock() - self._started_at
        turn_n = self._turn_steps.get(turn_id, 0)
        task_n = self._task_steps.get(task_id, 0)

        # 1. Hard limits (cannot be bypassed even by human approval per Design Section 8)
        if elapsed >= self._limits.max_session_seconds:
            return GuardVerdict(
                decision=GuardDecision.STOP,
                reason_code="session_timeout",
                fingerprint=fp,
                hard_limit=True,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=0,
            )
        if budget_exhausted:
            return GuardVerdict(
                decision=GuardDecision.STOP,
                reason_code="budget_exhausted",
                fingerprint=fp,
                hard_limit=True,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=0,
            )
        if self._session_steps >= self._limits.max_session_steps:
            return GuardVerdict(
                decision=GuardDecision.STOP,
                reason_code="session_step_limit",
                fingerprint=fp,
                hard_limit=True,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=0,
            )
        if turn_n >= self._limits.max_turn_steps:
            return GuardVerdict(
                decision=GuardDecision.STOP,
                reason_code="turn_step_limit",
                fingerprint=fp,
                hard_limit=True,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=0,
            )
        if task_n >= self._limits.max_task_steps:
            return GuardVerdict(
                decision=GuardDecision.PAUSE,
                reason_code="task_step_limit",
                fingerprint=fp,
                hard_limit=True,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=0,
            )

        # 2. Repeat & alternating loop detection (distinguishing legitimate retries)
        non_progress_repeats = sum(
            1 for hist_fp, prog in self._history if hist_fp == fp and not prog
        )
        if is_retry_after_transient_error:
            retries_used = self._retry_counts.get(fp, 0)
            if retries_used < self._limits.allowed_transient_retries:
                self._retry_counts[fp] = retries_used + 1
                self._record_step(fp, turn_id, task_id, made_progress=True)
                return GuardVerdict(
                    decision=GuardDecision.WARN,
                    reason_code="legitimate_transient_retry",
                    fingerprint=fp,
                    hard_limit=False,
                    session_steps=self._session_steps,
                    turn_steps=self._turn_steps[turn_id],
                    task_steps=self._task_steps[task_id],
                    repeat_count=non_progress_repeats + 1,
                )

        if non_progress_repeats >= self._limits.max_repeat_same_call:
            return GuardVerdict(
                decision=GuardDecision.STOP,
                reason_code="identical_loop_detected",
                fingerprint=fp,
                hard_limit=False,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=non_progress_repeats + 1,
            )

        if self._detect_alternating_loop(fp):
            return GuardVerdict(
                decision=GuardDecision.PAUSE,
                reason_code="alternating_loop_detected",
                fingerprint=fp,
                hard_limit=False,
                session_steps=self._session_steps,
                turn_steps=turn_n,
                task_steps=task_n,
                repeat_count=non_progress_repeats + 1,
            )

        # 3. Approval gate for sensitive external tools
        if tool_name in self._approval_required_tools:
            self._record_step(fp, turn_id, task_id, made_progress=made_progress)
            return GuardVerdict(
                decision=GuardDecision.REQUIRE_APPROVAL,
                reason_code="approval_required_tool",
                fingerprint=fp,
                hard_limit=False,
                session_steps=self._session_steps,
                turn_steps=self._turn_steps[turn_id],
                task_steps=self._task_steps[task_id],
                repeat_count=non_progress_repeats + 1,
            )

        # 4. Allowed (emit WARN when approaching repeat threshold)
        self._record_step(fp, turn_id, task_id, made_progress=made_progress)
        if non_progress_repeats + 1 == self._limits.max_repeat_same_call:
            return GuardVerdict(
                decision=GuardDecision.WARN,
                reason_code="repeat_threshold_approaching",
                fingerprint=fp,
                hard_limit=False,
                session_steps=self._session_steps,
                turn_steps=self._turn_steps[turn_id],
                task_steps=self._task_steps[task_id],
                repeat_count=non_progress_repeats + 1,
            )

        return GuardVerdict(
            decision=GuardDecision.ALLOW,
            reason_code="ok",
            fingerprint=fp,
            hard_limit=False,
            session_steps=self._session_steps,
            turn_steps=self._turn_steps[turn_id],
            task_steps=self._task_steps[task_id],
            repeat_count=non_progress_repeats + 1,
        )

    def _record_step(self, fp: str, turn_id: str, task_id: str, *, made_progress: bool) -> None:
        self._session_steps += 1
        self._turn_steps[turn_id] = self._turn_steps.get(turn_id, 0) + 1
        self._task_steps[task_id] = self._task_steps.get(task_id, 0) + 1
        self._history.append((fp, made_progress))

    def _detect_alternating_loop(self, next_fp: str) -> bool:
        """Detect A -> B -> A -> B ... without progress."""
        needed = self._limits.max_alternating_cycles * 2 - 1
        if len(self._history) < needed:
            return False
        tail = list(self._history)[-needed:]
        if any(prog for _, prog in tail):
            return False
        seq = [fp for fp, _ in tail] + [next_fp]
        a, b = seq[0], seq[1]
        if a == b:
            return False
        return all(seq[i] == (a if i % 2 == 0 else b) for i in range(len(seq)))
