"""ConfigManager for fetching, validating, and pinning immutable session configs."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from conversation_controller.errors import ConfigValidationError
from conversation_controller.interfaces.config_provider import ConfigProvider
from conversation_controller.models.config import SDKConfig


class StaticConfigProvider:
    """In-process ConfigProvider useful for local dev and deterministic tests."""

    def __init__(self, configs: dict[str, dict[str, Any]]) -> None:
        self._configs = dict(configs)

    async def fetch_config(
        self,
        agent_id: str,
        *,
        version: str | None = None,
    ) -> dict[str, Any]:
        key = f"{agent_id}:{version}" if version else agent_id
        if key in self._configs:
            return dict(self._configs[key])
        if version is None and agent_id in self._configs:
            return dict(self._configs[agent_id])
        raise ConfigValidationError(
            f"Configuration not found for agent_id={agent_id!r}, version={version!r}"
        )


class ConfigManager:
    """Validates and pins configuration versions at session start (Design Section 6)."""

    def __init__(self, provider: ConfigProvider) -> None:
        self._provider = provider

    async def load_and_validate(
        self,
        agent_id: str,
        *,
        version: str | None = None,
    ) -> SDKConfig:
        raw = await self._provider.fetch_config(agent_id, version=version)
        try:
            config = SDKConfig.model_validate(raw)
        except ValidationError as exc:
            raise ConfigValidationError(f"Invalid SDK configuration: {exc}") from exc

        if config.agent_id != agent_id:
            raise ConfigValidationError(
                f"Config agent_id mismatch: expected {agent_id!r}, got {config.agent_id!r}"
            )
        if version is not None and config.config_version != version:
            raise ConfigValidationError(
                f"Config version mismatch: expected {version!r}, got {config.config_version!r}"
            )
        return config
