"""Config provider and VoiceAdapter protocols (Design Section 3.2 & 6)."""

from __future__ import annotations

from typing import Any, Protocol

from conversation_controller.models.actions import Action, ActionResult


class ConfigProvider(Protocol):
    async def fetch_config(
        self,
        agent_id: str,
        *,
        version: str | None = None,
    ) -> dict[str, Any]:
        """Fetch raw configuration payload from the authoritative source (Evaluation Web API)."""
        ...


class VoiceAdapter(Protocol):
    async def execute(self, action: Action) -> ActionResult:
        ...

    async def stop(self, generation_id: int) -> None:
        ...
