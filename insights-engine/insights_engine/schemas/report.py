"""Schemas for Insights Agent report, recommendations, and read-only Agent config snapshot."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RecommendationCategory = Literal["system_prompt", "new_tool", "harness"]
PriorityLevel = Literal["high", "medium", "low"]
ConfidenceLevel = Literal["high", "medium", "low"]


class ToolSnapshot(BaseModel):
    name: str
    enabled: bool = True
    description: str = ""
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False
    category: str = "general"


class AgentConfigSnapshot(BaseModel):
    """Read-only snapshot of the current Voice Agent configuration (no secrets/PII)."""

    agent_id: str = "care-support-voice-agent"
    config_version: str = "unknown"
    prompt_version: str = "unknown"
    prompt_sha256: str = "unknown"
    system_prompt_excerpt: str = ""
    system_prompt_length: int = 0
    llm_model: str = "unknown"
    llm_settings: dict[str, Any] = Field(default_factory=dict)
    stt_model: str = "unknown"
    tts_model: str = "unknown"
    tools: list[ToolSnapshot] = Field(default_factory=list)
    harness: dict[str, Any] = Field(default_factory=dict)
    rag: dict[str, Any] = Field(default_factory=dict)
    memory: dict[str, Any] = Field(default_factory=dict)
    safety: dict[str, Any] = Field(default_factory=dict)
    unknown_fields: list[str] = Field(default_factory=list)
    snapshot_at: datetime


class InsightsSummary(BaseModel):
    executive_summary: str
    intent_trends: list[str] = Field(default_factory=list)
    sentiment_trends: list[str] = Field(default_factory=list)
    outcome_trends: list[str] = Field(default_factory=list)
    key_issues: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class RecommendationItem(BaseModel):
    category: RecommendationCategory
    title: str
    priority: PriorityLevel = "medium"
    current_behavior: str
    proposed_change: str
    reason: str
    affected_trace_count: int = 0
    evidence_topic_ids: list[str] = Field(default_factory=list)
    evidence_trace_ids: list[str] = Field(default_factory=list)
    expected_effect: str
    validation_method: str
    confidence: ConfidenceLevel = "medium"
    verified_trace_count: int | None = None
    evidence_verified: bool = False
    verification_notes: list[str] = Field(default_factory=list)


class InsightsReport(BaseModel):
    run_id: str
    status: Literal["completed", "partial", "failed"] = "completed"
    model: str
    generated_at: datetime
    summary: InsightsSummary
    recommendations: list[RecommendationItem] = Field(default_factory=list)
    config_snapshot_at: datetime | None = None
    config_drift_note: str | None = None
    tool_calls_used: int = 0
    iterations_used: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    warnings: list[str] = Field(default_factory=list)
    schema_version: str = "1.0.0"
