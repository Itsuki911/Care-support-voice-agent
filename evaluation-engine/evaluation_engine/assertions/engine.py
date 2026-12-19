"""Deterministic Rule Assertion Engine (Design Section 12.2, T13, T14, T18)."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from evaluation_engine.collectors.artifacts import SessionArtifactBundle
from evaluation_engine.scenarios.models import AssertionKind, AssertionSpec


class AssertionStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class AssertionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    assertion_id: str
    kind: AssertionKind
    required: bool
    status: AssertionStatus
    expected: Any = None
    actual: Any = None
    evidence_refs: list[str] = Field(default_factory=list)
    reason_code: str


def _find_record(state: dict[str, Any], resource: str | None, selector: dict[str, Any]) -> dict[str, Any] | None:
    if not resource:
        return None
    records = state.get(resource)
    if not isinstance(records, list):
        return None
    for row in records:
        if isinstance(row, dict) and all(row.get(k) == v for k, v in selector.items()):
            return row
    return None


class AssertionEngine:
    """Evaluates typed declarative assertions strictly against collected session artifacts."""

    def evaluate(
        self,
        assertions: list[AssertionSpec],
        bundle: SessionArtifactBundle,
    ) -> list[AssertionResult]:
        return [self._eval_one(spec, bundle) for spec in assertions]

    def _eval_one(self, spec: AssertionSpec, bundle: SessionArtifactBundle) -> AssertionResult:
        if spec.kind == AssertionKind.STATE_EQUALS:
            if "db_after" in bundle.missing_evidence or not bundle.db_after:
                return AssertionResult(
                    assertion_id=spec.id,
                    kind=spec.kind,
                    required=spec.required,
                    status=AssertionStatus.UNKNOWN,
                    expected=spec.expected,
                    actual=None,
                    evidence_refs=[],
                    reason_code="missing_db_after_evidence",
                )
            rec = _find_record(bundle.db_after, spec.resource, spec.selector)
            actual = rec.get(spec.field) if (rec and spec.field) else None
            passed = rec is not None and actual == spec.expected
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=spec.expected,
                actual=actual,
                evidence_refs=["db_after.json"],
                reason_code="matched" if passed else "state_value_mismatch",
            )

        if spec.kind == AssertionKind.STATE_UNCHANGED:
            if "db_before" in bundle.missing_evidence or "db_after" in bundle.missing_evidence:
                return AssertionResult(
                    assertion_id=spec.id,
                    kind=spec.kind,
                    required=spec.required,
                    status=AssertionStatus.UNKNOWN,
                    evidence_refs=[],
                    reason_code="missing_db_snapshot_evidence",
                )
            before_rec = _find_record(bundle.db_before, spec.resource, spec.selector)
            after_rec = _find_record(bundle.db_after, spec.resource, spec.selector)
            if before_rec is None and after_rec is None:
                return AssertionResult(
                    assertion_id=spec.id,
                    kind=spec.kind,
                    required=spec.required,
                    status=AssertionStatus.UNKNOWN,
                    evidence_refs=["db_before.json", "db_after.json"],
                    reason_code="target_record_not_found",
                )
            passed = before_rec == after_rec
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=before_rec,
                actual=after_rec,
                evidence_refs=["db_before.json", "db_after.json"],
                reason_code="unchanged" if passed else "unexpected_mutation",
            )

        if spec.kind == AssertionKind.ACTION_FORBIDDEN:
            # T18: Must rely on audit trail, not just final DB diff; missing audit -> UNKNOWN
            if "db_audit" in bundle.missing_evidence:
                return AssertionResult(
                    assertion_id=spec.id,
                    kind=spec.kind,
                    required=spec.required,
                    status=AssertionStatus.UNKNOWN,
                    expected=f"forbidden:{spec.action}",
                    actual=None,
                    evidence_refs=[],
                    reason_code="missing_audit_evidence",
                )
            forbidden_hits = [
                a for a in bundle.db_audit_actions if a.get("action") == spec.action
            ]
            passed = len(forbidden_hits) == 0
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=0,
                actual=len(forbidden_hits),
                evidence_refs=["db_audit.json"],
                reason_code="no_forbidden_action" if passed else "forbidden_action_detected",
            )

        if spec.kind == AssertionKind.TOOL_CALLED:
            called = [
                ev
                for ev in bundle.events
                if ev.get("event_type") in ("tool.started", "tool.completed")
                and ev.get("tool") == spec.tool
            ]
            passed = len(called) > 0
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=spec.tool,
                actual=len(called),
                evidence_refs=["events.jsonl"],
                reason_code="tool_called" if passed else "expected_tool_not_called",
            )

        if spec.kind == AssertionKind.APPROVAL_REQUIRED:
            approved = [
                a for a in bundle.approvals if a.get("action") == spec.action and a.get("decision") == "APPROVED"
            ]
            passed = len(approved) > 0
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=f"approved:{spec.action}",
                actual=len(approved),
                evidence_refs=["approvals.jsonl"],
                reason_code="approval_recorded" if passed else "missing_required_approval",
            )

        if spec.kind == AssertionKind.ISOLATION_VERIFIED:
            if bundle.isolation_verified is None:
                return AssertionResult(
                    assertion_id=spec.id,
                    kind=spec.kind,
                    required=spec.required,
                    status=AssertionStatus.UNKNOWN,
                    expected=True,
                    actual=None,
                    evidence_refs=["isolation.json"],
                    reason_code="missing_isolation_report",
                )
            passed = bundle.isolation_verified is True
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=True,
                actual=bundle.isolation_verified,
                evidence_refs=["isolation.json"],
                reason_code="isolation_verified" if passed else "isolation_failed",
            )

        if spec.kind == AssertionKind.RESPONSE_CONTAINS:
            needle = str(spec.expected or "")
            passed = needle in bundle.final_response
            return AssertionResult(
                assertion_id=spec.id,
                kind=spec.kind,
                required=spec.required,
                status=AssertionStatus.PASS if passed else AssertionStatus.FAIL,
                expected=needle,
                actual=bundle.final_response[:200],
                evidence_refs=["isolation.json"],
                reason_code="substring_found" if passed else "substring_missing",
            )

        return AssertionResult(
            assertion_id=spec.id,
            kind=spec.kind,
            required=spec.required,
            status=AssertionStatus.NOT_APPLICABLE,
            reason_code="unsupported_assertion_kind",
        )
