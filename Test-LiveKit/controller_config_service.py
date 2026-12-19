"""Versioned SDKConfig and PriceTable builder backed by local runtime config & prices.json."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from agent_runtime_config import load_runtime_config
from conversation_controller import (
    AudioConfig,
    ControllerConfig,
    ExecutorConfig,
    FeatureMode,
    GuardConfig,
    ModelPrice,
    PriceTable,
    SDKConfig,
    TelemetryConfig,
    UsageComponent,
    UsageConfig,
)

BASE_DIR = Path(__file__).resolve().parent
PRICES_PATH = BASE_DIR / "prices.json"
DEFAULT_AGENT_ID = "care-voice-agent"


def _compute_version_tag(payload: dict[str, Any], prefix: str) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def build_price_table(prices_path: Path | None = None) -> PriceTable:
    """Build a versioned fixed-point PriceTable from Test-LiveKit/prices.json."""
    path = prices_path or PRICES_PATH
    raw: dict[str, Any] = {}
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))

    entries: dict[str, ModelPrice] = {}
    models = raw.get("models") if isinstance(raw.get("models"), dict) else raw
    if isinstance(models, dict):
        for model_name, info in models.items():
            if not isinstance(info, dict):
                continue
            # Support both per-1M and per-token price schemas safely
            in_1m = info.get("input_per_1m_usd")
            out_1m = info.get("output_per_1m_usd")
            cache_1m = info.get("cached_input_per_1m_usd")
            if in_1m is None and "input" in info:
                in_1m = Decimal(str(info["input"])) * Decimal("1000000")
            if out_1m is None and "output" in info:
                out_1m = Decimal(str(info["output"])) * Decimal("1000000")
            if cache_1m is None and "cache_read" in info:
                cache_1m = Decimal(str(info["cache_read"])) * Decimal("1000000")

            provider = str(info.get("provider") or "openrouter")
            price = ModelPrice(
                provider=provider,
                model=str(model_name),
                component=UsageComponent.LLM,
                input_per_1m_usd=Decimal(str(in_1m or 0)),
                output_per_1m_usd=Decimal(str(out_1m or 0)),
                cached_input_per_1m_usd=Decimal(str(cache_1m or 0)),
            )
            entries[f"{provider}:{model_name}"] = price

    version = _compute_version_tag(raw if isinstance(raw, dict) else {}, "price")
    return PriceTable(price_version=version, entries=entries)


def build_sdk_config(
    agent_id: str = DEFAULT_AGENT_ID,
    *,
    runtime_config: dict[str, Any] | None = None,
    prices_path: Path | None = None,
) -> SDKConfig:
    """Build a validated, versioned SDKConfig from local agent runtime settings."""
    rt = runtime_config if runtime_config is not None else load_runtime_config()
    price_table = build_price_table(prices_path)

    harness = rt.get("harness") if isinstance(rt.get("harness"), dict) else {}
    max_steps = int(harness.get("max_steps") or 30)
    max_steps = max(1, min(500, max_steps))

    ctrl_section = rt.get("controller") if isinstance(rt.get("controller"), dict) else {}
    raw_features = ctrl_section.get("features") if isinstance(ctrl_section.get("features"), dict) else {}

    def _resolve_feature_mode(feature_name: str, env_var: str, *, active_on_flag: bool) -> FeatureMode:
        explicit_env = os.getenv(env_var, "").strip().lower()
        if explicit_env in ("passthrough", "shadow", "active"):
            return FeatureMode(explicit_env)
        if feature_name in raw_features:
            return FeatureMode(raw_features[feature_name])
        if active_on_flag and os.getenv("CONTROLLER_ACTIVE_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}:
            return FeatureMode.ACTIVE
        return FeatureMode.SHADOW

    features = {
        # Keep backchannel in SHADOW unless explicitly enabled via CONTROLLER_BACKCHANNEL_MODE=active
        # to prevent `session.say` collisions with LiveKit turn-taking.
        "backchannel": _resolve_feature_mode("backchannel", "CONTROLLER_BACKCHANNEL_MODE", active_on_flag=False),
        "silence_prompt": _resolve_feature_mode("silence_prompt", "CONTROLLER_SILENCE_PROMPT_MODE", active_on_flag=True),
    }

    # Compute deterministic config_version from non-secret config fields
    version_seed = {
        "agent_id": agent_id,
        "features": {k: v.value for k, v in features.items()},
        "max_turn_steps": max_steps,
        "price_version": price_table.price_version,
    }
    config_version = _compute_version_tag(version_seed, "cfg")

    return SDKConfig(
        schema_version=1,
        config_version=config_version,
        agent_id=agent_id,
        controller=ControllerConfig(features=features, policy_backend="python"),
        guard=GuardConfig(
            policy_version=1,
            loop_detector="rules",
            enforce_safety_limits=True,
            max_turn_steps=max_steps,
        ),
        usage=UsageConfig(
            price_version=price_table.price_version,
            budget_policy="default",
            max_session_usd=1.0,
        ),
        audio=AudioConfig(feature_profile="wide", enabled=True),
        executor=ExecutorConfig(min_workers=1, max_workers=4, dynamic=True),
        telemetry=TelemetryConfig(schema_version=1),
    )
