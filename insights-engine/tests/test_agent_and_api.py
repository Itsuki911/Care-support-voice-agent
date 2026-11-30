import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from insights_engine.analytics.topics.sdk_adapter import LangfuseTopicsAdapter
from insights_engine.config import InsightsSettings
from insights_engine.context.agent_config import load_agent_config_snapshot
from insights_engine.main import create_app
from insights_engine.schemas.common import RunRecord, RunStatus
from insights_engine.storage.postgres import InMemoryInsightsRepository


class _FakeLLM:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def bind_tools(self, tools: list[Any]) -> "_FakeLLM":
        return self

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        if self.fail:
            raise RuntimeError("Simulated LLM outage")
        self.calls += 1
        if self.calls == 1:
            return AIMessage(
                content="",
                tool_calls=[{"id": "call_1", "name": "get_topic_examples", "args": {"topic_id": "issues_01", "limit": 3}}],
            )
        payload = {
            "summary": {
                "executive_summary": "対象期間の会話ではツール実行エラーが主要な課題として観測されました。",
                "intent_trends": ["予定確認に関する発話が中心です。"],
                "sentiment_trends": ["概ね中立〜穏やかです。"],
                "outcome_trends": ["一部で再確認が必要でした。"],
                "key_issues": [{"topic_id": "issues_01", "label": "ツール実行エラー", "count": 4, "note": "外部APIタイムアウト"}],
                "limitations": ["テスト用少量サンプル（4件）による分析です。"],
            },
            "recommendations": [
                {
                    "category": "harness",
                    "title": "読み取り系Toolの一時障害リトライ追加",
                    "priority": "high",
                    "current_behavior": "ツール失敗時に即座にエラー返却している。",
                    "proposed_change": "副作用のない読み取りTool（get_schedule等）に限り指数バックオフ再試行を追加する。",
                    "reason": "issues_01 で一時的なタイムアウトが頻出。",
                    "affected_trace_count": 999,  # intentionally wrong -> validator should correct to 4
                    "evidence_topic_ids": ["issues_01", "nonexistent_topic"],
                    "evidence_trace_ids": ["t_0", "fake_trace"],
                    "expected_effect": "一時障害時の復旧率向上",
                    "validation_method": "タイムアウト注入テストで復旧率を再計測",
                    "confidence": "medium",
                }
            ],
        }
        return AIMessage(content=json.dumps(payload, ensure_ascii=False))


def _mock_langfuse_transport(now: datetime) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/public/projects":
            return httpx.Response(200, json={"data": [{"id": "proj_demo", "name": "Demo"}]})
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
                            "description": "カレンダー取得時のタイムアウト",
                            "facet": {"id": "f_issues", "name": "Issues", "version": 1},
                            "mapId": "map_1",
                            "traceCount": 4,
                        }
                    ],
                    "facets": [],
                    "meta": {"page": 1, "totalPages": 1},
                },
            )
        if path == "/api/public/unstable/topic-summaries":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "traceId": f"t_{i}",
                            "traceName": "voice_turn",
                            "environment": "production",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "state": "completed",
                            "summary": f"予定取得ツールがタイムアウトしたケース {i}",
                        }
                        for i in range(4)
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
                            "traceId": f"t_{i}",
                            "timestamp": now.isoformat(),
                            "facetId": "f_issues",
                            "facetName": "Issues",
                            "status": "assigned",
                            "topic": {"stableId": "issues_01", "name": "ツール実行エラー"},
                            "mapId": "map_1",
                        }
                        for i in range(4)
                    ],
                    "meta": {"cursor": None},
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_agent_config_snapshot_has_no_secrets():
    snap = load_agent_config_snapshot()
    dumped = snap.model_dump_json()
    assert snap.agent_id == "care-support-voice-agent"
    assert len(snap.tools) >= 5
    assert "sk-or-v1-" not in dumped
    assert "LANGFUSE_SECRET_KEY" not in dumped


