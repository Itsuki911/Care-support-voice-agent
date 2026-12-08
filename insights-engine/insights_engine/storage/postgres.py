"""Persistent PostgreSQL repository (Gold layer) + InMemory repository for tests."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from insights_engine.schemas.common import AnalysisResult, RunRecord, RunStatus
from insights_engine.schemas.report import AgentConfigSnapshot, InsightsReport
from insights_engine.schemas.topics import NormalizedAssignment, TopicsPayload

logger = logging.getLogger(__name__)

_IN_PROGRESS_STATUSES = (
    RunStatus.QUEUED.value,
    RunStatus.SYNCING.value,
    RunStatus.NORMALIZING.value,
    RunStatus.PROJECTING_IF_NEEDED.value,
    RunStatus.GENERATING_REPORT.value,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS insights_runs (
    run_id TEXT PRIMARY KEY,
    analysis_type TEXT NOT NULL DEFAULT 'topics',
    status TEXT NOT NULL,
    progress_message TEXT NOT NULL DEFAULT '',
    from_timestamp TIMESTAMPTZ NOT NULL,
    to_timestamp TIMESTAMPTZ NOT NULL,
    agent_id TEXT,
    environment TEXT,
    project_id TEXT,
    request_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_traces INTEGER NOT NULL DEFAULT 0,
    analyzed_traces INTEGER NOT NULL DEFAULT 0,
    unassigned_traces INTEGER NOT NULL DEFAULT 0,
    failed_traces INTEGER NOT NULL DEFAULT 0,
    has_topics BOOLEAN NOT NULL DEFAULT FALSE,
    has_report BOOLEAN NOT NULL DEFAULT FALSE,
    report_status TEXT NOT NULL DEFAULT 'pending',
    error_code TEXT,
    error_message TEXT,
    warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_insights_runs_status_created
    ON insights_runs (status, created_at DESC);

CREATE TABLE IF NOT EXISTS insights_results (
    run_id TEXT PRIMARY KEY REFERENCES insights_runs(run_id) ON DELETE CASCADE,
    analysis_type TEXT NOT NULL DEFAULT 'topics',
    schema_version TEXT NOT NULL DEFAULT '1.0.0',
    result_json JSONB NOT NULL,
    topics_payload_json JSONB NOT NULL,
    assignments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS insights_reports (
    run_id TEXT PRIMARY KEY REFERENCES insights_runs(run_id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    model TEXT NOT NULL,
    report_json JSONB NOT NULL,
    generated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS insights_config_snapshots (
    run_id TEXT PRIMARY KEY REFERENCES insights_runs(run_id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL,
    snapshot_json JSONB NOT NULL,
    snapshot_at TIMESTAMPTZ NOT NULL
);
"""


class InsightsRepository(Protocol):
    def init_schema(self) -> None: ...
    def close(self) -> None: ...
    def create_run(self, record: RunRecord, request_payload: dict[str, Any]) -> RunRecord: ...
    def get_run(self, run_id: str) -> RunRecord | None: ...
    def get_run_request_payload(self, run_id: str) -> dict[str, Any]: ...
    def list_runs(self, limit: int = 50, offset: int = 0) -> list[RunRecord]: ...
    def find_active_duplicate(
        self,
        from_timestamp: datetime,
        to_timestamp: datetime,
        agent_id: str | None,
        environment: str | None,
    ) -> RunRecord | None: ...
    def update_run(self, run_id: str, **fields: Any) -> RunRecord | None: ...
    def claim_next_queued_run(self) -> tuple[RunRecord, dict[str, Any]] | None: ...
    def recover_interrupted_runs(self) -> int: ...
    def save_topics_result(
        self,
        run_id: str,
        result: AnalysisResult,
        payload: TopicsPayload,
        assignments: list[NormalizedAssignment],
    ) -> None: ...
    def get_topics_payload(self, run_id: str) -> TopicsPayload | None: ...
    def get_assignments(self, run_id: str) -> list[NormalizedAssignment]: ...
    def save_config_snapshot(self, run_id: str, snapshot: AgentConfigSnapshot) -> None: ...
    def get_config_snapshot(self, run_id: str) -> AgentConfigSnapshot | None: ...
    def save_report(self, run_id: str, report: InsightsReport) -> None: ...
    def get_report(self, run_id: str) -> InsightsReport | None: ...
    def list_reports(self, limit: int = 200) -> list[InsightsReport]: ...


