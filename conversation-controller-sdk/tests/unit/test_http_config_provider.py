"""Unit tests for HttpConfigProvider."""

from __future__ import annotations

import httpx
import pytest

from conversation_controller import (
    ConfigManager,
    ConfigValidationError,
    HttpConfigProvider,
    RepositoryUnavailableError,
)


async def test_http_config_provider_success_auth_and_errors():
    seen_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("Authorization"))
        if request.url.path.endswith("/care-voice-agent"):
            return httpx.Response(
                200,
                json={
                    "schema_version": 1,
                    "config_version": "v5",
                    "agent_id": "care-voice-agent",
                },
            )
        if request.url.path.endswith("/missing"):
            return httpx.Response(404, json={"detail": "not found"})
        return httpx.Response(503, json={"detail": "unavailable"})

    provider = HttpConfigProvider(
        "http://eval-api.local",
        api_token="secret-token",
        transport=httpx.MockTransport(handler),
    )
    mgr = ConfigManager(provider)

    cfg = await mgr.load_and_validate("care-voice-agent", version="v5")
    assert cfg.config_version == "v5"
    assert seen_auth[0] == "Bearer secret-token"

    with pytest.raises(ConfigValidationError):
        await mgr.load_and_validate("missing")

    with pytest.raises(RepositoryUnavailableError):
        await mgr.load_and_validate("down")
