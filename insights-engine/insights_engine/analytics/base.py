"""Extensible AnalyticsModule protocol for Topics and future analytics modules."""

from __future__ import annotations

from typing import Any, Callable, Protocol

from insights_engine.schemas.common import AnalysisRequest, AnalysisResult


class AnalyticsToolSpec:
    """Metadata descriptor for a read-only analytics tool exposed to Insights Agent."""

    def __init__(self, name: str, description: str, handler: Callable[..., Any]) -> None:
        self.name = name
        self.description = description
        self.handler = handler


class AnalyticsModule(Protocol):
    """Common interface for pluggable analytics modules (Topics, Voice, RAG, Memory, etc.)."""

    name: str
    schema_version: str

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult: ...

    def get_tools(self) -> list[AnalyticsToolSpec]: ...