def _row_to_run(row: dict[str, Any]) -> RunRecord:
    warnings = row.get("warnings") or []
    if isinstance(warnings, str):
        warnings = json.loads(warnings)
    return RunRecord(
        run_id=row["run_id"],
        analysis_type=row["analysis_type"],
        status=RunStatus(row["status"]),
        progress_message=row["progress_message"] or "",
        from_timestamp=row["from_timestamp"],
        to_timestamp=row["to_timestamp"],
        agent_id=row["agent_id"],
        environment=row["environment"],
        project_id=row["project_id"],
        total_traces=row["total_traces"],
        analyzed_traces=row["analyzed_traces"],
        unassigned_traces=row["unassigned_traces"],
        failed_traces=row["failed_traces"],
        has_topics=row["has_topics"],
        has_report=row["has_report"],
        report_status=row["report_status"],
        error_code=row["error_code"],
        error_message=row["error_message"],
        warnings=list(warnings),
        created_at=row["created_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        updated_at=row["updated_at"],
    )


class PostgresInsightsRepository:
    """PostgreSQL-backed Gold layer & durable job state store."""

    def __init__(self, database_url: str) -> None:
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=6,
            kwargs={"row_factory": dict_row, "autocommit": False},
            open=True,
        )

    def init_schema(self) -> None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA_SQL)
            conn.commit()

    def close(self) -> None:
        self._pool.close()

    def create_run(self, record: RunRecord, request_payload: dict[str, Any]) -> RunRecord:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO insights_runs (
                        run_id, analysis_type, status, progress_message,
                        from_timestamp, to_timestamp, agent_id, environment, project_id,
                        request_payload, total_traces, analyzed_traces, unassigned_traces,
                        failed_traces, has_topics, has_report, report_status,
                        error_code, error_message, warnings,
                        created_at, started_at, completed_at, updated_at
                    ) VALUES (
                        %(run_id)s, %(analysis_type)s, %(status)s, %(progress_message)s,
                        %(from_timestamp)s, %(to_timestamp)s, %(agent_id)s, %(environment)s, %(project_id)s,
                        %(request_payload)s::jsonb, %(total_traces)s, %(analyzed_traces)s, %(unassigned_traces)s,
                        %(failed_traces)s, %(has_topics)s, %(has_report)s, %(report_status)s,
                        %(error_code)s, %(error_message)s, %(warnings)s::jsonb,
                        %(created_at)s, %(started_at)s, %(completed_at)s, %(updated_at)s
                    )
                    """,
                    {
                        **record.model_dump(),
                        "status": record.status.value,
                        "request_payload": json.dumps(request_payload, default=str),
                        "warnings": json.dumps(record.warnings, ensure_ascii=False),
                    },
                )
            conn.commit()
        return record

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM insights_runs WHERE run_id = %s", (run_id,))
                row = cur.fetchone()
        return _row_to_run(row) if row else None

    def get_run_request_payload(self, run_id: str) -> dict[str, Any]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT request_payload FROM insights_runs WHERE run_id = %s", (run_id,))
                row = cur.fetchone()
        if not row:
            return {}
        payload = row["request_payload"]
        return json.loads(payload) if isinstance(payload, str) else dict(payload or {})

    def list_runs(self, limit: int = 50, offset: int = 0) -> list[RunRecord]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM insights_runs ORDER BY created_at DESC LIMIT %s OFFSET %s",
                    (limit, offset),
                )
                rows = cur.fetchall()
        return [_row_to_run(r) for r in rows]

    def find_active_duplicate(
        self,
        from_timestamp: datetime,
        to_timestamp: datetime,
        agent_id: str | None,
        environment: str | None,
    ) -> RunRecord | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM insights_runs
                    WHERE status = ANY(%s)
                      AND from_timestamp = %s
                      AND to_timestamp = %s
                      AND COALESCE(agent_id, '') = COALESCE(%s, '')
                      AND COALESCE(environment, '') = COALESCE(%s, '')
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (list(_IN_PROGRESS_STATUSES), from_timestamp, to_timestamp, agent_id, environment),
                )
                row = cur.fetchone()
        return _row_to_run(row) if row else None

    def update_run(self, run_id: str, **fields: Any) -> RunRecord | None:
        if not fields:
            return self.get_run(run_id)
        allowed = {
            "status", "progress_message", "project_id", "total_traces", "analyzed_traces",
            "unassigned_traces", "failed_traces", "has_topics", "has_report", "report_status",
            "error_code", "error_message", "warnings", "started_at", "completed_at",
        }
        updates: dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k == "status" and isinstance(v, RunStatus):
                updates[k] = v.value
            elif k == "warnings":
                updates[k] = json.dumps(v, ensure_ascii=False)
            else:
                updates[k] = v

        set_clauses = [f"{k} = %({k})s::jsonb" if k == "warnings" else f"{k} = %({k})s" for k in updates]
        updates["run_id"] = run_id
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE insights_runs SET {', '.join(set_clauses)} WHERE run_id = %(run_id)s RETURNING *",
                    updates,
                )
                row = cur.fetchone()
            conn.commit()
        return _row_to_run(row) if row else None

    def claim_next_queued_run(self) -> tuple[RunRecord, dict[str, Any]] | None:
        now = datetime.now(timezone.utc)
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM insights_runs
                    WHERE status = %s
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """,
                    (RunStatus.QUEUED.value,),
                )
                row = cur.fetchone()
                if not row:
                    conn.commit()
                    return None
                cur.execute(
                    """
                    UPDATE insights_runs
                    SET status = %s, started_at = COALESCE(started_at, %s),
                        updated_at = %s, progress_message = 'Langfuse Topicsデータを同期中...'
                    WHERE run_id = %s
                    RETURNING *
                    """,
                    (RunStatus.SYNCING.value, now, now, row["run_id"]),
                )
                updated = cur.fetchone()
            conn.commit()
        if not updated:
            return None
        payload = updated.get("request_payload") or {}
        if isinstance(payload, str):
            payload = json.loads(payload)
        return _row_to_run(updated), dict(payload)

    def recover_interrupted_runs(self) -> int:
        now = datetime.now(timezone.utc)
        interrupted = [
            RunStatus.SYNCING.value,
            RunStatus.NORMALIZING.value,
            RunStatus.PROJECTING_IF_NEEDED.value,
            RunStatus.GENERATING_REPORT.value,
        ]
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE insights_runs
                    SET status = CASE WHEN has_topics THEN %s ELSE %s END,
                        report_status = CASE WHEN has_topics AND report_status = 'running' THEN 'failed' ELSE report_status END,
                        error_code = 'worker_interrupted',
                        error_message = 'ワーカー再起動により中断されました。再実行できます。',
                        updated_at = %s
                    WHERE status = ANY(%s)
                    """,
                    (RunStatus.PARTIAL_FAILED.value, RunStatus.FAILED.value, now, interrupted),
                )
                count = cur.rowcount
            conn.commit()
        return count

    def save_topics_result(
        self,
        run_id: str,
        result: AnalysisResult,
        payload: TopicsPayload,
        assignments: list[NormalizedAssignment],
    ) -> None:
        now = datetime.now(timezone.utc)
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO insights_results (
                        run_id, analysis_type, schema_version, result_json,
                        topics_payload_json, assignments_json, created_at
                    ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        result_json = EXCLUDED.result_json,
                        topics_payload_json = EXCLUDED.topics_payload_json,
                        assignments_json = EXCLUDED.assignments_json
                    """,
                    (
                        run_id,
                        result.analysis_type,
                        result.schema_version,
                        result.model_dump_json(),
                        payload.model_dump_json(),
                        json.dumps([a.model_dump(mode="json") for a in assignments], ensure_ascii=False),
                        now,
                    ),
                )
            conn.commit()

    def get_topics_payload(self, run_id: str) -> TopicsPayload | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT topics_payload_json FROM insights_results WHERE run_id = %s", (run_id,))
                row = cur.fetchone()
        if not row:
            return None
        raw = row["topics_payload_json"]
        return TopicsPayload.model_validate(json.loads(raw) if isinstance(raw, str) else raw)

    def get_assignments(self, run_id: str) -> list[NormalizedAssignment]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT assignments_json FROM insights_results WHERE run_id = %s", (run_id,))
                row = cur.fetchone()
        if not row:
            return []
        raw = row["assignments_json"]
        items = json.loads(raw) if isinstance(raw, str) else (raw or [])
        return [NormalizedAssignment.model_validate(x) for x in items]

    def save_config_snapshot(self, run_id: str, snapshot: AgentConfigSnapshot) -> None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO insights_config_snapshots (run_id, agent_id, snapshot_json, snapshot_at)
                    VALUES (%s, %s, %s::jsonb, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        snapshot_json = EXCLUDED.snapshot_json,
                        snapshot_at = EXCLUDED.snapshot_at
                    """,
                    (run_id, snapshot.agent_id, snapshot.model_dump_json(), snapshot.snapshot_at),
                )
            conn.commit()

    def get_config_snapshot(self, run_id: str) -> AgentConfigSnapshot | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT snapshot_json FROM insights_config_snapshots WHERE run_id = %s", (run_id,))
                row = cur.fetchone()
        if not row:
            return None
        raw = row["snapshot_json"]
        return AgentConfigSnapshot.model_validate(json.loads(raw) if isinstance(raw, str) else raw)

    def save_report(self, run_id: str, report: InsightsReport) -> None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO insights_reports (run_id, status, model, report_json, generated_at)
                    VALUES (%s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        model = EXCLUDED.model,
                        report_json = EXCLUDED.report_json,
                        generated_at = EXCLUDED.generated_at
                    """,
                    (run_id, report.status, report.model, report.model_dump_json(), report.generated_at),
                )
            conn.commit()

    def get_report(self, run_id: str) -> InsightsReport | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT report_json FROM insights_reports WHERE run_id = %s", (run_id,))
                row = cur.fetchone()
        if not row:
            return None
        raw = row["report_json"]
        return InsightsReport.model_validate(json.loads(raw) if isinstance(raw, str) else raw)

    def list_reports(self, limit: int = 200) -> list[InsightsReport]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT report_json FROM insights_reports ORDER BY generated_at DESC LIMIT %s",
                    (limit,),
                )
                rows = cur.fetchall()
        reports: list[InsightsReport] = []
        for row in rows:
            raw = row["report_json"]
            try:
                reports.append(InsightsReport.model_validate(json.loads(raw) if isinstance(raw, str) else raw))
            except Exception:
                continue
        return reports


