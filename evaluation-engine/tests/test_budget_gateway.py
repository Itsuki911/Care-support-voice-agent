"""Acceptance tests for LlmBudgetGateway (Design Section 11 & T10)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import pytest

from evaluation_engine import (
    LlmBudgetGateway,
    ModelNotAllowedError,
    RunBudgetExceededError,
    RunStoppedError,
    UnauthorizedSessionError,
)


async def test_gateway_parallel_budget_race_t10_allowlist_stop_and_unconfirmed():
    gw = LlmBudgetGateway(
        run_id="run-t10",
        budget_cap_usd=Decimal("0.05"),
        allowed_models=frozenset({"anthropic/claude-haiku-5.5"}),
    )
    tok = gw.issue_session_token("sess-1")

    # 1) Unauthorized token and disallowed model rejected
    with pytest.raises(UnauthorizedSessionError):
        await gw.reserve_call(
            session_id="sess-1",
            session_token="sbx_invalid",
            request_id="r-bad-auth",
            model="anthropic/claude-haiku-5.5",
            estimated_max_usd=Decimal("0.01"),
        )
    with pytest.raises(ModelNotAllowedError):
        await gw.reserve_call(
            session_id="sess-1",
            session_token=tok,
            request_id="r-bad-model",
            model="openai/unapproved-model",
            estimated_max_usd=Decimal("0.01"),
        )

    # 2) T10: 5 parallel reservations of $0.02 against $0.05 cap -> at most 2 succeed ($0.04 <= $0.05)
    async def _try(i: int) -> bool:
        try:
            await gw.reserve_call(
                session_id="sess-1",
                session_token=tok,
                request_id=f"req-{i}",
                model="anthropic/claude-haiku-5.5",
                estimated_max_usd=Decimal("0.02"),
            )
            return True
        except RunBudgetExceededError:
            return False

    results = await asyncio.gather(*(_try(i) for i in range(5)))
    assert sum(results) == 2
    assert gw.totals()["reserved_usd"] == Decimal("0.04")

    # 3) One request times out -> marked UNCONFIRMED and keeps reservation locked
    first_ok = next(f"req-{i}" for i, ok in enumerate(results) if ok)
    await gw.mark_unconfirmed(request_id=first_ok)
    assert gw.totals()["unconfirmed_usd"] == Decimal("0.02")

    # 4) After stop requested, all new reservations are rejected immediately
    gw.request_stop()
    with pytest.raises(RunStoppedError):
        await gw.reserve_call(
            session_id="sess-1",
            session_token=tok,
            request_id="req-after-stop",
            model="anthropic/claude-haiku-5.5",
            estimated_max_usd=Decimal("0.001"),
        )

    # 5) Revoked session token is rejected
    gw.revoke_session_token("sess-1")
    with pytest.raises(UnauthorizedSessionError):
        await gw.reserve_call(
            session_id="sess-1",
            session_token=tok,
            request_id="req-revoked",
            model="anthropic/claude-haiku-5.5",
            estimated_max_usd=Decimal("0.001"),
        )
