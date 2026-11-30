"""Registry for pluggable AnalyticsModules."""

from __future__ import annotations

from insights_engine.analytics.base import AnalyticsModule


class AnalyticsRegistry:
    def __init__(self) -> None:
        self._modules: dict[str, AnalyticsModule] = {}

    def register(self, module: AnalyticsModule) -> None:
        self._modules[module.name] = module

    def get(self, name: str) -> AnalyticsModule:
        if name not in self._modules:
            raise KeyError(f"Unknown analytics module: {name}")
        return self._modules[name]

    def list_modules(self) -> list[str]:
        return sorted(self._modules.keys())
