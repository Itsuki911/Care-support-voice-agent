"""FastAPI routes for the Insights Engine (Spec Section 10)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status

from insights_engine.schemas.common import CreateRunRequest, RunRecord, RunStatus
from insights_engine.schemas.topics import PaginatedTopicTraces, TopicTraceItem

router = APIRouter(prefix="/insights", tags=["insights"])


def _svc(request: Request) -> Any:
    return request.app.state.services


@router.get("/config")
async def get_insights_config(request: Request) -> dict[str, Any]:
    svc = _svc(request)
    connection = await svc.adapter.check_connection()
    return {
        "settings": svc.settings.public_summary(),
        "langfuse": connection,
        "modules": svc.registry.list_modules(),
        "coordinate_probe": {
            "native_coordinates_supported_by_public_api": False,
            "verified_at": "2026-11-30",
            "note": "Langfuse公開OpenAPI (/api/public/unstable/topics, topic-summaries, topic-assignments) に座標フィールドが存在しないことを実測確認済み。条件付きEmbedding+UMAPをフォールバックとして使用します。",
        },
        "hobby_plan_notice": {
            "monthly_units_limit": 50000,
            "retention_days": 30,
            "units_per_trace_4_facets": 4,
            "guidance": "Cloud Hobby枠（月50,000 units / 30日保持）を超過しないよう、Cloud UIのフィルタ・サンプリング設定を活用し初期100 Traceから検証してください。",
        },
    }


@router.post("/runs", response_model=RunRecord, status_code=status.HTTP_202_ACCEPTED)
async def create_insights_run(body: CreateRunRequest, request: Request) -> RunRecord:
    svc = _svc(request)
    now = datetime.now(timezone.utc)
    to_ts = body.to_timestamp or now
    from_ts = body.from_timestamp or (to_ts - timedelta(days=7))
    if from_ts.tzinfo is None:
        from_ts = from_ts.replace(tzinfo=timezone.utc)
    if to_ts.tzinfo is None:
        to_ts = to_ts.replace(tzinfo=timezone.utc)
    if from_ts >= to_ts:
        raise HTTPException(status_code=400, detail="from_timestamp は to_timestamp より前である必要があります。")
    if (to_ts - from_ts).days > 366:
        raise HTTPException(status_code=400, detail="指定期間は366日以内にしてください。")

    # Prevent duplicate concurrent runs for identical window & scope
    resolved_agent_id = body.agent_id or "care-support-voice-agent"
    duplicate = svc.repo.find_active_duplicate(from_ts, to_ts, resolved_agent_id, body.environment)
    if duplicate is not None:
        return duplicate

    run_id = f"ins_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    record = RunRecord(
        run_id=run_id,
        analysis_type="topics",
        status=RunStatus.QUEUED,
        progress_message="実行キューに登録されました。",
        from_timestamp=from_ts,
        to_timestamp=to_ts,
        agent_id=resolved_agent_id,
        environment=body.environment,
        report_status="pending" if body.generate_report else "skipped",
        created_at=now,
        updated_at=now,
    )
    svc.repo.create_run(
        record,
        {
            "facets": body.facets,
            "generate_report": body.generate_report,
            "max_traces": min(body.max_traces, svc.settings.max_traces_per_run),
        },
    )
    svc.worker.notify()
    return record


@router.get("/runs", response_model=list[RunRecord])
async def list_insights_runs(
    request: Request,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[RunRecord]:
    return _svc(request).repo.list_runs(limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=RunRecord)
async def get_insights_run(run_id: str, request: Request) -> RunRecord:
    record = _svc(request).repo.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    return record


@router.get("/runs/{run_id}/topics")
async def get_run_topics(
    run_id: str,
    request: Request,
    facet: str | None = Query(default=None),
) -> dict[str, Any]:
    svc = _svc(request)
    record = svc.repo.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    payload = svc.repo.get_topics_payload(run_id)
    if not payload:
        return {
            "run_id": run_id,
            "status": record.status.value,
            "ready": False,
            "message": record.progress_message or "Topicsデータはまだ準備中です。",
            "facets": {},
        }
    if facet:
        key = facet.strip().lower()
        fr = payload.facets.get(key)
        if not fr:
            raise HTTPException(
                status_code=404,
                detail=f"Facet '{facet}' not found in run {run_id}. Available: {sorted(payload.facets.keys())}",
            )
        return {
            "run_id": run_id,
            "status": record.status.value,
            "ready": True,
            "project_id": payload.project_id,
            "langfuse_base_url": payload.langfuse_base_url,
            "cloud_topics_configured": payload.cloud_topics_configured,
            "native_coordinates_available": payload.native_coordinates_available,
            "warnings": payload.warnings,
            "facet": fr.model_dump(mode="json"),
        }
    return {
        "run_id": run_id,
        "status": record.status.value,
        "ready": True,
        **payload.model_dump(mode="json"),
    }


@router.get("/runs/{run_id}/topics/{topic_id}/traces", response_model=PaginatedTopicTraces)
async def get_topic_traces(
    run_id: str,
    topic_id: str,
    request: Request,
    facet: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
) -> PaginatedTopicTraces:
    svc = _svc(request)
    record = svc.repo.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    assignments = svc.repo.get_assignments(run_id)
    filtered = [
        a
        for a in assignments
        if (
            (topic_id == "__unassigned__" and (a.topic_id is None or a.status != "assigned"))
            or a.topic_id == topic_id
        )
        and (facet is None or a.facet == facet.strip().lower())
    ]
    filtered.sort(key=lambda a: a.timestamp, reverse=True)
    start = (page - 1) * limit
    slice_items = filtered[start : start + limit]
    return PaginatedTopicTraces(
        run_id=run_id,
        topic_id=topic_id,
        facet=facet,
        total=len(filtered),
        page=page,
        limit=limit,
        items=[
            TopicTraceItem(
                trace_id=a.trace_id,
                topic_id=a.topic_id,
                topic_label=a.topic_label,
                facet=a.facet,
                status=a.status,
                timestamp=a.timestamp,
                environment=a.environment,
                trace_name=a.trace_name,
                summary_anonymized=a.summary_anonymized,
                pii_redacted=a.summary_pii_redacted,
            )
            for a in slice_items
        ],
    )


@router.get("/runs/{run_id}/traces/{trace_id}")
async def get_run_trace_detail(run_id: str, trace_id: str, request: Request) -> dict[str, Any]:
    svc = _svc(request)
    record = svc.repo.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    assignments = [a for a in svc.repo.get_assignments(run_id) if a.trace_id == trace_id]
    if not assignments:
        raise HTTPException(status_code=404, detail="Trace not found in this run")
    return {
        "run_id": run_id,
        "trace_id": trace_id,
        "environment": assignments[0].environment,
        "trace_name": assignments[0].trace_name,
        "timestamp": assignments[0].timestamp.isoformat(),
        "facets": [
            {
                "facet": a.facet,
                "status": a.status,
                "topic_id": a.topic_id,
                "topic_label": a.topic_label,
                "summary_anonymized": a.summary_anonymized,
                "pii_redacted": a.summary_pii_redacted,
            }
            for a in assignments
        ],
    }


@router.get("/runs/{run_id}/report")
async def get_run_report(run_id: str, request: Request) -> dict[str, Any]:
    svc = _svc(request)
    record = svc.repo.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    report = svc.repo.get_report(run_id)
    snapshot = svc.repo.get_config_snapshot(run_id)
    return {
        "run_id": run_id,
        "run_status": record.status.value,
        "report_status": record.report_status,
        "error_code": record.error_code,
        "error_message": record.error_message,
        "report": report.model_dump(mode="json") if report else None,
        "config_snapshot": snapshot.model_dump(mode="json") if snapshot else None,
    }


@router.post("/runs/{run_id}/report/retry", response_model=RunRecord, status_code=status.HTTP_202_ACCEPTED)
async def retry_run_report(run_id: str, request: Request) -> RunRecord:
    svc = _svc(request)
    record = svc.repo.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    if not record.has_topics or svc.repo.get_topics_payload(run_id) is None:
        raise HTTPException(
            status_code=409,
            detail="Topicsデータが未取得のためレポートのみ再生成できません。新規Runを実行してください。",
        )
    updated = svc.repo.update_run(
        run_id,
        status=RunStatus.GENERATING_REPORT,
        report_status="running",
        progress_message="レポート再生成をキューに登録しました。",
        error_code=None,
        error_message=None,
    )
    assert updated is not None
    svc.worker.enqueue_report_retry(run_id)
    return updated


@router.get("/costs")
async def list_insights_costs(
    request: Request,
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    reports = _svc(request).repo.list_reports(limit=limit)
    entries = [
        {
            "run_id": r.run_id,
            "generated_at": r.generated_at.isoformat(),
            "model": r.model,
            "status": r.status,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
            "cost_usd": r.cost_usd,
        }
        for r in reports
    ]
    return {"entries": entries}
