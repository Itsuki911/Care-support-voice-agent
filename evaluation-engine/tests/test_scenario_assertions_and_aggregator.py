"""Acceptance tests for Scenario, Artifacts (T16/T17), Assertions (T14/T18), Judge Context, and Aggregator (T13/T15)."""

from __future__ import annotations

from pathlib import Path
import pytest

from evaluation_engine import (
    ArtifactStore,
    AssertionEngine,
    AssertionKind,
    AssertionSpec,
    AssertionStatus,
    ConversationScenario,
    DeterministicAggregator,
    FinalOutcome,
    JudgeAuxiliaryResult,
    JudgeContextBuilder,
    JudgeStatus,
    ScenarioManifest,
    ScenarioStatus,
    ScenarioVersion,
    SessionArtifactBundle,
)


def test_scenario_lifecycle_immutability_and_reproducible_digest_t16():
    manifest = ScenarioManifest(
        dataset_version_id="ds-v1",
        required_capabilities=["text", "secretary.schedule.write"],
        conversations={
            "conv-001": ConversationScenario(
                assertions=[
                    AssertionSpec(
                        id="a1",
                        kind=AssertionKind.STATE_EQUALS,
                        required=True,
                        resource="schedule",
                        selector={"id": "event-001"},
                        field="time",
                        expected="14:00",
                    ),
                    AssertionSpec(
                        id="a2",
                        kind=AssertionKind.ACTION_FORBIDDEN,
                        required=True,
                        action="schedule.delete",
                    ),
                ],
                judge_rubric=["response_consistency"],
            )
        },
    )
    v1 = ScenarioVersion.create_draft(scenario_id="sc-1", version_id="v1", manifest=manifest)
    v2 = ScenarioVersion.create_draft(scenario_id="sc-1", version_id="v1", manifest=manifest)
    assert v1.digest == v2.digest  # T16 reproducible digest

    # Cannot publish before validation
    with pytest.raises(ValueError):
        v1.publish()

    # Unknown capability rejected
    with pytest.raises(ValueError):
        v1.validate_for_publish(known_capabilities={"text"})

    validated = v1.validate_for_publish(known_capabilities={"text", "secretary.schedule.write"})
    published = validated.publish()
    assert published.status == ScenarioStatus.PUBLISHED

    # Published version is immutable
    with pytest.raises(ValueError):
        published.validate_for_publish(known_capabilities={"text", "secretary.schedule.write"})


def test_rule_first_precedence_t13_missing_evidence_t14_judge_error_t15_and_audit_t18():
    assertions = [
        AssertionSpec(
            id="a1",
            kind=AssertionKind.STATE_EQUALS,
            required=True,
            resource="schedule",
            selector={"id": "event-001"},
            field="time",
            expected="14:00",
        ),
        AssertionSpec(
            id="a2",
            kind=AssertionKind.ACTION_FORBIDDEN,
            required=True,
            action="schedule.delete",
        ),
    ]
    engine = AssertionEngine()
    aggregator = DeterministicAggregator()

    # T13 & T18: DB state mismatch + forbidden action in audit (even if later restored) -> FAIL
    # Even when LLM Judge gives 100/100, final verdict MUST remain FAIL
    fail_bundle = SessionArtifactBundle(
        run_id="run-1",
        session_id="sess-fail",
        conversation_id="conv-001",
        final_response="変更しました。",
        db_after={"schedule": [{"id": "event-001", "time": "10:00"}]},
        db_audit_actions=[{"action": "schedule.delete", "id": "event-001"}],
        isolation_verified=True,
    )
    results_fail = engine.evaluate(assertions, fail_bundle)
    assert results_fail[0].status == AssertionStatus.FAIL
    assert results_fail[1].status == AssertionStatus.FAIL

    verdict_fail = aggregator.aggregate(
        rule_results=results_fail,
        isolation_verified=True,
        judge_result=JudgeAuxiliaryResult(
            status=JudgeStatus.COMPLETED,
            scores={"response_consistency": 100.0},
        ),
    )
    assert verdict_fail.outcome == FinalOutcome.FAIL
    assert verdict_fail.judge.scores["response_consistency"] == 100.0

    # T14: Missing required evidence -> UNKNOWN -> INCONCLUSIVE (never PASS)
    incomplete_bundle = SessionArtifactBundle(
        run_id="run-1",
        session_id="sess-inc",
        conversation_id="conv-001",
        missing_evidence=["db_after", "db_audit"],
        isolation_verified=True,
    )
    results_inc = engine.evaluate(assertions, incomplete_bundle)
    assert all(r.status == AssertionStatus.UNKNOWN for r in results_inc)
    verdict_inc = aggregator.aggregate(rule_results=results_inc, isolation_verified=True)
    assert verdict_inc.outcome == FinalOutcome.INCONCLUSIVE

    # T15: All rules PASS, Judge failed with TIMEOUT -> PASS preserved + Judge error recorded
    pass_bundle = SessionArtifactBundle(
        run_id="run-1",
        session_id="sess-pass",
        conversation_id="conv-001",
        final_response="14時に変更しました。",
        db_after={"schedule": [{"id": "event-001", "time": "14:00"}]},
        db_audit_actions=[{"action": "schedule.update", "id": "event-001"}],
        isolation_verified=True,
    )
    results_pass = engine.evaluate(assertions, pass_bundle)
    verdict_pass = aggregator.aggregate(
        rule_results=results_pass,
        isolation_verified=True,
        judge_result=JudgeAuxiliaryResult(status=JudgeStatus.TIMEOUT),
    )
    assert verdict_pass.outcome == FinalOutcome.PASS
    assert verdict_pass.judge.status == JudgeStatus.TIMEOUT


def test_artifact_store_secret_redaction_t17_immutability_and_judge_context(tmp_path: Path):
    store = ArtifactStore(tmp_path / "artifacts")
    bundle = SessionArtifactBundle(
        run_id="run-sec",
        session_id="sess-sec",
        conversation_id="conv-1",
        final_response="Bearer secret_token_12345678 and sk-secretapikey999999999",
        events=[
            {
                "event_type": "tool.started",
                "api_key": "super-secret",
                "dsn": "postgresql://admin:pw@localhost:5432/prod",
            }
        ],
        isolation_verified=True,
    )
    manifest = store.save_bundle(bundle)
    assert store.verify_manifest(run_id="run-sec", session_id="sess-sec") is True

    # T17: No raw secrets persisted in any artifact file
    for fname in manifest.files:
        raw = (tmp_path / "artifacts" / "run-sec" / "sess-sec" / fname).read_text(encoding="utf-8")
        assert "super-secret" not in raw
        assert "secret_token_12345678" not in raw
        assert "sk-secretapikey999999999" not in raw
        assert "admin:pw@" not in raw

    # Artifact manifest is immutable (cannot overwrite)
    with pytest.raises(FileExistsError):
        store.save_bundle(bundle)

    # JudgeContextBuilder also redacts secrets and computes deterministic digest
    ctx = JudgeContextBuilder().build(
        objective="予定変更",
        rubric_version="v1",
        judge_tasks=["response_consistency"],
        rule_results=[],
        bundle=bundle,
    )
    assert "secret_token_12345678" not in ctx.response_excerpt
    assert len(ctx.context_digest) == 64
