"""Common extensible schemas for Insights runs and analytics modules."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class RunStatus(str, Enum):
    QUEUED = "queued"
    SYNCING = "syncing"
    AWAITING_CLOUD_TOPICS = "awaiting_cloud_topics"
    NORMALIZING = "normalizing"
    PROJECTING_IF_NEEDED = "projecting_if_needed"
    TOPICS_READY = "topics_ready"
    GENERATING_REPORT = "generating_report"
    COMPLETED = "completed"
    PARTIAL_FAILED = "partial_failed"
    FAILED = "failed"


class DateWindow(BaseModel):
    from_timestamp: datetime
    to_timestamp: datetime


class AnalysisRequest(BaseModel):
    run_id: str
    analysis_type: str = "topics"
    window: DateWindow
    agent_id: str | None = None
    environment: str | None = None
    facets: list[str] = Field(default_factory=lambda: ["intent", "sentiment", "outcome", "issues"])
    generate_report: bool = True
    max_traces: int = Field(default=1000, ge=1, le=50000)


class EvidenceReference(BaseModel):
    kind: Literal["topic", "trace", "facet", "config"]
    id: str
    label: str | None = None


class AnalysisResult(BaseModel):
    """Extensible common contract for any AnalyticsModule (Topics, Voice, RAG, Memory, etc.)."""

    run_id: str
    analysis_type: str
    schema_version: str = "1.0.0"
    window: DateWindow
    status: Literal["ready", "awaiting_upstream", "partial", "failed"] = "ready"
    total_traces: int = 0
    analyzed_traces: int = 0
    unassigned_traces: int = 0
    missing_traces: int = 0
    evidence_refs: list[EvidenceReference] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class CreateRunRequest(BaseModel):
    from_timestamp: datetime | None = None
    to_timestamp: datetime | None = None
    agent_id: str | None = None
    environment: str | None = None
    facets: list[str] = Field(default_factory=lambda: ["intent", "sentiment", "outcome", "issues"])
    generate_report: bool = True
    max_traces: int = Field(default=1000, ge=1, le=10000)


class RunRecord(BaseModel):
    run_id: str
    analysis_type: str = "topics"
    status: RunStatus
    progress_message: str = ""
    from_timestamp: datetime
    to_timestamp: datetime
    agent_id: str | None = None
    environment: str | None = None
    project_id: str | None = None
    total_traces: int = 0
    analyzed_traces: int = 0
    unassigned_traces: int = 0
    failed_traces: int = 0
    has_topics: bool = False
    has_report: bool = False
    report_status: Literal["pending", "running", "completed", "failed", "skipped"] = "pending"
    error_code: str | None = None
    error_message: str | None = None
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime
