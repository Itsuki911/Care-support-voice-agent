"""Strictly scoped, read-only analytics tools for the Insights Agent (Spec Section 8.2).

Security guarantees:
- Scoped to a single `run_id` — cannot access other runs, arbitrary SQL, or external services.
- All text outputs are pre-anonymized and length-capped with untrusted-data framing.
- Enforces a hard maximum tool call counter per report generation.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from insights_engine.preprocessing.pii import get_anonymizer
from insights_engine.schemas.report import AgentConfigSnapshot
from insights_engine.schemas.topics import NormalizedAssignment, TopicsPayload


class ToolBudgetExceededError(RuntimeError):
    pass


class ScopedAnalyticsToolbox:
    """Provides the 5 read-only tools bound to a single Run snapshot."""

    def __init__(
        self,
        *,
        run_id: str,
        payload: TopicsPayload,
        assignments: list[NormalizedAssignment],
        config_snapshot: AgentConfigSnapshot,
        max_tool_calls: int = 6,
    ) -> None:
        self.run_id = run_id
        self.payload = payload
        self.assignments = assignments
        self.config_snapshot = config_snapshot
        self.max_tool_calls = max_tool_calls
        self.calls_used = 0
        self._anonymizer = get_anonymizer()

    def _consume_budget(self) -> None:
        if self.calls_used >= self.max_tool_calls:
            raise ToolBudgetExceededError(
                f"Tool call budget exceeded ({self.max_tool_calls}). Summarize using already gathered evidence."
            )
        self.calls_used += 1

    def get_analysis_overview(self) -> dict[str, Any]:
        self._consume_budget()
        facets_summary = {}
        for name, fr in self.payload.facets.items():
            facets_summary[name] = {
                "status": fr.status,
                "valid_trace_count": fr.valid_trace_count,
                "assigned_trace_count": fr.assigned_trace_count,
                "unassigned_trace_count": fr.unassigned_trace_count,
                "missing_count": fr.missing_count,
                "topic_count": len(fr.topics),
                "coordinate_source": fr.coordinate_source,
                "denominator_note": fr.denominator_note,
            }
        return {
            "run_id": self.run_id,
            "window_from": self.payload.window_from.isoformat(),
            "window_to": self.payload.window_to.isoformat(),
            "cloud_topics_configured": self.payload.cloud_topics_configured,
            "facets": facets_summary,
            "warnings": self.payload.warnings[:5],
        }

    def get_facet_topics(self, facet: str, limit: int = 15) -> dict[str, Any]:
        self._consume_budget()
        limit = max(1, min(limit, 25))
        fr = self.payload.facets.get(facet.lower())
        if not fr:
            return {"error": f"Unknown facet: {facet}", "available_facets": sorted(self.payload.facets.keys())}
        return {
            "facet": fr.facet,
            "valid_trace_count": fr.valid_trace_count,
            "assigned_trace_count": fr.assigned_trace_count,
            "unassigned_trace_count": fr.unassigned_trace_count,
            "status_breakdown": fr.status_breakdown.model_dump(),
            "topics": [
                {
                    "topic_id": t.topic_id,
                    "label": self._anonymizer.sanitize_for_llm(t.label, max_chars=120),
                    "description": self._anonymizer.sanitize_for_llm(t.description, max_chars=240),
                    "trace_count": t.trace_count,
                    "ratio": t.ratio,
                    "representative_trace_ids": t.representative_trace_ids[:5],
                }
                for t in fr.topics[:limit]
            ],
        }

    def get_topic_examples(self, topic_id: str, limit: int = 5) -> dict[str, Any]:
        self._consume_budget()
        limit = max(1, min(limit, 10))
        matches = [a for a in self.assignments if a.topic_id == topic_id]
        if not matches:
            return {"topic_id": topic_id, "examples": [], "note": "該当トピックのTraceが見つかりません。"}
        return {
            "topic_id": topic_id,
            "total_matching_traces": len({m.trace_id for m in matches}),
            "examples": [
                {
                    "trace_id": m.trace_id,
                    "facet": m.facet,
                    "status": m.status,
                    "timestamp": m.timestamp.isoformat(),
                    "summary": self._anonymizer.sanitize_for_llm(m.summary_anonymized, max_chars=360),
                }
                for m in matches[:limit]
            ],
        }

    def get_trace_detail(self, trace_id: str) -> dict[str, Any]:
        self._consume_budget()
        matches = [a for a in self.assignments if a.trace_id == trace_id]
        if not matches:
            return {"trace_id": trace_id, "found": False}
        return {
            "trace_id": trace_id,
            "found": True,
            "environment": matches[0].environment,
            "timestamp": matches[0].timestamp.isoformat(),
            "facets": [
                {
                    "facet": m.facet,
                    "status": m.status,
                    "topic_id": m.topic_id,
                    "topic_label": m.topic_label,
                    "summary": self._anonymizer.sanitize_for_llm(m.summary_anonymized, max_chars=400),
                }
                for m in matches
            ],
        }

    def get_agent_config(self) -> dict[str, Any]:
        self._consume_budget()
        snap = self.config_snapshot
        return {
            "agent_id": snap.agent_id,
            "config_version": snap.config_version,
            "prompt_version": snap.prompt_version,
            "prompt_sha256": snap.prompt_sha256,
            "system_prompt_excerpt": snap.system_prompt_excerpt[:1000],
            "llm_model": snap.llm_model,
            "stt_model": snap.stt_model,
            "tts_model": snap.tts_model,
            "enabled_tools": [t.model_dump() for t in snap.tools if t.enabled],
            "disabled_tools": [t.name for t in snap.tools if not t.enabled],
            "harness": snap.harness,
            "rag": snap.rag,
            "memory": snap.memory,
            "safety": snap.safety,
            "unknown_fields": snap.unknown_fields,
            "snapshot_at": snap.snapshot_at.isoformat(),
        }

    def as_langchain_tools(self) -> list[StructuredTool]:
        class _EmptyInput(BaseModel):
            pass

        class _FacetInput(BaseModel):
            facet: str = Field(description="Facet name: intent, sentiment, outcome, or issues")
            limit: int = Field(default=15, ge=1, le=25)

        class _TopicExamplesInput(BaseModel):
            topic_id: str = Field(description="Topic stable ID from get_facet_topics")
            limit: int = Field(default=5, ge=1, le=10)

        class _TraceDetailInput(BaseModel):
            trace_id: str = Field(description="Trace ID from topic examples")

        def _wrap(fn):
            def _runner(**kwargs: Any) -> str:
                try:
                    return json.dumps(fn(**kwargs), ensure_ascii=False)
                except ToolBudgetExceededError as exc:
                    return json.dumps({"error": str(exc)}, ensure_ascii=False)
            return _runner

        return [
            StructuredTool.from_function(
                func=_wrap(self.get_analysis_overview),
                name="get_analysis_overview",
                description="Runの概要、4観点ごとの有効件数・割当数・未割当数・欠損数を取得する。",
                args_schema=_EmptyInput,
            ),
            StructuredTool.from_function(
                func=_wrap(self.get_facet_topics),
                name="get_facet_topics",
                description="指定した観点（intent/sentiment/outcome/issues）のトピック一覧・件数・割合・説明を取得する。",
                args_schema=_FacetInput,
            ),
            StructuredTool.from_function(
                func=_wrap(self.get_topic_examples),
                name="get_topic_examples",
                description="指定したtopic_idの匿名化済み代表Trace一覧を取得する。",
                args_schema=_TopicExamplesInput,
            ),
            StructuredTool.from_function(
                func=_wrap(self.get_trace_detail),
                name="get_trace_detail",
                description="指定したtrace_idの4観点すべての匿名化済み要約と割当を取得する。",
                args_schema=_TraceDetailInput,
            ),
            StructuredTool.from_function(
                func=_wrap(self.get_agent_config),
                name="get_agent_config",
                description="現行Agentのシステムプロンプト・有効Tool一覧・Harness/RAG/Memory設定スナップショットを取得する。",
                args_schema=_EmptyInput,
            ),
        ]
