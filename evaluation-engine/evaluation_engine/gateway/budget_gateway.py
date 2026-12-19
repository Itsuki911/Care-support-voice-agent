"""LLM Budget Gateway enforcing allowlist, short-lived session tokens, and atomic caps (Design Section 11, T10)."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import hmac
import secrets
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class GatewayError(Exception):
    code: str = "GATEWAY_ERROR"


class UnauthorizedSessionError(GatewayError):
    code = "UNAUTHORIZED_SESSION"


class ModelNotAllowedError(GatewayError):
    code = "MODEL_NOT_ALLOWED"


class RunStoppedError(GatewayError):
    code = "RUN_STOPPED"


class RunBudgetExceededError(GatewayError):
    code = "RUN_BUDGET_EXCEEDED"


class ChargeRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    session_id: str
    request_id: str
    model: str
    reserved_usd: Decimal
    actual_usd: Decimal | None = None
    state: str  # RESERVED | CONFIRMED | UNCONFIRMED


class LlmBudgetGateway:
    """Single authorized egress gateway for Sandbox Workers with atomic run-level budget enforcement."""

    def __init__(
        self,
        *,
        run_id: str,
        budget_cap_usd: Decimal,
        allowed_models: frozenset[str],
    ) -> None:
        self.run_id = run_id
        self.budget_cap_usd = Decimal(budget_cap_usd)
        self.allowed_models = set(allowed_models)
        self._lock = asyncio.Lock()
        self._session_tokens: dict[str, str] = {}
        self._charges: dict[str, ChargeRecord] = {}
        self._stop_requested: bool = False

    def issue_session_token(self, session_id: str) -> str:
        token = f"sbx_{secrets.token_hex(16)}"
        self._session_tokens[session_id] = token
        return token

    def revoke_session_token(self, session_id: str) -> None:
        self._session_tokens.pop(session_id, None)

    def request_stop(self) -> None:
        self._stop_requested = True

    def _verify_token(self, session_id: str, token: str) -> None:
        expected = self._session_tokens.get(session_id)
        if not expected or not hmac.compare_digest(expected, token):
            raise UnauthorizedSessionError(f"Invalid or revoked token for session {session_id!r}")

    def _committed_total(self) -> Decimal:
        total = Decimal("0")
        for c in self._charges.values():
            if c.state == "CONFIRMED" and c.actual_usd is not None:
                total += c.actual_usd
            else:
                total += c.reserved_usd
        return total

    async def reserve_call(
        self,
        *,
        session_id: str,
        session_token: str,
        request_id: str,
        model: str,
        estimated_max_usd: Decimal,
    ) -> ChargeRecord:
        self._verify_token(session_id, session_token)
        if self._stop_requested:
            raise RunStoppedError(f"Run {self.run_id!r} has been stopped")
        if model not in self.allowed_models:
            raise ModelNotAllowedError(f"Model {model!r} is not in allowlist")
        est = Decimal(estimated_max_usd)
        if est < Decimal("0"):
            raise ValueError("estimated_max_usd must be non-negative")

        async with self._lock:
            if request_id in self._charges:
                return self._charges[request_id]
            if self._committed_total() + est > self.budget_cap_usd:
                raise RunBudgetExceededError(
                    f"Budget cap {self.budget_cap_usd} exceeded (committed={self._committed_total()}, est={est})"
                )
            rec = ChargeRecord(
                run_id=self.run_id,
                session_id=session_id,
                request_id=request_id,
                model=model,
                reserved_usd=est,
                state="RESERVED",
            )
            self._charges[request_id] = rec
            return rec

    async def settle_call(
        self,
        *,
        request_id: str,
        actual_usd: Decimal,
    ) -> ChargeRecord:
        async with self._lock:
            rec = self._charges[request_id]
            if rec.state == "CONFIRMED":
                return rec
            updated = rec.model_copy(
                update={"actual_usd": Decimal(actual_usd), "state": "CONFIRMED"}
            )
            self._charges[request_id] = updated
            return updated

    async def mark_unconfirmed(self, *, request_id: str) -> ChargeRecord:
        async with self._lock:
            rec = self._charges[request_id]
            if rec.state == "CONFIRMED":
                return rec
            updated = rec.model_copy(update={"state": "UNCONFIRMED"})
            self._charges[request_id] = updated
            return updated

    def totals(self) -> dict[str, Any]:
        confirmed = sum(
            (c.actual_usd for c in self._charges.values() if c.state == "CONFIRMED" and c.actual_usd is not None),
            Decimal("0"),
        )
        reserved = sum(
            (c.reserved_usd for c in self._charges.values() if c.state == "RESERVED"),
            Decimal("0"),
        )
        unconfirmed = sum(
            (c.reserved_usd for c in self._charges.values() if c.state == "UNCONFIRMED"),
            Decimal("0"),
        )
        return {
            "cap_usd": self.budget_cap_usd,
            "confirmed_usd": confirmed,
            "reserved_usd": reserved,
            "unconfirmed_usd": unconfirmed,
            "remaining_usd": max(Decimal("0"), self.budget_cap_usd - (confirmed + reserved + unconfirmed)),
        }