class InMemoryInsightsRepository:
    """Thread-safe in-memory repository for unit tests and DB-less fallback."""

    def __init__(self) -> None:
        self._runs: dict[str, RunRecord] = {}
        self._requests: dict[str, dict[str, Any]] = {}
        self._payloads: dict[str, TopicsPayload] = {}
        self._assignments: dict[str, list[NormalizedAssignment]] = {}
        self._snapshots: dict[str, AgentConfigSnapshot] = {}
        self._reports: dict[str, InsightsReport] = {}

    def init_schema(self) -> None:
        return None

    def close(self) -> None:
        return None

    def create_run(self, record: RunRecord, request_payload: dict[str, Any]) -> RunRecord:
        self._runs[record.run_id] = record
        self._requests[record.run_id] = dict(request_payload)
        return record

    def get_run(self, run_id: str) -> RunRecord | None:
        return self._runs.get(run_id)

    def get_run_request_payload(self, run_id: str) -> dict[str, Any]:
        return dict(self._requests.get(run_id, {}))

    def list_runs(self, limit: int = 50, offset: int = 0) -> list[RunRecord]:
        ordered = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
        return ordered[offset : offset + limit]

    def find_active_duplicate(
        self,
        from_timestamp: datetime,
        to_timestamp: datetime,
        agent_id: str | None,
        environment: str | None,
    ) -> RunRecord | None:
        for run in self._runs.values():
            if (
                run.status.value in _IN_PROGRESS_STATUSES
                and run.from_timestamp == from_timestamp
                and run.to_timestamp == to_timestamp
                and (run.agent_id or "") == (agent_id or "")
                and (run.environment or "") == (environment or "")
            ):
                return run
        return None

    def update_run(self, run_id: str, **fields: Any) -> RunRecord | None:
        run = self._runs.get(run_id)
        if not run:
            return None
        data = run.model_dump()
        for k, v in fields.items():
            if k in data:
                data[k] = v
        data["updated_at"] = datetime.now(timezone.utc)
        updated = RunRecord.model_validate(data)
        self._runs[run_id] = updated
        return updated

    def claim_next_queued_run(self) -> tuple[RunRecord, dict[str, Any]] | None:
        queued = sorted(
            (r for r in self._runs.values() if r.status == RunStatus.QUEUED),
            key=lambda r: r.created_at,
        )
        if not queued:
            return None
        first = queued[0]
        now = datetime.now(timezone.utc)
        updated = self.update_run(
            first.run_id,
            status=RunStatus.SYNCING,
            started_at=first.started_at or now,
            progress_message="Langfuse Topicsデータを同期中...",
        )
        assert updated is not None
        return updated, self.get_run_request_payload(updated.run_id)

    def recover_interrupted_runs(self) -> int:
        count = 0
        for run in list(self._runs.values()):
            if run.status in {
                RunStatus.SYNCING,
                RunStatus.NORMALIZING,
                RunStatus.PROJECTING_IF_NEEDED,
                RunStatus.GENERATING_REPORT,
            }:
                new_status = RunStatus.PARTIAL_FAILED if run.has_topics else RunStatus.FAILED
                self.update_run(
                    run.run_id,
                    status=new_status,
                    error_code="worker_interrupted",
                    error_message="ワーカー再起動により中断されました。再実行できます。",
                )
                count += 1
        return count

    def save_topics_result(
        self,
        run_id: str,
        result: AnalysisResult,
        payload: TopicsPayload,
        assignments: list[NormalizedAssignment],
    ) -> None:
        self._payloads[run_id] = payload
        self._assignments[run_id] = list(assignments)

    def get_topics_payload(self, run_id: str) -> TopicsPayload | None:
        return self._payloads.get(run_id)

    def get_assignments(self, run_id: str) -> list[NormalizedAssignment]:
        return list(self._assignments.get(run_id, []))

    def save_config_snapshot(self, run_id: str, snapshot: AgentConfigSnapshot) -> None:
        self._snapshots[run_id] = snapshot

    def get_config_snapshot(self, run_id: str) -> AgentConfigSnapshot | None:
        return self._snapshots.get(run_id)

    def save_report(self, run_id: str, report: InsightsReport) -> None:
        self._reports[run_id] = report

    def get_report(self, run_id: str) -> InsightsReport | None:
        return self._reports.get(run_id)

    def list_reports(self, limit: int = 200) -> list[InsightsReport]:
        reports = sorted(self._reports.values(), key=lambda r: r.generated_at, reverse=True)
        return reports[:limit]


def create_repository(database_url: str) -> InsightsRepository:
    if database_url:
        try:
            repo = PostgresInsightsRepository(database_url)
            repo.init_schema()
            logger.info("Connected to PostgreSQL for Insights persistence.")
            return repo
        except psycopg.Error as exc:
            logger.warning("PostgreSQL unavailable (%s); falling back to InMemoryInsightsRepository.", exc)
    return InMemoryInsightsRepository()