@pytest.mark.asyncio
async def test_end_to_end_run_validation_and_report_retry(tmp_path: Path):
    now = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)
    settings = InsightsSettings(
        langfuse_base_url="https://jp.cloud.langfuse.com",
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        data_dir=tmp_path / "data",
        coordinate_source="auto",
        embedding_provider="ollama",
        umap_n_neighbors=3,
        min_umap_samples=4,
    )
    repo = InMemoryInsightsRepository()
    rng = np.random.default_rng(42)

    async with httpx.AsyncClient(
        base_url=settings.langfuse_base_url, transport=_mock_langfuse_transport(now)
    ) as client:
        adapter = LangfuseTopicsAdapter(settings, http_client=client)
        app = create_app(
            settings=settings,
            repo=repo,
            adapter=adapter,
            llm_override=_FakeLLM(fail=False),
            embedder_override=lambda texts: rng.normal(size=(len(texts), 12)).tolist(),
            start_worker=False,
        )

        # Create run via API
        with TestClient(app) as tc:
            res = tc.post(
                "/insights/runs",
                json={
                    "from_timestamp": (now - timedelta(days=7)).isoformat(),
                    "to_timestamp": now.isoformat(),
                    "generate_report": True,
                },
            )
            assert res.status_code == 202
            run_id = res.json()["run_id"]

            # Duplicate active run returns the same run_id
            dup = tc.post(
                "/insights/runs",
                json={
                    "from_timestamp": (now - timedelta(days=7)).isoformat(),
                    "to_timestamp": now.isoformat(),
                    "generate_report": True,
                },
            )
            assert dup.json()["run_id"] == run_id

        # Execute worker synchronously in test
        claimed = repo.claim_next_queued_run()
        assert claimed is not None
        final_run = await app.state.services.worker.execute_run(*claimed)
        assert final_run.status == RunStatus.COMPLETED
        assert final_run.has_topics is True
        assert final_run.has_report is True

        with TestClient(app) as tc:
            topics_res = tc.get(f"/insights/runs/{run_id}/topics?facet=issues")
            assert topics_res.status_code == 200
            facet_data = topics_res.json()["facet"]
            assert facet_data["valid_trace_count"] == 4
            assert facet_data["coordinate_source"] == "local_umap"
            assert len(facet_data["points"]) == 4

            traces_res = tc.get(f"/insights/runs/{run_id}/topics/issues_01/traces?page=1&limit=2")
            assert traces_res.status_code == 200
            assert traces_res.json()["total"] == 4
            assert len(traces_res.json()["items"]) == 2

            report_res = tc.get(f"/insights/runs/{run_id}/report")
            assert report_res.status_code == 200
            report = report_res.json()["report"]
            assert report["tool_calls_used"] == 1
            rec = report["recommendations"][0]
            # Programmatic evidence cross-check verified & corrected counts and dropped fake IDs
            assert rec["evidence_verified"] is True
            assert rec["evidence_topic_ids"] == ["issues_01"]
            assert rec["evidence_trace_ids"] == ["t_0"]
            assert rec["affected_trace_count"] == 4
            assert "仮説" in rec["expected_effect"]


@pytest.mark.asyncio
async def test_report_failure_preserves_topics_and_worker_recovery(tmp_path: Path):
    now = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)
    settings = InsightsSettings(
        langfuse_base_url="https://jp.cloud.langfuse.com",
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        data_dir=tmp_path / "data",
    )
    repo = InMemoryInsightsRepository()
    rng = np.random.default_rng(1)

    async with httpx.AsyncClient(
        base_url=settings.langfuse_base_url, transport=_mock_langfuse_transport(now)
    ) as client:
        adapter = LangfuseTopicsAdapter(settings, http_client=client)
        app = create_app(
            settings=settings,
            repo=repo,
            adapter=adapter,
            llm_override=_FakeLLM(fail=True),
            embedder_override=lambda texts: rng.normal(size=(len(texts), 12)).tolist(),
            start_worker=False,
        )
        run = RunRecord(
            run_id="run_partial",
            status=RunStatus.QUEUED,
            from_timestamp=now - timedelta(days=7),
            to_timestamp=now,
            created_at=now,
            updated_at=now,
        )
        repo.create_run(run, {"facets": ["issues"], "generate_report": True})
        claimed = repo.claim_next_queued_run()
        assert claimed is not None
        final_run = await app.state.services.worker.execute_run(*claimed)

        # Report failed, but status is PARTIAL_FAILED and Topics remain accessible
        assert final_run.status == RunStatus.PARTIAL_FAILED
        assert final_run.has_topics is True
        assert final_run.report_status == "failed"
        assert repo.get_topics_payload("run_partial") is not None

        # Simulate interrupted run recovery on worker restart
        repo.update_run("run_partial", status=RunStatus.GENERATING_REPORT)
        recovered = repo.recover_interrupted_runs()
        assert recovered == 1
        assert repo.get_run("run_partial").status == RunStatus.PARTIAL_FAILED
