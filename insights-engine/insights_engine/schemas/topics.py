"""Schemas for Langfuse Topics ingestion, normalization, projection, and visualization."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

CanonicalFacet = Literal["intent", "sentiment", "outcome", "issues"]
CoordinateSource = Literal["native", "local_umap", "unavailable"]
AssignmentStatus = Literal[
    "assigned",
    "outlier",
    "awaiting_map",
    "not_applicable",
    "insufficient_input",
    "empty_input",
    "input_too_large",
    "unassigned",
    "unparsed",
    "fetch_failed",
    "unknown",
]


class RawTopicFacet(BaseModel):
    id: str
    name: str
    description: str | None = None
    is_built_in: bool = False
    active: bool = True
    rule_ids: list[str] = Field(default_factory=list)
    version: int | None = None
    published_map_id: str | None = None
    published_map_completed_at: datetime | None = None
    published_map_topic_count: int | None = None


class RawTopic(BaseModel):
    stable_id: str
    version_id: str | None = None
    name: str
    description: str | None = None
    facet_id: str
    facet_name: str
    facet_version: int | None = None
    rule_id: str | None = None
    map_id: str | None = None
    trace_count: int = 0


class RawTopicSummary(BaseModel):
    trace_id: str
    trace_name: str | None = None
    environment: str | None = None
    timestamp: datetime
    facet_id: str
    facet_name: str
    facet_version: int | None = None
    state: str = "completed"
    summary: str | None = None
    summary_truncated: bool = False
    created_at: datetime | None = None


class RawTopicAssignment(BaseModel):
    trace_id: str
    timestamp: datetime
    facet_id: str
    facet_name: str
    facet_version: int | None = None
    rule_id: str | None = None
    status: str
    topic_stable_id: str | None = None
    topic_version_id: str | None = None
    topic_name: str | None = None
    map_id: str | None = None
    created_at: datetime | None = None
    # Checked from public API; null when native coordinates are unavailable
    x: float | None = None
    y: float | None = None


class TopicStatusBreakdown(BaseModel):
    assigned: int = 0
    outlier: int = 0
    awaiting_map: int = 0
    not_applicable: int = 0
    insufficient_input: int = 0
    empty_input: int = 0
    input_too_large: int = 0
    unassigned: int = 0
    missing_summary: int = 0


class NormalizedAssignment(BaseModel):
    project_id: str | None = None
    map_id: str | None = None
    facet: str
    facet_id: str | None = None
    topic_id: str | None = None
    topic_label: str | None = None
    trace_id: str
    trace_name: str | None = None
    environment: str | None = None
    timestamp: datetime
    status: AssignmentStatus
    summary: str | None = None
    summary_anonymized: str | None = None
    summary_pii_redacted: bool = False
    native_x: float | None = None
    native_y: float | None = None
    fetched_at: datetime


class TopicItem(BaseModel):
    topic_id: str
    label: str
    description: str = ""
    trace_count: int
    ratio: float = Field(ge=0.0, le=1.0)
    representative_trace_ids: list[str] = Field(default_factory=list)
    representative_summaries: list[dict[str, str]] = Field(default_factory=list)
    cloud_trace_count: int | None = None


class ScatterPoint(BaseModel):
    trace_id: str
    topic_id: str | None = None
    topic_label: str = "未割当"
    x: float
    y: float
    summary_excerpt: str = ""
    timestamp: datetime | None = None
    status: AssignmentStatus = "assigned"


class ProjectionMeta(BaseModel):
    coordinate_source: CoordinateSource
    reason: str = ""
    embedding_provider: str | None = None
    embedding_model: str | None = None
    umap_n_neighbors: int | None = None
    umap_random_seed: int | None = None
    input_hash: str | None = None
    total_points: int = 0
    displayed_points: int = 0
    sampled: bool = False


class FacetResult(BaseModel):
    """Unified per-facet result schema (Section 7.3 of spec)."""

    run_id: str
    map_id: str | None = None
    facet: str
    fetched_at: datetime
    from_timestamp: datetime
    to_timestamp: datetime
    valid_trace_count: int = 0
    assigned_trace_count: int = 0
    unassigned_trace_count: int = 0
    missing_count: int = 0
    denominator_note: str = ""
    scope_note: str = ""
    status_breakdown: TopicStatusBreakdown = Field(default_factory=TopicStatusBreakdown)
    topics: list[TopicItem] = Field(default_factory=list)
    points: list[ScatterPoint] = Field(default_factory=list)
    coordinate_source: CoordinateSource = "unavailable"
    projection: ProjectionMeta
    status: Literal["ready", "awaiting_cloud_topics", "empty", "partial", "failed"] = "ready"
    schema_version: str = "1.0.0"


class TopicTraceItem(BaseModel):
    trace_id: str
    topic_id: str | None = None
    topic_label: str | None = None
    facet: str
    status: AssignmentStatus
    timestamp: datetime
    environment: str | None = None
    trace_name: str | None = None
    summary_anonymized: str | None = None
    pii_redacted: bool = False


class PaginatedTopicTraces(BaseModel):
    run_id: str
    topic_id: str
    facet: str | None = None
    total: int
    page: int
    limit: int
    items: list[TopicTraceItem]


class TopicsPayload(BaseModel):
    """Complete Topics payload persisted per Run snapshot."""

    run_id: str
    project_id: str | None = None
    langfuse_base_url: str
    fetched_at: datetime
    window_from: datetime
    window_to: datetime
    cloud_topics_configured: bool = True
    native_coordinates_available: bool = False
    facets: dict[str, FacetResult] = Field(default_factory=dict)
    raw_rules_count: int = 0
    raw_facets_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    schema_version: str = "1.0.0"
    metadata: dict[str, Any] = Field(default_factory=dict)
