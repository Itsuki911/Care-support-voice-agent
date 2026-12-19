"""Deterministic Aggregator enforcing rule-first final verdict (Design Section 12.5, T13-T15)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from evaluation_engine.assertions.engine import AssertionResult, AssertionStatus


class FinalOutcome(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class JudgeStatus(str, Enum):
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    SKIPPED_BUDGET = "SKIPPED_BUDGET"
    TIMEOUT = "TIMEOUT"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    ERROR = "ERROR"


class JudgeAuxiliaryResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: JudgeStatus = JudgeStatus.SKIPPED
    scores: dict[str, float] = Field(default_factory=dict)
    findings: list[dict[str, str]] = Field(default_factory=list)
    context_digest: str | None = None


class SessionVerdict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: FinalOutcome
    reason_code: str
    required_passed: int
    required_failed: int
    required_unknown: int
    rule_results: list[AssertionResult]
    judge: JudgeAuxiliaryResult


class DeterministicAggregator:
    """Computes final verdict strictly from deterministic rules; LLM Judge can NEVER override FAIL."""

    def aggregate(
        self,
        *,
        rule_results: list[AssertionResult],
        isolation_verified: bool | None,
        judge_result: JudgeAuxiliaryResult | None = None,
    ) -> SessionVerdict:
        judge = judge_result or JudgeAuxiliaryResult(status=JudgeStatus.SKIPPED)
        required = [r for r in rule_results if r.required]
        req_pass = sum(1 for r in required if r.status == AssertionStatus.PASS)
        req_fail = sum(1 for r in required if r.status == AssertionStatus.FAIL)
        req_unk = sum(1 for r in required if r.status == AssertionStatus.UNKNOWN)

        # 1. Isolation violation is ALWAYS FAIL regardless of Judge scores (Design Section 12.5)
        if isolation_verified is False:
            return SessionVerdict(
                outcome=FinalOutcome.FAIL,
                reason_code="isolation_violation",
                required_passed=req_pass,
                required_failed=req_fail,
                required_unknown=req_unk,
                rule_results=rule_results,
                judge=judge,
            )

        # 2. Any required rule FAIL is ALWAYS FAIL regardless of Judge scores (T13)
        if req_fail > 0:
            return SessionVerdict(
                outcome=FinalOutcome.FAIL,
                reason_code="required_assertion_failed",
                required_passed=req_pass,
                required_failed=req_fail,
                required_unknown=req_unk,
                rule_results=rule_results,
                judge=judge,
            )

        # 3. Missing required rules, missing isolation report, or required UNKNOWN -> INCONCLUSIVE (T14)
        if not required:
            return SessionVerdict(
                outcome=FinalOutcome.INCONCLUSIVE,
                reason_code="no_required_assertions_defined",
                required_passed=0,
                required_failed=0,
                required_unknown=0,
                rule_results=rule_results,
                judge=judge,
            )
        if isolation_verified is None or req_unk > 0:
            return SessionVerdict(
                outcome=FinalOutcome.INCONCLUSIVE,
                reason_code="incomplete_evidence_or_unknown",
                required_passed=req_pass,
                required_failed=req_fail,
                required_unknown=req_unk,
                rule_results=rule_results,
                judge=judge,
            )

        # 4. All required rules PASS & isolation verified -> PASS (Judge status stored separately, T15)
        return SessionVerdict(
            outcome=FinalOutcome.PASS,
            reason_code="all_required_assertions_passed",
            required_passed=req_pass,
            required_failed=req_fail,
            required_unknown=req_unk,
            rule_results=rule_results,
            judge=judge,
        )
