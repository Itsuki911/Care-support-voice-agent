from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pytest

from insights_engine.analytics.topics.aggregation import aggregate_facet
from insights_engine.analytics.topics.normalization import normalize_bundle
from insights_engine.analytics.topics.projection import project_facet_coordinates
from insights_engine.analytics.topics.sdk_adapter import (
    LangfuseAuthError,
    LangfuseTopicsAdapter,
)
from insights_engine.config import InsightsSettings
from insights_engine.preprocessing.pii import PiiAnonymizer
from insights_engine.storage.parquet_store import ParquetStore


def _make_settings(tmp_path: Path) -> InsightsSettings:
    return InsightsSettings(
        langfuse_base_url="https://jp.cloud.langfuse.com",
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        data_dir=tmp_path / "data",
        coordinate_source="auto",
        embedding_provider="ollama",
        embedding_model="embeddinggemma-2:270m",
        umap_n_neighbors=3,
        umap_random_seed=42,
        min_umap_samples=4,
    )


@pytest.mark.asyncio
async def test_adapter_sync_paging_429_and_self_trace_exclusion(tmp_path: Path):
    now = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)
    calls = {"summaries": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/public/projects":
            return httpx.Response(200, json={"data": [{"id": "proj_1", "name": "Test"}]})
        if path == "/api/public/unstable/topic-facets":
            return httpx.Response(
                200,
                json={"data": [{"id": "f_issues", "name": "Issues", "active": True}], "meta": {"page": 1, "totalPages": 1}},
            )
        if path == "/api/public/unstable/topic-rules":
            return httpx.Response(200, json={"data": [{"id": "rule_1", "name": "default"}], "meta": {"page": 1, "totalPages": 1}})
        if path == "/api/public/unstable/topics":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "stableId": "issues_01",
                            "name": "ツール実行エラー",
                            "description": "外部APIタイムアウト",
                            "facet": {"id": "f_issues", "name": "Issues", "version": 1},
                            "mapId": "map_1",
                            "traceCount": 5,
                        }
                    ],
                    "facets": [],
                    "meta": {"page": 1, "totalPages": 1},
                },
            )
        if path == "/api/public/unstable/topic-summaries":
            calls["summaries"] += 1
            if calls["summaries"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"error": "rate limit"})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "traceId": "trace_1",
                            "traceName": "voice_turn",
                            "environment": "production",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "state": "completed",
                            "summary": "山田太郎様の予定確認でエラーが発生しました。",
                        },
                        {
                            "traceId": "trace_self",
                            "traceName": "insights_agent",
                            "environment": "insights-internal",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "state": "completed",
                            "summary": "内部実行トレース",
                        },
                    ],
                    "meta": {"cursor": None},
                },
            )
        if path == "/api/public/unstable/topic-assignments":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "traceId": "trace_1",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "status": "assigned",
                            "topic": {"stableId": "issues_01", "name": "ツール実行エラー"},
                            "mapId": "map_1",
                        },
                        {
                            "traceId": "trace_self",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "status": "assigned",
                            "topic": {"stableId": "issues_01", "name": "ツール実行エラー"},
                            "mapId": "map_1",
                        },
                        {
                            "traceId": "trace_2",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "status": "outlier",
                            "topic": None,
                            "mapId": "map_1",
                        },
                    ],
                    "meta": {"cursor": None},
                },
            )
        return httpx.Response(404)

    settings = _make_settings(tmp_path)
    async with httpx.AsyncClient(
        base_url=settings.langfuse_base_url, transport=httpx.MockTransport(handler)
    ) as client:
        adapter = LangfuseTopicsAdapter(settings, http_client=client)
        bundle = await adapter.sync_topics(
            from_timestamp=now - timedelta(days=7),
            to_timestamp=now,
            max_traces=100,
        )

    assert bundle.project_id == "proj_1"
    assert calls["summaries"] == 2
    assert all(a.trace_id != "trace_self" for a in bundle.assignments)

    normalized = normalize_bundle(bundle, anonymizer=PiiAnonymizer(use_presidio=False))
    by_trace = {n.trace_id: n for n in normalized}
    assert "trace_1" in by_trace
    assert "trace_2" in by_trace
    assert by_trace["trace_1"].summary_pii_redacted is True
    assert "山田太郎様" not in (by_trace["trace_1"].summary_anonymized or "")
    assert by_trace["trace_2"].status == "outlier"


