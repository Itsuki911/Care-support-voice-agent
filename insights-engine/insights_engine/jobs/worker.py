"""Persistent single-worker job executor for Insights sync and report generation.

Guarantees (Spec Section 10):
- Job state is persisted in PostgreSQL (`insights_runs`), never relying solely on FastAPI BackgroundTasks.
- Recovers interrupted runs on startup (`recover_interrupted_runs`).
- Enforces run timeout and prevents duplicate concurrent runs for the same window/scope.
- Keeps Topics results viewable even if report generation fails (`partial_failed`) and supports report-only retry.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from insights_engine.agent.workflow import InsightsAgentWorkflow
from insights_engine.analytics.topics.module import TopicsAnalyticsModule
from insights_engine.analytics.topics.sdk_adapter import LangfuseAdapterError
from insights_engine.config import InsightsSettings
from insights_engine.context.agent_config import load_agent_config_snapshot
from insights_engine.schemas.common import AnalysisRequest, DateWindow, RunRecord, RunStatus
from insights_engine.storage.postgres import InsightsRepository

logger = logging.getLogger(__name__)


class InsightsJobWorker:
    """Single-worker async processor backed by PostgreSQL durable job state."""

    def __init__(
        self,
        *,
        settings: InsightsSettings,
        repo: InsightsRepository,
        topics_module: TopicsAnalyticsModule,
        agent_workflow: InsightsAgentWorkflow,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.topics_module = topics_module
        self.agent_workflow = agent_workflow
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._report_retry_queue: asyncio.Queue[str] = asyncio.Queue()

    def start(self) -> None:
        recovered = self.repo.recover_interrupted_runs()
        if recovered:
            logger.warning("Recovered %d interrupted Insights run(s) on startup.", recovered)
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="insights-job-worker")

    async def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def notify(self) -> None:
        self._wake_event.set()

    def enqueue_report_retry(self, run_id: str) -> None:
        self._report_retry_queue.put_nowait(run_id)
        self._wake_event.set()

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            did_work = False
            try:
                # 1. Prioritize report-only retries
                while not self._report_retry_queue.empty():
                    retry_run_id = self._report_retry_queue.get_nowait()
                    await self.execute_report_only(retry_run_id)
                    did_work = True

                # 2. Claim next queued sync run from PostgreSQL
                claimed = self.repo.claim_next_queued_run()
                if claimed is not None:
                    record, req_payload = claimed
                    await self.execute_run(record, req_payload)
                    did_work = True
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unexpected error in InsightsJobWorker loop")

            if not did_work:
                self._wake_event.clear()
                try:
                    await asyncio.wait_for(
                        self._wake_event.wait(),
                        timeout=self.settings.job_poll_interval_seconds,
                    )
                except asyncio.TimeoutError:
                    pass

    async def execute_run(self, record: RunRecord, req_payload: dict[str, Any]) -> RunRecord:
        run_id = record.run_id
        request = AnalysisRequest(
            run_id=run_id,
            analysis_type=record.analysis_type,
            window=DateWindow(from_timestamp=record.from_timestamp, to_timestamp=record.to_timestamp),
            agent_id=record.agent_id,
            environment=record.environment,
            facets=list(req_payload.get("facets") or ["intent", "sentiment", "outcome", "issues"]),
            generate_report=bool(req_payload.get("generate_report", True)),
            max_traces=int(req_payload.get("max_traces") or self.settings.max_traces_per_run),
        )

        def _on_stage(stage: str, message: str) -> None:
            status_map = {
                "syncing": RunStatus.SYNCING,
                "normalizing": RunStatus.NORMALIZING,
                "projecting_if_needed": RunStatus.PROJECTING_IF_NEEDED,
            }
            self.repo.update_run(
                run_id,
                status=status_map.get(stage, RunStatus.SYNCING),
                progress_message=message,
            )

        try:
            result, payload, assignments = await asyncio.wait_for(
                self.topics_module.analyze_with_artifacts(request, on_stage=_on_stage),
                timeout=self.settings.run_timeout_seconds,
            )
        except asyncio.TimeoutError:
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.FAILED,
                progress_message="同期処理がタイムアウトしました。",
                error_code="run_timeout",
                error_message=f"同期処理が制限時間 ({self.settings.run_timeout_seconds}s) を超過しました。",
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated
        except LangfuseAdapterError as exc:
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.FAILED,
                progress_message="Langfuse Topics同期に失敗しました。",
                error_code=exc.code,
                error_message=str(exc),
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated
        except Exception as exc:
            logger.exception("Topics sync failed for run %s", run_id)
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.FAILED,
                progress_message="予期しないエラーで同期が失敗しました。",
                error_code="sync_unexpected_error",
                error_message=str(exc),
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated

        # Save Topics results & Agent config snapshot
        self.repo.save_topics_result(run_id, result, payload, assignments)
        snapshot = load_agent_config_snapshot()
        self.repo.save_config_snapshot(run_id, snapshot)

        if not payload.cloud_topics_configured:
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.AWAITING_CLOUD_TOPICS,
                progress_message="Langfuse Cloud側でTopicsが未設定または解析待機中です。",
                project_id=payload.project_id,
                total_traces=result.total_traces,
                analyzed_traces=result.analyzed_traces,
                unassigned_traces=result.unassigned_traces,
                failed_traces=result.missing_traces,
                has_topics=True,
                report_status="skipped",
                warnings=payload.warnings,
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated

        self.repo.update_run(
            run_id,
            status=RunStatus.TOPICS_READY,
            progress_message="Topics集計・可視化データの準備が完了しました。",
            project_id=payload.project_id,
            total_traces=result.total_traces,
            analyzed_traces=result.analyzed_traces,
            unassigned_traces=result.unassigned_traces,
            failed_traces=result.missing_traces,
            has_topics=True,
            warnings=payload.warnings,
        )

        if not request.generate_report:
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.COMPLETED,
                progress_message="Topics同期が完了しました（レポート生成はスキップ）。",
                report_status="skipped",
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated

        return await self.execute_report_only(run_id)

    async def execute_report_only(self, run_id: str) -> RunRecord:
        record = self.repo.get_run(run_id)
        if not record:
            raise KeyError(f"Run not found: {run_id}")
        payload = self.repo.get_topics_payload(run_id)
        if not payload:
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.FAILED,
                report_status="failed",
                error_code="missing_topics_payload",
                error_message="Topics集計結果が存在しないためレポートを生成できません。",
            )
            assert updated is not None
            return updated

        assignments = self.repo.get_assignments(run_id)
        snapshot = self.repo.get_config_snapshot(run_id) or load_agent_config_snapshot()
        self.repo.save_config_snapshot(run_id, snapshot)

        self.repo.update_run(
            run_id,
            status=RunStatus.GENERATING_REPORT,
            report_status="running",
            progress_message="Insights Agentが要約と改善案を生成中...",
            error_code=None,
            error_message=None,
        )

        try:
            report = await asyncio.wait_for(
                self.agent_workflow.generate_report(
                    run_id=run_id,
                    payload=payload,
                    assignments=assignments,
                    config_snapshot=snapshot,
                ),
                timeout=self.settings.run_timeout_seconds,
            )
            self.repo.save_report(run_id, report)
            final_status = RunStatus.COMPLETED if report.status == "completed" else RunStatus.PARTIAL_FAILED
            updated = self.repo.update_run(
                run_id,
                status=final_status,
                has_report=True,
                report_status="completed" if report.status == "completed" else "failed",
                progress_message="要約・改善案の生成が完了しました。"
                if report.status == "completed"
                else "Topics表示は利用可能ですが、レポートは部分成功です。",
                warnings=sorted(set([*record.warnings, *report.warnings])),
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated
        except Exception as exc:
            logger.warning("Report generation failed for run %s (topics remain available): %s", run_id, exc)
            updated = self.repo.update_run(
                run_id,
                status=RunStatus.PARTIAL_FAILED,
                report_status="failed",
                progress_message="レポート生成に失敗しました（Topicsとグラフは引き続き閲覧可能です）。",
                error_code="report_generation_failed",
                error_message=str(exc),
                completed_at=datetime.now(timezone.utc),
            )
            assert updated is not None
            return updated
