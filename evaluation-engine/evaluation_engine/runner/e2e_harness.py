"""End-to-end Scenario Runner connecting evaluation-sdk (JSONL v1) with evaluation-engine."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_evaluation_sdk import (
    EvaluationAgent,
    JsonlMessage,
    JsonlWorkerRunner,
    MessageType,
    decode_jsonl_line,
    encode_jsonl_line,
)
from evaluation_engine.aggregator.verdict import (
    DeterministicAggregator,
    JudgeAuxiliaryResult,
    SessionVerdict,
)
from evaluation_engine.assertions.engine import AssertionEngine
from evaluation_engine.collectors.artifacts import (
    ArtifactManifest,
    ArtifactStore,
    SessionArtifactBundle,
)
from evaluation_engine.gateway.budget_gateway import LlmBudgetGateway
from evaluation_engine.judge_context.builder import JudgeContext, JudgeContextBuilder
from evaluation_engine.scenarios.models import ScenarioStatus, ScenarioVersion


@dataclass(frozen=True)
class E2ERunResult:
    verdict: SessionVerdict
    manifest: ArtifactManifest
    judge_context: JudgeContext
    responses: list[str]


class E2EScenarioRunner:
    """Runs one conversation scenario through JSONL SDK -> Artifacts -> Assertions -> Aggregator."""

    def __init__(
        self,
        *,
        artifact_root: Path,
        gateway: LlmBudgetGateway,
    ) -> None:
        self._store = ArtifactStore(artifact_root)
        self._gateway = gateway
        self._assertions = AssertionEngine()
        self._ctx_builder = JudgeContextBuilder()
        self._aggregator = DeterministicAggregator()

    async def run_conversation(
        self,
        *,
        run_id: str,
        session_id: str,
        conversation_id: str,
        scenario: ScenarioVersion,
        agent: EvaluationAgent,
        turns: list[str],
        db_before: dict[str, Any],
        db_after_provider: Any,
        db_audit_provider: Any,
        approvals_provider: Any | None = None,
        isolation_verified: bool | None = True,
        missing_evidence: list[str] | None = None,
        judge_result: JudgeAuxiliaryResult | None = None,
    ) -> E2ERunResult:
        if scenario.status != ScenarioStatus.PUBLISHED:
            raise ValueError("E2EScenarioRunner requires a PUBLISHED ScenarioVersion")
        conv_spec = scenario.manifest.conversations.get(conversation_id)
        if conv_spec is None:
            raise KeyError(f"Conversation {conversation_id!r} not defined in scenario")

        self._gateway.issue_session_token(session_id)
        runner = JsonlWorkerRunner(agent, session_id=session_id)
        events: list[dict[str, Any]] = []
        responses: list[str] = []

        try:
            init_line = encode_jsonl_line(
                JsonlMessage(
                    type=MessageType.INITIALIZE,
                    request_id="req-init",
                    session_id=session_id,
                    payload={
                        "run_id": run_id,
                        "config_ref": scenario.digest,
                        "environment_ref": scenario.manifest.environment_profile,
                        "clock_iso": scenario.manifest.clock_iso,
                    },
                )
            )
            for out_line in await runner.process_line(init_line):
                msg = decode_jsonl_line(out_line, expected_session_id=session_id)
                events.append({"type": msg.type.value, **msg.payload})

            for idx, text in enumerate(turns):
                turn_line = encode_jsonl_line(
                    JsonlMessage(
                        type=MessageType.TURN,
                        request_id=f"req-turn-{idx}",
                        session_id=session_id,
                        payload={"turn_id": f"t{idx}", "text": text},
                    )
                )
                for out_line in await runner.process_line(turn_line):
                    msg = decode_jsonl_line(out_line, expected_session_id=session_id)
                    if msg.type == MessageType.RESPONSE:
                        responses.append(str(msg.payload.get("text") or ""))
                    else:
                        events.append({"type": msg.type.value, **msg.payload})

            shut_line = encode_jsonl_line(
                JsonlMessage(
                    type=MessageType.SHUTDOWN,
                    request_id="req-shutdown",
                    session_id=session_id,
                )
            )
            for out_line in await runner.process_line(shut_line):
                msg = decode_jsonl_line(out_line, expected_session_id=session_id)
                events.append({"type": msg.type.value, **msg.payload})
        finally:
            self._gateway.revoke_session_token(session_id)

        db_after = db_after_provider() if callable(db_after_provider) else dict(db_after_provider)
        db_audit = db_audit_provider() if callable(db_audit_provider) else list(db_audit_provider)
        approvals = (
            approvals_provider()
            if callable(approvals_provider)
            else list(approvals_provider or [])
        )

        bundle = SessionArtifactBundle(
            run_id=run_id,
            session_id=session_id,
            conversation_id=conversation_id,
            final_response=responses[-1] if responses else "",
            events=events,
            db_before=db_before,
            db_after=db_after,
            db_audit_actions=db_audit,
            approvals=approvals,
            usage={k: str(v) for k, v in self._gateway.totals().items()},
            isolation_verified=isolation_verified,
            missing_evidence=list(missing_evidence or []),
        )
        manifest = self._store.save_bundle(bundle)
        assert self._store.verify_manifest(run_id=run_id, session_id=session_id)

        all_assertions = list(scenario.manifest.default_assertions) + list(conv_spec.assertions)
        rule_results = self._assertions.evaluate(all_assertions, bundle)
        judge_ctx = self._ctx_builder.build(
            objective=f"scenario:{scenario.scenario_id}/{conversation_id}",
            rubric_version="v1",
            judge_tasks=list(conv_spec.judge_rubric),
            rule_results=rule_results,
            bundle=bundle,
        )
        verdict = self._aggregator.aggregate(
            rule_results=rule_results,
            isolation_verified=isolation_verified,
            judge_result=judge_result,
        )
        return E2ERunResult(
            verdict=verdict,
            manifest=manifest,
            judge_context=judge_ctx,
            responses=responses,
        )
