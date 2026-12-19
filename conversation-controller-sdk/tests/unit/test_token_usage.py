"""Unit tests for TokenUsageManager fixed-point reservation, concurrency, and dedup."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from conversation_controller import (
    BudgetExceededError,
    ModelPrice,
    PriceTable,
    TokenUsageManager,
    UnknownPriceError,
    UsageComponent,
    UsageQuantity,
    UsageRecordStatus,
)


def _sample_price_table() -> PriceTable:
    return PriceTable(
        price_version="price-v1",
        entries={
            "openrouter:claude-haiku": ModelPrice(
                provider="openrouter",
                model="claude-haiku",
                component=UsageComponent.LLM,
                input_per_1m_usd=Decimal("1.00"),
                output_per_1m_usd=Decimal("5.00"),
                cached_input_per_1m_usd=Decimal("0.10"),
            ),
            "cartesia:sonic-3": ModelPrice(
                provider="cartesia",
                model="sonic-3",
                component=UsageComponent.TTS,
                per_1k_chars_usd=Decimal("0.05"),
            ),
        },
    )


async def test_reservation_settlement_dedup_and_unconfirmed():
    mgr = TokenUsageManager(
        price_table=_sample_price_table(),
        session_cap_usd=Decimal("0.10"),
    )

    # Reserve LLM call: 10,000 input ($0.01) + 2,000 output ($0.01) = $0.02
    r1 = await mgr.reserve(
        request_id="req-1",
        component=UsageComponent.LLM,
        provider="openrouter",
        model="claude-haiku",
        estimated_quantity=UsageQuantity(input_tokens=10_000, output_tokens=2_000),
        turn_id="t1",
    )
    assert r1.reserved_usd == Decimal("0.02000000")
    assert mgr.summary().remaining_usd == Decimal("0.08000000")

    # Settle with smaller actual usage: 5,000 input ($0.005) + 1,000 output ($0.005) = $0.01
    s1 = await mgr.settle(
        request_id="req-1",
        actual_quantity=UsageQuantity(input_tokens=5_000, output_tokens=1_000),
    )
    assert s1.actual_usd == Decimal("0.01000000")
    assert mgr.summary().confirmed_usd == Decimal("0.01000000")
    assert mgr.summary().remaining_usd == Decimal("0.09000000")

    # Duplicate settlement for same request_id is a no-op (no double counting)
    s1_dup = await mgr.settle(
        request_id="req-1",
        actual_quantity=UsageQuantity(input_tokens=50_000, output_tokens=50_000),
    )
    assert s1_dup.actual_usd == Decimal("0.01000000")
    assert mgr.summary().confirmed_usd == Decimal("0.01000000")

    # TTS reservation marked unconfirmed after timeout stays conservatively locked
    await mgr.reserve(
        request_id="req-tts",
        component=UsageComponent.TTS,
        provider="cartesia",
        model="sonic-3",
        estimated_quantity=UsageQuantity(characters=400),  # $0.02
    )
    u = await mgr.mark_unconfirmed(request_id="req-tts")
    assert u.status == UsageRecordStatus.UNCONFIRMED
    assert mgr.summary().unconfirmed_usd == Decimal("0.02000000")
    assert mgr.summary().remaining_usd == Decimal("0.07000000")

    # Unknown model rejected
    with pytest.raises(UnknownPriceError):
        await mgr.reserve(
            request_id="req-unknown",
            component=UsageComponent.LLM,
            provider="unknown",
            model="mystery",
            estimated_quantity=UsageQuantity(input_tokens=100),
        )


async def test_concurrent_reservations_never_exceed_session_cap():
    mgr = TokenUsageManager(
        price_table=_sample_price_table(),
        session_cap_usd=Decimal("0.05"),
    )

    async def try_reserve(i: int) -> bool:
        try:
            await mgr.reserve(
                request_id=f"req-{i}",
                component=UsageComponent.LLM,
                provider="openrouter",
                model="claude-haiku",
                estimated_quantity=UsageQuantity(input_tokens=20_000, output_tokens=0),  # $0.02 each
            )
            return True
        except BudgetExceededError:
            return False

    results = await asyncio.gather(*(try_reserve(i) for i in range(5)))
    # Cap is $0.05, each reservation is $0.02 -> at most 2 can succeed ($0.04 <= $0.05)
    assert sum(results) == 2
    assert mgr.summary().reserved_usd == Decimal("0.04000000")
