"""Deterministic Judge Context Builder without LLM calls (Design Section 12.3)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from evaluation_engine.assertions.engine import AssertionResult, AssertionStatus
from evaluation_engine.collectors.artifacts import SessionArtifactBundle, redact_secrets


class JudgeContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    context_version: int = 1
    scenario_objective: str
    rubric_version: str
    rule_results: list[dict[str, Any]]
    response_excerpt: str
    judge_tasks: list[str]
    complete_for_judge_tasks: bool
    omitted_count: int = Field(ge=0)
    context_digest: str


class JudgeContextBuilder:
    """Extracts, prioritizes, redacts, and bounds evidence for optional LLM-as-a-Judge."""

    def build(
        self,
        *,
        objective: str,
        rubric_version: str,
        judge_tasks: list[str],
        rule_results: list[AssertionResult],
        bundle: SessionArtifactBundle,
        max_chars: int = 4000,
    ) -> JudgeContext:
        # Prioritize required FAIL / UNKNOWN first (Design Section 12.3)
        def _priority(r: AssertionResult) -> tuple[int, int]:
            if r.required and r.status in (AssertionStatus.FAIL, AssertionStatus.UNKNOWN):
                return (0, 0)
            if r.status in (AssertionStatus.FAIL, AssertionStatus.UNKNOWN):
                return (1, 0)
            return (2, 0)

        ordered = sorted(rule_results, key=_priority)
        packed_rules: list[dict[str, Any]] = []
        omitted = 0
        budget = max_chars - min(600, len(bundle.final_response))
        used = 0
        complete = True

        for r in ordered:
            item = redact_secrets(r.model_dump(mode="json"))
            encoded_len = len(json.dumps(item, ensure_ascii=False))
            if used + encoded_len > budget:
                omitted += 1
                if r.required and r.status in (AssertionStatus.FAIL, AssertionStatus.UNKNOWN):
                    complete = False
                continue
            packed_rules.append(item)
            used += encoded_len

        response_excerpt = str(redact_secrets(bundle.final_response))[:600]
        payload = {
            "scenario_objective": objective,
            "rubric_version": rubric_version,
            "rule_results": packed_rules,
            "response_excerpt": response_excerpt,
            "judge_tasks": list(judge_tasks),
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()

        return JudgeContext(
            scenario_objective=objective,
            rubric_version=rubric_version,
            rule_results=packed_rules,
            response_excerpt=response_excerpt,
            judge_tasks=list(judge_tasks),
            complete_for_judge_tasks=complete,
            omitted_count=omitted,
            context_digest=digest,
        )