@pytest.mark.asyncio
async def test_adapter_auth_error(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    settings = _make_settings(tmp_path)
    async with httpx.AsyncClient(
        base_url=settings.langfuse_base_url, transport=httpx.MockTransport(handler)
    ) as client:
        adapter = LangfuseTopicsAdapter(settings, http_client=client)
        with pytest.raises(LangfuseAuthError):
            await adapter.sync_topics(
                from_timestamp=datetime.now(timezone.utc) - timedelta(days=1),
                to_timestamp=datetime.now(timezone.utc),
                max_traces=10,
            )


@pytest.mark.asyncio
async def test_projection_native_first_then_umap_with_cache_and_polars(tmp_path: Path):
    settings = _make_settings(tmp_path)
    parquet_store = ParquetStore(settings.data_dir)
    now = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)

    from insights_engine.analytics.topics.sdk_adapter import TopicsSyncBundle
    from insights_engine.schemas.topics import NormalizedAssignment, RawTopic

    # 1. Native coordinates take priority (UMAP not invoked)
    native_items = [
        NormalizedAssignment(
            facet="intent",
            topic_id="int_1",
            topic_label="予定確認",
            trace_id=f"t_{i}",
            timestamp=now,
            status="assigned",
            summary_anonymized=f"予定を確認したい {i}",
            native_x=float(i),
            native_y=float(i * 2),
            fetched_at=now,
        )
        for i in range(5)
    ]
    coords, meta = await project_facet_coordinates("intent", native_items, settings=settings, parquet_store=parquet_store)
    assert meta.coordinate_source == "native"
    assert len(coords) == 5

    # 2. Without native coordinates -> local UMAP + cache hit on second call
    umap_items = [item.model_copy(update={"native_x": None, "native_y": None}) for item in native_items]
    rng = np.random.default_rng(0)
    embed_calls = {"count": 0}

    def fake_embedder(texts: list[str]) -> list[list[float]]:
        embed_calls["count"] += 1
        return rng.normal(size=(len(texts), 16)).tolist()

    coords2, meta2 = await project_facet_coordinates(
        "intent", umap_items, settings=settings, parquet_store=parquet_store, embedder_override=fake_embedder
    )
    assert meta2.coordinate_source == "local_umap"
    assert len(coords2) == 5
    assert embed_calls["count"] == 1

    # Second call uses cache -> embedder not called again
    coords3, meta3 = await project_facet_coordinates(
        "intent", umap_items, settings=settings, parquet_store=parquet_store, embedder_override=fake_embedder
    )
    assert meta3.coordinate_source == "local_umap"
    assert coords3 == coords2
    assert embed_calls["count"] == 1

    # 3. Insufficient samples -> unavailable (Treemap still works)
    coords_small, meta_small = await project_facet_coordinates(
        "intent", umap_items[:2], settings=settings, parquet_store=parquet_store, embedder_override=fake_embedder
    )
    assert meta_small.coordinate_source == "unavailable"
    assert coords_small == {}

    # 4. Polars aggregation
    bundle = TopicsSyncBundle(project_id="proj_1", fetched_at=now)
    facet_res = aggregate_facet(
        run_id="run_test",
        facet="intent",
        assignments=umap_items,
        raw_topics=[RawTopic(stable_id="int_1", name="予定確認", description="スケジュール照会", facet_id="f1", facet_name="Intent", trace_count=5)],
        bundle=bundle,
        coords=coords2,
        projection_meta=meta2,
        window_from=now - timedelta(days=7),
        window_to=now,
        max_scatter_points=3,
    )
    assert facet_res.valid_trace_count == 5
    assert facet_res.assigned_trace_count == 5
    assert facet_res.topics[0].trace_count == 5
    assert facet_res.topics[0].ratio == 1.0
    assert facet_res.projection.sampled is True
    assert len(facet_res.points) == 3
