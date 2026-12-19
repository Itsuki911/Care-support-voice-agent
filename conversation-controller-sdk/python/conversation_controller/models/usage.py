"""Token/unit usage, pricing, reservation, and budget models (Design Section 9)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UsageComponent(str, Enum):
    LLM = "llm"
    STT = "stt"
    TTS = "tts"
    EMBEDDING = "embedding"
    CLASSIFIER = "classifier"


class ModelPrice(BaseModel):
    """Fixed-point unit pricing for a provider/model pair (USD)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(..., min_length=1, max_length=64)
    model: str = Field(..., min_length=1, max_length=128)
    component: UsageComponent
    currency: str = Field(default="USD", pattern="^[A-Z]{3}$")
    input_per_1m_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    output_per_1m_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    cached_input_per_1m_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    per_second_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    per_1k_chars_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    per_request_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class PriceTable(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    price_version: str = Field(..., min_length=1, max_length=128)
    entries: dict[str, ModelPrice] = Field(default_factory=dict)

    def lookup(self, provider: str, model: str) -> ModelPrice | None:
        return self.entries.get(f"{provider}:{model}") or self.entries.get(model)


class UsageQuantity(BaseModel):
    """Normalized multi-modal usage quantities across LLM/STT/TTS/Embedding."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    audio_seconds: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    characters: int = Field(default=0, ge=0)
    requests: int = Field(default=1, ge=0)


class UsageRecordStatus(str, Enum):
    RESERVED = "reserved"
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"
    RELEASED = "released"


class UsageEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: str = Field(..., min_length=1, max_length=128)
    component: UsageComponent
    provider: str
    model: str
    turn_id: str | None = None
    task_id: str | None = None
    status: UsageRecordStatus
    reserved_usd: Decimal = Field(ge=Decimal("0"))
    actual_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    quantity: UsageQuantity | None = None
    updated_at: datetime = Field(default_factory=_utc_now)


class BudgetSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    price_version: str
    session_cap_usd: Decimal
    confirmed_usd: Decimal
    reserved_usd: Decimal
    unconfirmed_usd: Decimal
    remaining_usd: Decimal
    request_count: int
