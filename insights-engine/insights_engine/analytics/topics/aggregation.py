"""Polars-based aggregation for Langfuse Topics results."""

from __future__ import annotations

from datetime import datetime

import polars as pl

from insights_engine.analytics.topics.sdk_adapter import TopicsSyncBundle
from insights_engine.schemas.topics import (
    FacetResult,
    NormalizedAssignment,
    ProjectionMeta,
    RawTopic,
    ScatterPoint,
    TopicItem,
    TopicStatusBreakdown,
)


def _deterministic_sample(points: list[ScatterPoint], limit: int) -> list[ScatterPoint]:
    if len(points) <= limit:
        return points
    ordered = sorted(points, key=lambda p: (p.topic_id or "", p.trace_id))
    step = len(ordered) / limit
    return [ordered[int(i * step)] for i in range(limit)]


def aggregate_facet(
    *,
    run_id: str,
    facet: str,
    assignments: list[NormalizedAssignment],
    raw_topics: list[RawTopic],
    bundle: TopicsSyncBundle,
    coords: dict[str, tuple[float, float]],
    projection_meta: ProjectionMeta,
    window_from: datetime,
    window_to: datetime,
    max_scatter_points: int = 500,
    cloud_topics_configured: bool = True,
) -> FacetResult:
    """Aggregate unique trace counts, ratios, representatives, and scatter points with Polars."""

    facet_assignments = [a for a in assignments if a.facet == facet]
    topic_meta_by_id = {
        t.stable_id: t
        for t in raw_topics
        if (t.facet_name.strip().lower() == facet or t.facet_id == facet)
    }

    if not facet_assignments:
        status = "empty" if cloud_topics_configured else "awaiting_cloud_topics"
        scope_note = (
            "Langfuse Cloud UIでTopicsルールおよび4観点が未設定、または解析待機中です。"
            if not cloud_topics_configured
            else "指定期間内に取得可能な割当・要約データがありません。"
        )
        return FacetResult(
            run_id=run_id,
            map_id=None,
            facet=facet,
            fetched_at=bundle.fetched_at,
            from_timestamp=window_from,
            to_timestamp=window_to,
            valid_trace_count=0,
            assigned_trace_count=0,
            unassigned_trace_count=0,
            missing_count=0,
            denominator_note="有効Trace数 0 件",
            scope_note=scope_note,
            status_breakdown=TopicStatusBreakdown(),
            topics=[],
            points=[],
            coordinate_source="unavailable",
            projection=ProjectionMeta(coordinate_source="unavailable", reason=scope_note),
            status=status,
        )

    # Deduplicate by unique trace_id via Polars
    rows = [
        {
            "trace_id": a.trace_id,
            "topic_id": a.topic_id,
            "topic_label": a.topic_label,
            "map_id": a.map_id,
            "status": a.status,
            "summary_anonymized": a.summary_anonymized,
            "timestamp": a.timestamp.isoformat(),
        }
        for a in facet_assignments
    ]
    df = pl.DataFrame(rows).unique(subset=["trace_id"], keep="last")

    valid_trace_count = df.height
    assigned_df = df.filter((pl.col("status") == "assigned") & pl.col("topic_id").is_not_null())
    assigned_trace_count = assigned_df.height
    unassigned_trace_count = valid_trace_count - assigned_trace_count

    status_counts_raw = dict(
        df.group_by("status").len().iter_rows()
    )
    missing_summary = df.filter(
        pl.col("summary_anonymized").is_null() | (pl.col("summary_anonymized") == "")
    ).height

    breakdown = TopicStatusBreakdown(
        assigned=int(status_counts_raw.get("assigned", 0)),
        outlier=int(status_counts_raw.get("outlier", 0)),
        awaiting_map=int(status_counts_raw.get("awaiting_map", 0)),
        not_applicable=int(status_counts_raw.get("not_applicable", 0)),
        insufficient_input=int(status_counts_raw.get("insufficient_input", 0)),
        empty_input=int(status_counts_raw.get("empty_input", 0)),
        input_too_large=int(status_counts_raw.get("input_too_large", 0)),
        unassigned=int(status_counts_raw.get("unassigned", 0))
        + int(status_counts_raw.get("unknown", 0)),
        missing_summary=int(missing_summary),
    )

    # Group assigned traces by topic_id via Polars
    topics: list[TopicItem] = []
    if assigned_trace_count > 0:
        grouped = (
            assigned_df.group_by("topic_id")
            .agg(
                pl.col("trace_id").n_unique().alias("trace_count"),
                pl.col("topic_label").drop_nulls().first().alias("topic_label"),
                pl.col("trace_id").head(5).alias("rep_trace_ids"),
                pl.col("summary_anonymized").head(5).alias("rep_summaries"),
            )
            .sort("trace_count", descending=True)
        )
        denominator = max(valid_trace_count, 1)
        for row in grouped.iter_rows(named=True):
            tid = str(row["topic_id"])
            meta = topic_meta_by_id.get(tid)
            label = (meta.name if meta else None) or row["topic_label"] or tid
            description = (meta.description if meta and meta.description else "")
            rep_ids = [str(x) for x in (row["rep_trace_ids"] or [])]
            rep_sums_raw = row["rep_summaries"] or []
            reps: list[dict[str, str]] = []
            for idx, r_tid in enumerate(rep_ids[:3]):
                s_text = rep_sums_raw[idx] if idx < len(rep_sums_raw) and rep_sums_raw[idx] else ""
                reps.append({"trace_id": r_tid, "summary": str(s_text)[:240]})
            topics.append(
                TopicItem(
                    topic_id=tid,
                    label=str(label),
                    description=description,
                    trace_count=int(row["trace_count"]),
                    ratio=round(int(row["trace_count"]) / denominator, 4),
                    representative_trace_ids=rep_ids,
                    representative_summaries=reps,
                    cloud_trace_count=meta.trace_count if meta else None,
                )
            )

    # Build scatter points (all points first, then deterministic display sampling if needed)
    all_points: list[ScatterPoint] = []
    if projection_meta.coordinate_source != "unavailable" and coords:
        by_trace = {a.trace_id: a for a in facet_assignments}
        for trace_id, (x, y) in coords.items():
            a = by_trace.get(trace_id)
            if not a:
                continue
            label = a.topic_label or ("未割当" if a.status != "assigned" else (a.topic_id or "未割当"))
            all_points.append(
                ScatterPoint(
                    trace_id=trace_id,
                    topic_id=a.topic_id,
                    topic_label=label,
                    x=x,
                    y=y,
                    summary_excerpt=(a.summary_anonymized or "")[:180],
                    timestamp=a.timestamp,
                    status=a.status,
                )
            )

    sampled_points = _deterministic_sample(all_points, max_scatter_points)
    final_proj = projection_meta.model_copy(
        update={
            "total_points": len(all_points),
            "displayed_points": len(sampled_points),
            "sampled": len(all_points) > len(sampled_points),
        }
    )

    map_ids = [a.map_id for a in facet_assignments if a.map_id]
    primary_map_id = map_ids[0] if map_ids else None
    missing_count = (
        breakdown.empty_input + breakdown.insufficient_input + breakdown.input_too_large
    )
    denominator_note = (
        f"分母: 取得可能な有効Trace {valid_trace_count} 件"
        f"（割当済 {assigned_trace_count} / 未割当・その他 {unassigned_trace_count}）"
    )
    scope_note = (
        f"取得範囲: {window_from.strftime('%Y-%m-%d')} 〜 {window_to.strftime('%Y-%m-%d')} UTC の公開Topics API同期結果"
    )

    return FacetResult(
        run_id=run_id,
        map_id=primary_map_id,
        facet=facet,
        fetched_at=bundle.fetched_at,
        from_timestamp=window_from,
        to_timestamp=window_to,
        valid_trace_count=valid_trace_count,
        assigned_trace_count=assigned_trace_count,
        unassigned_trace_count=unassigned_trace_count,
        missing_count=missing_count,
        denominator_note=denominator_note,
        scope_note=scope_note,
        status_breakdown=breakdown,
        topics=topics,
        points=sampled_points,
        coordinate_source=final_proj.coordinate_source,
        projection=final_proj,
        status="ready",
    )
