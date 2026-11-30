"""Conditional 2D scatter coordinate projection (native-first, local UMAP fallback).

Design rules (Spec Section 7.1):
1. Prefer native coordinates from Langfuse public API if available.
2. Only when native coordinates are unavailable, embed anonymized facet summaries and run UMAP.
3. Cache UMAP outputs by (facet, provider, model, n_neighbors, seed, input_hash) in Parquet.
4. Never re-cluster (preserve Cloud topic assignments) and gracefully return `unavailable`
   when samples are insufficient or embedding API is unreachable.
"""

from __future__ import annotations

import logging
from typing import Callable

import httpx
import numpy as np

from insights_engine.config import InsightsSettings
from insights_engine.schemas.topics import NormalizedAssignment, ProjectionMeta
from insights_engine.storage.parquet_store import ParquetStore

logger = logging.getLogger(__name__)

EmbedderFn = Callable[[list[str]], list[list[float]]]


async def _embed_via_ollama(
    texts: list[str],
    *,
    base_url: str,
    model: str,
    batch_size: int = 32,
) -> list[list[float]]:
    vectors: list[list[float]] = []
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=60.0) as client:
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await client.post("/api/embed", json={"model": model, "input": batch})
            resp.raise_for_status()
            data = resp.json()
            embs = data.get("embeddings")
            if not isinstance(embs, list) or len(embs) != len(batch):
                raise ValueError("Unexpected Ollama /api/embed response shape")
            vectors.extend(embs)
    return vectors


async def _embed_via_openai_compatible(
    texts: list[str],
    *,
    base_url: str,
    api_key: str,
    model: str,
    batch_size: int = 32,
) -> list[list[float]]:
    if not api_key:
        raise ValueError("Embedding API key is not configured")
    vectors: list[list[float]] = []
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), headers=headers, timeout=60.0) as client:
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await client.post("/embeddings", json={"model": model, "input": batch})
            resp.raise_for_status()
            data = resp.json()
            items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
            if len(items) != len(batch):
                raise ValueError("Unexpected /embeddings response length")
            vectors.extend([item["embedding"] for item in items])
    return vectors


def _run_umap_2d(vectors: np.ndarray, *, n_neighbors: int, min_dist: float, random_seed: int) -> np.ndarray:
    import umap  # Lazy import: only loaded when native coordinates are unavailable

    n_samples = vectors.shape[0]
    effective_neighbors = max(2, min(n_neighbors, n_samples - 1))
    reducer = umap.UMAP(
        n_components=2,
        n_neighbors=effective_neighbors,
        min_dist=min_dist,
        metric="cosine",
        random_state=random_seed,
    )
    coords = reducer.fit_transform(vectors)
    return np.asarray(coords, dtype=np.float64)


