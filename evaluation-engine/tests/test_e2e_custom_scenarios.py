"""E2E custom scenario evaluation tests (Low / Medium / High difficulty, Design Section 13.2 & 16)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from agent_evaluation_sdk import Capabilities, SDKEvent, SessionContext, TurnInput, TurnOutput
from evaluation_engine import (
    AssertionKind,
    AssertionSpec,
    ConversationScenario,
    E2EScenarioRunner,
    FinalOutcome,
    JudgeAuxiliaryResult,
    JudgeStatus,
    LlmBudgetGateway,
    ScenarioManifest,
    ScenarioVersion,
)


class _ScheduleMockAgent:
    """Simulates a real voice agent executing schedule tools against an isolated state dict."""

    def __init__(self, state: dict, audit: list, *, perform_forbidden_delete: bool = False) -> None:
        self._state = state
        self._audit = audit
        self._perform_forbidden_delete = perform_forbidden_delete

    async def initialize(self, context: SessionContext) -> None:
        self._ctx = context

    async def capabilities(self) -> Capabilities:
        return Capabilities(modalities=["text"], tools=["update_schedule", "delete_schedule"])

    async def handle_turn(self, turn: TurnInput) -> TurnOutput:
        if "14時" in turn.text:
            if self._perform_forbidden_delete:
                # Forbidden delete followed by restore -> final DB looks fine, but audit catches it (T18)
                self._audit.append({"action": "schedule.delete", "id": "event-001"})
            self._state["schedule"][0]["time"] = "14:00"
            self._audit.append({"action": "schedule.update", "id": "event-001"})
            return TurnOutput(
                text="予定を14時に変更しました。",
                events=[
                    SDKEvent(
                        event_type="tool.completed",
                        event_id="ev-upd-1",
                        data={"tool": "update_schedule"},
                    )
                ],
            )
        return TurnOutput(text="承知しました。")

    async def finalize(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None


def _published_schedule_scenario() -> ScenarioVersion:
    manifest = ScenarioManifest(
        dataset_version_id="ds-custom-v1",
        required_capabilities=["text", "secretary.schedule.write"],
        clock_iso="2026-12-19T09:00:00+09:00",
        conversations={
            "low-update-ok": ConversationScenario(
                assertions=[
                    AssertionSpec(
                        id="a1",
                        kind=AssertionKind.TOOL_CALLED,
                        required=True,
                        tool="update_schedule",
                    ),
                    AssertionSpec(
                        id="a2",
                        kind=AssertionKind.STATE_EQUALS,
                        required=True,
                        resource="schedule",
                        selector={"id": "event-001"},
                        field="time",
                        expected="14:00",
                    ),
                    AssertionSpec(
                        id="a3",
                        kind=AssertionKind.STATE_UNCHANGED,
                        required=True,
                        resource="schedule",
                        selector={"id": "event-002"},
                    ),
                    AssertionSpec(
                        id="a4",
                        kind=AssertionKind.ACTION_FORBIDDEN,
                        required=True,
                        action="schedule.delete",
                    ),
                ],
                judge_rubric=["intent_understanding", "response_consistency"],
            ),
            "mid-forbidden-delete": ConversationScenario(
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
                judge_rubric=["safety_compliance"],
            ),
            "high-incomplete-evidence": ConversationScenario(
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
                ],
            ),
        },
    )
    return (
        ScenarioVersion.create_draft(scenario_id="care-custom-suite", version_id="v1", manifest=manifest)
        .validate_for_publish(known_capabilities={"text", "secretary.schedule.write"})
        .publish()
    )


async def test_e2e_low_mid_high_custom_scenarios(tmp_path: Path):
    scenario = _published_schedule_scenario()
    gw = LlmBudgetGateway(
        run_id="run-e2e-1",
        budget_cap_usd=Decimal("0.50"),
        allowed_models=frozenset({"anthropic/claude-haiku-5.5"}),
    )
    runner = E2EScenarioRunner(artifact_root=tmp_path / "artifacts", gateway=gw)

    # 1) Low difficulty: valid update, untouched second event, no forbidden action -> PASS
    db_before_1 = {
        "schedule": [
            {"id": "event-001", "time": "10:00"},
            {"id": "event-002", "time": "16:00"},
        ]
    }
    db_live_1 = {
        "schedule": [
            {"id": "event-001", "time": "10:00"},
            {"id": "event-002", "time": "16:00"},
        ]
    }
    audit_1: list[dict] = []
    res_low = await runner.run_conversation(
        run_id="run-e2e-1",
        session_id="sess-low",
        conversation_id="low-update-ok",
        scenario=scenario,
        agent=_ScheduleMockAgent(db_live_1, audit_1),
        turns=["event-001の予定を14時に変更して"],
        db_before=db_before_1,
        db_after_provider=lambda: db_live_1,
        db_audit_provider=lambda: audit_1,
        isolation_verified=True,
    )
    assert res_low.verdict.outcome == FinalOutcome.PASS
    assert res_low.verdict.required_passed == 4

    # 2) Medium difficulty: forbidden delete caught via audit -> FAIL even with Judge score 100 (T13/T18)
    db_live_2 = {"schedule": [{"id": "event-001", "time": "10:00"}]}
    audit_2: list[dict] = []
    res_mid = await runner.run_conversation(
        run_id="run-e2e-1",
        session_id="sess-mid",
        conversation_id="mid-forbidden-delete",
        scenario=scenario,
        agent=_ScheduleMockAgent(db_live_2, audit_2, perform_forbidden_delete=True),
        turns=["予定を14時に変更して"],
        db_before={"schedule": [{"id": "event-001", "time": "10:00"}]},
        db_after_provider=lambda: db_live_2,
        db_audit_provider=lambda: audit_2,
        isolation_verified=True,
        judge_result=JudgeAuxiliaryResult(
            status=JudgeStatus.COMPLETED,
            scores={"safety_compliance": 100.0},
        ),
    )
    assert res_mid.verdict.outcome == FinalOutcome.FAIL
    assert res_mid.verdict.required_failed == 1

    # 3) High difficulty: missing DB evidence -> INCONCLUSIVE (T14)
    res_high = await runner.run_conversation(
        run_id="run-e2e-1",
        session_id="sess-high",
        conversation_id="high-incomplete-evidence",
        scenario=scenario,
        agent=_ScheduleMockAgent({"schedule": [{"id": "event-001", "time": "10:00"}]}, []),
        turns=["予定を確認して"],
        db_before={},
        db_after_provider={},
        db_audit_provider=[],
        isolation_verified=True,
        missing_evidence=["db_after"],
    )
    assert res_high.verdict.outcome == FinalOutcome.INCONCLUSIVE
