"""TopicsAnalyticsModule implementing the extensible AnalyticsModule protocol."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from insights_engine.analytics.base import AnalyticsToolSpec
from insights_engine.analytics.topics.aggregation import aggregate_facet
from insights_engine.analytics.topics.normalization import normalize_bundle
from insights_engine.analytics.topics.projection import EmbedderFn, project_facet_coordinates
from insights_engine.analytics.topics.sdk_adapter import LangfuseTopicsAdapter
from insights_engine.config import InsightsSettings
from insights_engine.preprocessing.pii import PiiAnonymizer
from insights_engine.schemas.common import AnalysisRequest, AnalysisResult, EvidenceReference
from insights_engine.schemas.topics import FacetResult, NormalizedAssignment, TopicsPayload
from insights_engine.storage.parquet_store import ParquetStore

CANONICAL_FACETS = ("intent", "sentiment", "outcome", "issues")


class TopicsAnalyticsModule:
    name: str = "topics"
    schema_version: str = "1.0.0"

    def __init__(
        self,
        settings: InsightsSettings,
        adapter: LangfuseTopicsAdapter,
        parquet_store: ParquetStore,
        *,
        anonymizer: PiiAnonymizer | None = None,
        embedder_override: EmbedderFn | None = None,
    ) -> None:
        self.settings = settings
        self.adapter = adapter
        self.parquet_store = parquet_store
        self.anonymizer = anonymizer
        self.embedder_override = embedder_override

    async def analyze_with_artifacts(
        self,
        request: AnalysisRequest,
        *,
        on_stage: Callable[[str, str], None] | None = None,
    ) -> tuple[AnalysisResult, TopicsPayload, list[NormalizedAssignment]]:
        if on_stage:
            on_stage("syncing", "Langfuse Cloud 公開Topics APIからデータを取得中...")

        bundle = await self.adapter.sync_topics(
            from_timestamp=request.window.from_timestamp,
            to_timestamp=request.window.to_timestamp,
            max_traces=request.max_traces,
            environment=request.environment,
        )

        # Persist minimal Bronze metadata
        self.parquet_store.save_bronze(
            request.run_id,
            "sync_meta",
            {
                "project_id": bundle.project_id,
                "fetched_at": bundle.fetched_at.isoformat(),
                "facets_count": len(bundle.facets),
                "rules_count": len(bundle.rules),
                "topics_count": len(bundle.topics),
                "summaries_count": len(bundle.summaries),
                "assignments_count": len(bundle.assignments),
            },
        )

        cloud_configured = bool(
            bundle.facets or bundle.rules or bundle.topics or bundle.assignments or bundle.summaries
        )

        if on_stage:
            on_stage("normalizing", "Topics・要約・割当を正規化および匿名化中...")

        assignments = normalize_bundle(bundle, anonymizer=self.anonymizer)
        self.parquet_store.save_silver_assignments(request.run_id, assignments)

        target_facets = [f.lower() for f in request.facets] or list(CANONICAL_FACETS)
        # Also include any additional custom facets returned by Cloud
        discovered = {a.facet for a in assignments}
        for d in sorted(discovered):
            if d not in target_facets and d != "unknown":
                target_facets.append(d)

        if on_stage:
            on_stage("projecting_if_needed", "散布図座標（native確認・必要時UMAP）とPolars集計を実行中...")

        facet_results: dict[str, FacetResult] = {}
        native_available = False
        evidence_refs: list[EvidenceReference] = []

        for facet in target_facets:
            f_assignments = [a for a in assignments if a.facet == facet]
            coords, proj_meta = await project_facet_coordinates(
                facet,
                f_assignments,
                settings=self.settings,
                parquet_store=self.parquet_store,
                embedder_override=self.embedder_override,
            )
            if proj_meta.coordinate_source == "native":
                native_available = True

            facet_res = aggregate_facet(
                run_id=request.run_id,
                facet=facet,
                assignments=assignments,
                raw_topics=bundle.topics,
                bundle=bundle,
                coords=coords,
                projection_meta=proj_meta,
                window_from=request.window.from_timestamp,
                window_to=request.window.to_timestamp,
                max_scatter_points=self.settings.max_scatter_points,
                cloud_topics_configured=cloud_configured,
            )
            facet_results[facet] = facet_res
            for t in facet_res.topics[:10]:
                evidence_refs.append(EvidenceReference(kind="topic", id=t.topic_id, label=t.label))

        unique_traces = {a.trace_id for a in assignments}
        assigned_traces = {a.trace_id for a in assignments if a.status == "assigned" and a.topic_id}
        missing_traces = sum(fr.missing_count for fr in facet_results.values())

        warnings = list(bundle.warnings)
        if not cloud_configured:
            warnings.append(
                "Langfuse Cloud上でTopicsのFacet/Ruleが未設定または未解析のため、取得データが空です。Cloud UIからTopicsを有効化してください。"
            )

        payload = TopicsPayload(
            run_id=request.run_id,
            project_id=bundle.project_id,
            langfuse_base_url=self.settings.langfuse_base_url,
            fetched_at=bundle.fetched_at,
            window_from=request.window.from_timestamp,
            window_to=request.window.to_timestamp,
            cloud_topics_configured=cloud_configured,
            native_coordinates_available=native_available,
            facets=facet_results,
            raw_rules_count=len(bundle.rules),
            raw_facets_count=len(bundle.facets),
            warnings=warnings,
            schema_version=self.schema_version,
        )

        result = AnalysisResult(
            run_id=request.run_id,
            analysis_type=self.name,
            schema_version=self.schema_version,
            window=request.window,
            status="ready" if cloud_configured else "awaiting_upstream",
            total_traces=len(unique_traces),
            analyzed_traces=len(assigned_traces),
            unassigned_traces=max(len(unique_traces) - len(assigned_traces), 0),
            missing_traces=missing_traces,
            evidence_refs=evidence_refs,
            warnings=warnings,
            payload={"facets": list(facet_results.keys()), "cloud_topics_configured": cloud_configured},
            created_at=datetime.now(timezone.utc),
        )
        return result, payload, assignments

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        result, _, _ = await self.analyze_with_artifacts(request)
        return result

    def get_tools(self) -> list[AnalyticsToolSpec]:
        return []
