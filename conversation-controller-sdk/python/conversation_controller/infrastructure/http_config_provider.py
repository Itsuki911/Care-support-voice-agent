"""HTTP ConfigProvider client for fetching versioned configs from Evaluation Web API."""

from __future__ import annotations

from typing import Any

import httpx

from conversation_controller.errors import ConfigValidationError, RepositoryUnavailableError


class HttpConfigProvider:
    """Fetches versioned SDK configuration payloads over authenticated HTTP."""

    def __init__(
        self,
        base_url: str,
        *,
        api_token: str | None = None,
        timeout_seconds: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_token = api_token
        self._timeout = timeout_seconds
        self._transport = transport

    async def fetch_config(
        self,
        agent_id: str,
        *,
        version: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if self._api_token:
            headers["Authorization"] = f"Bearer {self._api_token}"
        params = {"version": version} if version else None
        url = f"{self._base_url}/v1/configs/{agent_id}"

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = await client.get(url, headers=headers, params=params)
        except httpx.HTTPError as exc:
            raise RepositoryUnavailableError(f"Config API request failed: {exc}") from exc

        if resp.status_code == 404:
            raise ConfigValidationError(
                f"Config not found for agent_id={agent_id!r}, version={version!r}"
            )
        if resp.status_code >= 500:
            raise RepositoryUnavailableError(
                f"Config API returned HTTP {resp.status_code}"
            )
        if resp.status_code >= 400:
            raise ConfigValidationError(
                f"Config API rejected request with HTTP {resp.status_code}"
            )

        data = resp.json()
        if not isinstance(data, dict):
            raise ConfigValidationError("Config API response must be a JSON object")
        return data
