"""Token/unit usage budgeting with fixed-point Decimal arithmetic (Design Section 9)."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from conversation_controller.errors import ControllerSDKError
from conversation_controller.models.usage import (
    BudgetSummary,
    ModelPrice,
    PriceTable,
    UsageComponent,
    UsageEntry,
    UsageQuantity,
    UsageRecordStatus,
)

_ONE_MILLION = Decimal("1000000")
_ONE_THOUSAND = Decimal("1000")


class BudgetExceededError(ControllerSDKError):
    code = "BUDGET_EXCEEDED"
    retryable = False


class UnknownPriceError(ControllerSDKError):
    code = "UNKNOWN_PRICE"
    retryable = False


def calculate_cost_usd(price: ModelPrice, qty: UsageQuantity) -> Decimal:
    """Compute exact fixed-point USD cost from normalized usage quantities."""
    cost = Decimal("0")
    cost += (Decimal(qty.input_tokens) / _ONE_MILLION) * price.input_per_1m_usd
    cost += (Decimal(qty.output_tokens + qty.reasoning_tokens) / _ONE_MILLION) * price.output_per_1m_usd
    cost += (Decimal(qty.cached_input_tokens) / _ONE_MILLION) * price.cached_input_per_1m_usd
    cost += qty.audio_seconds * price.per_second_usd
    cost += (Decimal(qty.characters) / _ONE_THOUSAND) * price.per_1k_chars_usd
    cost += Decimal(qty.requests) * price.per_request_usd
    return cost.quantize(Decimal("0.00000001"))


class TokenUsageManager:
    """Atomic budget reservation, deduplicated settlement, and unconfirmed tracking."""

    def __init__(
        self,
        *,
        price_table: PriceTable,
        session_cap_usd: Decimal,
        turn_cap_usd: Decimal | None = None,
        task_cap_usd: Decimal | None = None,
    ) -> None:
        self._price_table = price_table
        self._session_cap = Decimal(session_cap_usd)
        self._turn_cap = Decimal(turn_cap_usd) if turn_cap_usd is not None else None
        self._task_cap = Decimal(task_cap_usd) if task_cap_usd is not None else None
        self._lock = asyncio.Lock()
        self._entries: dict[str, UsageEntry] = {}

    def _committed_total(
        self,
        *,
        turn_id: str | None = None,
        task_id: str | None = None,
    ) -> Decimal:
        total = Decimal("0")
        for entry in self._entries.values():
            if turn_id is not None and entry.turn_id != turn_id:
                continue
            if task_id is not None and entry.task_id != task_id:
                continue
            if entry.status == UsageRecordStatus.CONFIRMED and entry.actual_usd is not None:
                total += entry.actual_usd
            elif entry.status in (UsageRecordStatus.RESERVED, UsageRecordStatus.UNCONFIRMED):
                total += entry.reserved_usd
        return total

    async def reserve(
        self,
        *,
        request_id: str,
        component: UsageComponent,
        provider: str,
        model: str,
        estimated_quantity: UsageQuantity,
        turn_id: str | None = None,
        task_id: str | None = None,
    ) -> UsageEntry:
        """Atomically reserve estimated maximum cost before calling an external API."""
        price = self._price_table.lookup(provider, model)
        if price is None:
            raise UnknownPriceError(
                f"No pricing entry for {provider}:{model} in {self._price_table.price_version}"
            )
        est_usd = calculate_cost_usd(price, estimated_quantity)

        async with self._lock:
            existing = self._entries.get(request_id)
            if existing is not None:
                return existing

            if self._committed_total() + est_usd > self._session_cap:
                raise BudgetExceededError(
                    f"Session budget exceeded: committed={self._committed_total()} + est={est_usd} > cap={self._session_cap}"
                )
            if self._turn_cap is not None and turn_id is not None:
                if self._committed_total(turn_id=turn_id) + est_usd > self._turn_cap:
                    raise BudgetExceededError(f"Turn {turn_id!r} budget exceeded")
            if self._task_cap is not None and task_id is not None:
                if self._committed_total(task_id=task_id) + est_usd > self._task_cap:
                    raise BudgetExceededError(f"Task {task_id!r} budget exceeded")

            entry = UsageEntry(
                request_id=request_id,
                component=component,
                provider=provider,
                model=model,
                turn_id=turn_id,
                task_id=task_id,
                status=UsageRecordStatus.RESERVED,
                reserved_usd=est_usd,
                quantity=estimated_quantity,
            )
            self._entries[request_id] = entry
            return entry

    async def settle(
        self,
        *,
        request_id: str,
        actual_quantity: UsageQuantity,
    ) -> UsageEntry:
        """Idempotently settle a reservation using provider-reported actual usage."""
        async with self._lock:
            entry = self._entries.get(request_id)
            if entry is None:
                raise KeyError(f"Unknown request_id: {request_id!r}")
            if entry.status == UsageRecordStatus.CONFIRMED:
                # Duplicate settlement for same request_id is a no-op (Design Section 9)
                return entry

            price = self._price_table.lookup(entry.provider, entry.model)
            if price is None:
                raise UnknownPriceError(f"No pricing entry for {entry.provider}:{entry.model}")
            actual_usd = calculate_cost_usd(price, actual_quantity)
            settled = entry.model_copy(
                update={
                    "status": UsageRecordStatus.CONFIRMED,
                    "actual_usd": actual_usd,
                    "quantity": actual_quantity,
                }
            )
            self._entries[request_id] = settled
            return settled

    async def mark_unconfirmed(self, *, request_id: str) -> UsageEntry:
        """Keep reservation conservatively locked when provider response timed out."""
        async with self._lock:
            entry = self._entries.get(request_id)
            if entry is None:
                raise KeyError(f"Unknown request_id: {request_id!r}")
            if entry.status == UsageRecordStatus.CONFIRMED:
                return entry
            updated = entry.model_copy(update={"status": UsageRecordStatus.UNCONFIRMED})
            self._entries[request_id] = updated
            return updated

    async def release(self, *, request_id: str) -> UsageEntry:
        """Release a reservation when a request was never sent to the provider."""
        async with self._lock:
            entry = self._entries.get(request_id)
            if entry is None:
                raise KeyError(f"Unknown request_id: {request_id!r}")
            if entry.status != UsageRecordStatus.RESERVED:
                return entry
            updated = entry.model_copy(
                update={"status": UsageRecordStatus.RELEASED, "reserved_usd": Decimal("0")}
            )
            self._entries[request_id] = updated
            return updated

    def summary(self) -> BudgetSummary:
        confirmed = Decimal("0")
        reserved = Decimal("0")
        unconfirmed = Decimal("0")
        for entry in self._entries.values():
            if entry.status == UsageRecordStatus.CONFIRMED and entry.actual_usd is not None:
                confirmed += entry.actual_usd
            elif entry.status == UsageRecordStatus.RESERVED:
                reserved += entry.reserved_usd
            elif entry.status == UsageRecordStatus.UNCONFIRMED:
                unconfirmed += entry.reserved_usd
        remaining = max(Decimal("0"), self._session_cap - (confirmed + reserved + unconfirmed))
        return BudgetSummary(
            price_version=self._price_table.price_version,
            session_cap_usd=self._session_cap,
            confirmed_usd=confirmed,
            reserved_usd=reserved,
            unconfirmed_usd=unconfirmed,
            remaining_usd=remaining,
            request_count=len(self._entries),
        )
