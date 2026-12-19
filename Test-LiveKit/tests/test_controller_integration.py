"""Integration tests for Phase 1-C: Config/Price API + LiveKit ControllerSessionBridge."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import os
import secrets
import sys

import httpx
import pytest
import redis

from conversation_controller import (
    ActionType,
    AgentState,
    ConfigManager,
    ConfigValidationError,
    GuardDecision,
    HttpConfigProvider,
    PriceTable,
    TokenUsageManager,
    UsageComponent,
    UsageQuantity,
    UserState,
)
from controller_bridge import ControllerSessionBridge
from evaluations import dataset_api

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

REDIS_URL = os.getenv("PHASE0_REDIS_URL", "redis://127.0.0.1:56379/0")


def _redis_available() -> bool:
    try:
        client = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=1)
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        return False


def test_dataset_api_serves_sdk_config_and_http_provider_validates(monkeypatch):
    monkeypatch.setenv("DATASET_STUDIO_TOKEN", "phase1c-test-token")

    async def _run() -> None:
        transport = httpx.ASGITransport(app=dataset_api.app)
        provider = HttpConfigProvider(
            "http://testserver",
            api_token="phase1c-test-token",
            transport=transport,
        )
        mgr = ConfigManager(provider)

        cfg = await mgr.load_and_validate("care-voice-agent")
        assert cfg.agent_id == "care-voice-agent"
        assert cfg.config_version.startswith("cfg-")
        assert cfg.guard.enforce_safety_limits is True

        # Exact version fetch succeeds
        cfg_exact = await mgr.load_and_validate(
            "care-voice-agent", version=cfg.config_version
        )
        assert cfg_exact.config_hash() == cfg.config_hash()

        # Unknown version returns 404 -> ConfigValidationError
        with pytest.raises(ConfigValidationError):
            await mgr.load_and_validate("care-voice-agent", version="cfg-does-not-exist")

        # Invalid token returns 403 -> ConfigValidationError
        bad_provider = HttpConfigProvider(
            "http://testserver",
            api_token="wrong-token",
            transport=transport,
        )
        with pytest.raises(ConfigValidationError):
            await ConfigManager(bad_provider).load_and_validate("care-voice-agent")

    asyncio.run(_run())


def test_dataset_api_serves_price_table_for_token_usage_manager(monkeypatch):
    monkeypatch.setenv("DATASET_STUDIO_TOKEN", "phase1c-price-token")

    async def _run() -> None:
        transport = httpx.ASGITransport(app=dataset_api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get(
                "/v1/prices",
                headers={"Authorization": "Bearer phase1c-price-token"},
            )
            assert resp.status_code == 200
            table = PriceTable.model_validate(resp.json())
            assert table.price_version.startswith("price-")
            assert len(table.entries) >= 1

            first_price = next(iter(table.entries.values()))
            usage_mgr = TokenUsageManager(
                price_table=table,
                session_cap_usd=Decimal("1.00"),
            )
            entry = await usage_mgr.reserve(
                request_id="req-price-1",
                component=UsageComponent.LLM,
                provider=first_price.provider,
                model=first_price.model,
                estimated_quantity=UsageQuantity(input_tokens=1000, output_tokens=200),
            )
            assert entry.reserved_usd >= Decimal("0")

    asyncio.run(_run())


def test_controller_bridge_passthrough_shadow_and_guard_lifecycle(monkeypatch):
    monkeypatch.setenv("CONTROLLER_ACTIVE_ENABLED", "false")
    monkeypatch.delenv("CONTROLLER_BACKCHANNEL_MODE", raising=False)
    monkeypatch.delenv("CONTROLLER_SILENCE_PROMPT_MODE", raising=False)

    async def _run() -> None:
        bridge = await ControllerSessionBridge.create(
            session_id=f"bridge-{secrets.token_hex(4)}",
            user_id="user-hanako",
            room_id="room-shadow",
            runtime_config={"harness": {"max_steps": 15}},
        )
        try:
            bridge.on_agent_state_changed(old_state="listening", new_state="thinking", turn_id="t1")
            bridge.on_agent_state_changed(old_state="thinking", new_state="speaking", turn_id="t1")
            bridge.on_agent_state_changed(old_state="speaking", new_state="listening", turn_id="t1")
            bridge.on_user_transcribed(is_final=False, turn_id="t2")
            bridge.on_user_transcribed(is_final=True, turn_id="t2")

            # Shadow decision emits BACKCHANNEL candidate but NEVER executes (should_execute=False)
            dec = bridge.evaluate_shadow_decision(
                user_state=UserState.SPEAKING,
                agent_state=AgentState.IDLE,
                user_speech_ms=2500,
                since_last_backchannel_ms=6000,
                turn_id="t2",
            )
            assert dec.candidate is not None
            assert dec.candidate.action_type == ActionType.BACKCHANNEL
            assert dec.should_execute is False

            # Repeated identical tool calls trigger Guard WARN -> STOP
            v1 = bridge.on_tool_executed(tool_name="get_schedule", raw_arguments='{"day":"today"}', is_error=False, turn_id="t2")
            v2 = bridge.on_tool_executed(tool_name="get_schedule", raw_arguments='{"day":"today"}', is_error=False, turn_id="t2")
            v3 = bridge.on_tool_executed(tool_name="get_schedule", raw_arguments='{"day":"today"}', is_error=False, turn_id="t2")
            v4 = bridge.on_tool_executed(tool_name="get_schedule", raw_arguments='{"day":"today"}', is_error=False, turn_id="t2")
            assert v1.decision == GuardDecision.ALLOW
            assert v2.decision == GuardDecision.ALLOW
            assert v3.decision == GuardDecision.WARN
            assert v4.decision == GuardDecision.STOP

            await bridge.handle.flush()
            snap = await bridge.handle.get_state()
            assert snap.agent_state == AgentState.IDLE
        finally:
            await bridge.close(reason="test_done")
            # Idempotent close
            await bridge.close(reason="test_done_again")

    asyncio.run(_run())


@pytest.mark.skipif(not _redis_available(), reason="Local Redis not running on 127.0.0.1:56379")
def test_controller_bridge_with_real_redis():
    sid = f"bridge-redis-{secrets.token_hex(4)}"

    async def _run() -> None:
        bridge = await ControllerSessionBridge.create(
            session_id=sid,
            user_id="user-redis",
            room_id="room-redis",
            redis_url=REDIS_URL,
        )
        try:
            bridge.on_agent_state_changed(old_state="listening", new_state="speaking", turn_id="t1")
            await bridge.handle.flush()
            snap = await bridge.handle.get_state()
            assert snap.agent_state == AgentState.SPEAKING
            assert snap.owner_epoch == 1
        finally:
            await bridge.close(reason="redis_test_done")

    asyncio.run(_run())


def test_controller_bridge_disabled_by_default(monkeypatch):
    monkeypatch.delenv("CONTROLLER_SDK_ENABLED", raising=False)
    res = asyncio.run(
        ControllerSessionBridge.from_env_if_enabled(
            session_id="sess-off", user_id="user-off"
        )
    )
    assert res is None


def test_controller_bridge_active_mode_backchannel_and_silence_prompt(monkeypatch):
    monkeypatch.setenv("CONTROLLER_ACTIVE_ENABLED", "true")
    monkeypatch.setenv("CONTROLLER_BACKCHANNEL_MODE", "active")
    monkeypatch.setenv("CONTROLLER_SILENCE_PROMPT_MS", "6000")

    async def _run() -> None:
        bridge = await ControllerSessionBridge.create(
            session_id=f"bridge-active-{secrets.token_hex(4)}",
            user_id="user-active",
            room_id="room-active",
            redis_url=None,
        )
        try:
            assert bridge.has_active_features is True

            # 1. Sustained user speech -> Active BACKCHANNEL executes
            bridge.on_user_state_changed(old_state="listening", new_state="speaking", turn_id="t1")
            t0 = bridge._user_speech_started_at or 0.0
            res_bc = bridge.evaluate_active_tick(now_mono=t0 + 2.5, turn_id="t1")
            assert res_bc.should_execute is True
            assert res_bc.candidate is not None
            assert res_bc.candidate.action_type.value == "BACKCHANNEL"

            # 2. Immediate next tick suppressed by backchannel cooldown
            res_bc_cool = bridge.evaluate_active_tick(now_mono=t0 + 3.0, turn_id="t1")
            assert res_bc_cool.should_execute is False

            # 3. User finishes speaking -> Extended silence -> Active PROMPT executes once
            bridge.on_user_state_changed(old_state="speaking", new_state="listening", turn_id="t1")
            t1 = bridge._last_activity_at
            res_prompt = bridge.evaluate_active_tick(now_mono=t1 + 7.0, turn_id="t1")
            assert res_prompt.should_execute is True
            assert res_prompt.candidate is not None
            assert res_prompt.candidate.action_type.value == "PROMPT"

            # 4. Silence prompt cooldown prevents spam
            res_prompt_cool = bridge.evaluate_active_tick(now_mono=t1 + 14.0, turn_id="t1")
            assert res_prompt_cool.should_execute is False
            assert len(bridge.executed_actions) == 2

            # 5. mark_closing suppresses any further proactive prompts
            bridge.mark_closing()
            res_closed = bridge.evaluate_active_tick(now_mono=t1 + 99.0, turn_id="t1")
            assert res_closed.should_execute is False
            assert res_closed.suppressed_reason == "session_closing"
        finally:
            await bridge.close(reason="active_test_done")

    asyncio.run(_run())