async def project_facet_coordinates(
    facet: str,
    assignments: list[NormalizedAssignment],
    *,
    settings: InsightsSettings,
    parquet_store: ParquetStore | None = None,
    embedder_override: EmbedderFn | None = None,
) -> tuple[dict[str, tuple[float, float]], ProjectionMeta]:
    """Return trace_id -> (x, y) coordinates and ProjectionMeta for a single facet."""

    # 1. Check native coordinates first (unless explicitly disabled)
    if settings.coordinate_source in ("auto", "native"):
        native_coords = {
            a.trace_id: (float(a.native_x), float(a.native_y))
            for a in assignments
            if a.native_x is not None and a.native_y is not None
        }
        if native_coords:
            return native_coords, ProjectionMeta(
                coordinate_source="native",
                reason="Langfuse公開APIから取得したnative座標を使用しています。",
                total_points=len(native_coords),
                displayed_points=len(native_coords),
                sampled=False,
            )
        if settings.coordinate_source == "native":
            return {}, ProjectionMeta(
                coordinate_source="unavailable",
                reason="公開Topics APIにnative座標が含まれていません（実測確認済み）。",
            )

    if settings.coordinate_source == "unavailable" or settings.embedding_provider == "none":
        return {}, ProjectionMeta(
            coordinate_source="unavailable",
            reason="設定により散布図投影が無効化されています。Treemapのみ表示します。",
        )

    # 2. Prepare anonymized summaries for conditional local UMAP
    items: list[tuple[str, str]] = []
    seen: set[str] = set()
    for a in assignments:
        if a.trace_id in seen:
            continue
        text = (a.summary_anonymized or a.topic_label or "").strip()
        if text:
            items.append((a.trace_id, text))
            seen.add(a.trace_id)

    if len(items) < settings.min_umap_samples:
        return {}, ProjectionMeta(
            coordinate_source="unavailable",
            reason=f"散布図生成には最低{settings.min_umap_samples}件の要約が必要です（現在 {len(items)} 件）。Treemapのみ表示します。",
        )

    input_hash = ParquetStore.compute_projection_hash(
        facet=facet,
        embedding_provider=settings.embedding_provider,
        embedding_model=settings.embedding_model,
        n_neighbors=settings.umap_n_neighbors,
        random_seed=settings.umap_random_seed,
        items=items,
    )

    # 3. Check Parquet projection cache
    if parquet_store is not None:
        cached = parquet_store.load_projection_cache(input_hash)
        if cached:
            return cached, ProjectionMeta(
                coordinate_source="local_umap",
                reason="公開APIに座標がないため、匿名化済み要約のEmbedding + UMAPで独自投影しました（キャッシュ利用）。Langfuse UI上の座標とは一致しない場合があります。",
                embedding_provider=settings.embedding_provider,
                embedding_model=settings.embedding_model,
                umap_n_neighbors=min(settings.umap_n_neighbors, len(items) - 1),
                umap_random_seed=settings.umap_random_seed,
                input_hash=input_hash,
                total_points=len(cached),
                displayed_points=len(cached),
                sampled=False,
            )

    # 4. Compute embeddings & UMAP 2D
    texts = [t for _, t in items]
    try:
        if embedder_override is not None:
            raw_vectors = embedder_override(texts)
        elif settings.embedding_provider == "ollama":
            raw_vectors = await _embed_via_ollama(
                texts,
                base_url=settings.ollama_base_url,
                model=settings.embedding_model,
                batch_size=settings.embedding_batch_size,
            )
        else:
            raw_vectors = await _embed_via_openai_compatible(
                texts,
                base_url=settings.llm_base_url,
                api_key=settings.openrouter_api_key,
                model=settings.embedding_model,
                batch_size=settings.embedding_batch_size,
            )
        matrix = np.asarray(raw_vectors, dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[0] != len(items):
            raise ValueError("Invalid embedding matrix shape")
        coords_2d = _run_umap_2d(
            matrix,
            n_neighbors=settings.umap_n_neighbors,
            min_dist=settings.umap_min_dist,
            random_seed=settings.umap_random_seed,
        )
    except Exception as exc:
        logger.warning("Local UMAP projection failed for facet %s: %s", facet, exc)
        return {}, ProjectionMeta(
            coordinate_source="unavailable",
            reason=f"独自UMAP投影を実行できませんでした（{type(exc).__name__}）。Treemapのみ表示します。",
            embedding_provider=settings.embedding_provider,
            embedding_model=settings.embedding_model,
        )

    coords_map = {
        items[idx][0]: (round(float(coords_2d[idx, 0]), 4), round(float(coords_2d[idx, 1]), 4))
        for idx in range(len(items))
    }

    if parquet_store is not None:
        parquet_store.save_projection_cache(
            input_hash,
            coords_map,
            {
                "facet": facet,
                "embedding_provider": settings.embedding_provider,
                "embedding_model": settings.embedding_model,
                "umap_n_neighbors": settings.umap_n_neighbors,
                "umap_random_seed": settings.umap_random_seed,
                "count": len(coords_map),
            },
        )

    return coords_map, ProjectionMeta(
        coordinate_source="local_umap",
        reason="公開APIに座標がないため、匿名化済み要約のEmbedding + UMAPで独自投影しました。Langfuse UI上の座標とは一致しない場合があります。",
        embedding_provider=settings.embedding_provider,
        embedding_model=settings.embedding_model,
        umap_n_neighbors=min(settings.umap_n_neighbors, len(items) - 1),
        umap_random_seed=settings.umap_random_seed,
        input_hash=input_hash,
        total_points=len(coords_map),
        displayed_points=len(coords_map),
        sampled=False,
    )
