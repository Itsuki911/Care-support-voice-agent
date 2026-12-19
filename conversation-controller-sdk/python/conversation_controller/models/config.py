"""Versioned immutable SDK configuration models (Design Section 6)."""

from __future__ import annotations

from enum import Enum
import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FeatureMode(str, Enum):
    PASSTHROUGH = "passthrough"
    SHADOW = "shadow"
    ACTIVE = "active"


class ControllerConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    features: dict[str, FeatureMode] = Field(
        default_factory=lambda: {
            "backchannel": FeatureMode.SHADOW,
            "silence_prompt": FeatureMode.SHADOW,
        }
    )
    policy_backend: str = Field(default="python", pattern="^(python|rust)$")


class GuardConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_version: int = Field(default=1, ge=1)
    loop_detector: str = Field(default="rules", pattern="^(rules|classifier|llm)$")
    enforce_safety_limits: bool = True
    max_session_seconds: int = Field(default=7200, ge=60, le=14400)
    max_turn_steps: int = Field(default=30, ge=1, le=500)
    max_repeat_tool_calls: int = Field(default=3, ge=1, le=20)

    @model_validator(mode="after")
    def _forbid_disabling_safety_limits(self) -> "GuardConfig":
        if not self.enforce_safety_limits:
            raise ValueError("Mandatory safety limits cannot be disabled")
        return self


class UsageConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    price_version: str = Field(default="price-v1", min_length=1, max_length=128)
    budget_policy: str = Field(default="default", min_length=1, max_length=128)
    max_session_usd: float = Field(default=1.0, gt=0.0)


class AudioConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    feature_profile: str = Field(default="wide", min_length=1, max_length=64)
    enabled: bool = True


class ExecutorConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    min_workers: int = Field(default=1, ge=1, le=16)
    max_workers: int = Field(default=4, ge=1, le=32)
    dynamic: bool = True

    @model_validator(mode="after")
    def _check_bounds(self) -> "ExecutorConfig":
        if self.min_workers > self.max_workers:
            raise ValueError("min_workers must be <= max_workers")
        return self


class TelemetryConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(default=1, ge=1)


class SDKConfig(BaseModel):
    """Immutable session-pinned configuration snapshot (Design Section 6)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    config_version: str = Field(..., min_length=1, max_length=128)
    agent_id: str = Field(..., min_length=1, max_length=128)
    controller: ControllerConfig = Field(default_factory=ControllerConfig)
    guard: GuardConfig = Field(default_factory=GuardConfig)
    usage: UsageConfig = Field(default_factory=UsageConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    executor: ExecutorConfig = Field(default_factory=ExecutorConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)

    def config_hash(self) -> str:
        """Deterministic SHA-256 digest of the canonical configuration payload."""
        canonical = json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
