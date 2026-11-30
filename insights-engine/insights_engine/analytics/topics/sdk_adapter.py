"""Adapter isolating Langfuse Cloud public Topics REST API (/api/public/unstable/topic-*).

Why a dedicated adapter:
- Langfuse Topics endpoints are under `/api/public/unstable/*` and may evolve across SDK versions.
- Keeps authentication, pagination (page + cursor), 429 retry/backoff, timeout, and
  self-trace exclusion strictly isolated from normalization and analytics logic.
- Never calls private/internal UI APIs.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

from insights_engine.config import InsightsSettings
from insights_engine.schemas.topics import (
    RawTopic,
    RawTopicAssignment,
    RawTopicFacet,
    RawTopicSummary,
)

logger = logging.getLogger(__name__)


class LangfuseAdapterError(RuntimeError):
    code: str = "langfuse_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class LangfuseNotConfiguredError(LangfuseAdapterError):
    code = "langfuse_not_configured"


class LangfuseAuthError(LangfuseAdapterError):
    code = "langfuse_auth_error"


class LangfuseRateLimitError(LangfuseAdapterError):
    code = "langfuse_rate_limited"


class LangfuseApiChangedError(LangfuseAdapterError):
    code = "langfuse_api_schema_error"


@dataclass
class TopicsSyncBundle:
    project_id: str | None
    fetched_at: datetime
    facets: list[RawTopicFacet] = field(default_factory=list)
    rules: list[dict[str, Any]] = field(default_factory=list)
    topics: list[RawTopic] = field(default_factory=list)
    summaries: list[RawTopicSummary] = field(default_factory=list)
    assignments: list[RawTopicAssignment] = field(default_factory=list)
    facet_status_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return datetime.now(timezone.utc)


class LangfuseTopicsAdapter:
    """Read-only adapter for Langfuse Cloud public Topics API."""

    def __init__(
        self,
        settings: InsightsSettings,
        *,
        http_client: httpx.AsyncClient | None = None,
        max_retries: int = 3,
    ) -> None:
        self.settings = settings
        self._external_client = http_client
        self.max_retries = max_retries

    def _build_client(self) -> httpx.AsyncClient:
        if not self.settings.langfuse_configured:
            raise LangfuseNotConfiguredError("Langfuse Cloud 認証情報が設定されていません。")
        return httpx.AsyncClient(
            base_url=self.settings.langfuse_base_url.rstrip("/"),
            auth=(self.settings.langfuse_public_key, self.settings.langfuse_secret_key),
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
        )

    async def _request_json(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = await client.get(path, params=params)
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise LangfuseAdapterError(
                    f"Langfuse API タイムアウト ({path})", code="langfuse_timeout"
                ) from exc
            except httpx.HTTPError as exc:
                raise LangfuseAdapterError(
                    f"Langfuse API 通信エラー ({path}): {type(exc).__name__}",
                    code="langfuse_network_error",
                ) from exc

            if resp.status_code in (401, 403):
                raise LangfuseAuthError("Langfuse Cloud の認証または権限が不足しています。")
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", 1.0 * (2**attempt)))
                if attempt + 1 < self.max_retries:
                    await asyncio.sleep(min(retry_after, 5.0))
                    continue
                raise LangfuseRateLimitError("Langfuse API のレート制限 (429) に達しました。")
            if resp.status_code == 404:
                raise LangfuseApiChangedError(
                    f"Langfuse Topics エンドポイントが見つかりません ({path})。プランまたはAPI版を確認してください。"
                )
            if resp.status_code >= 500:
                last_exc = RuntimeError(f"HTTP {resp.status_code}")
                if attempt + 1 < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise LangfuseAdapterError(
                    f"Langfuse Cloud サーバーエラー (HTTP {resp.status_code})",
                    code="langfuse_server_error",
                )
            if resp.status_code >= 400:
                raise LangfuseAdapterError(
                    f"Langfuse API リクエストエラー (HTTP {resp.status_code})",
                    code="langfuse_bad_request",
                )

            try:
                data = resp.json()
            except ValueError as exc:
                raise LangfuseApiChangedError(f"Langfuse API のJSON解析に失敗しました ({path})") from exc
            if not isinstance(data, dict):
                raise LangfuseApiChangedError(f"Langfuse API レスポンス形式が想定外です ({path})")
            return data

        raise LangfuseAdapterError(f"Langfuse API 取得に失敗しました: {last_exc}")

    async def check_connection(self) -> dict[str, Any]:
        if not self.settings.langfuse_configured:
            return {"connected": False, "state": "not_configured", "project_id": None}
        client = self._external_client or self._build_client()
        close_after = self._external_client is None
        try:
            proj = await self._request_json(client, "/api/public/projects")
            items = proj.get("data") or []
            project = items[0] if items and isinstance(items[0], dict) else {}
            facets = await self._request_json(client, "/api/public/unstable/topic-facets", {"limit": 20})
            rules = await self._request_json(client, "/api/public/unstable/topic-rules", {"limit": 20})
            return {
                "connected": True,
                "state": "connected",
                "project_id": project.get("id") or self.settings.langfuse_project_id or None,
                "project_name": project.get("name"),
                "topics_facets_count": len(facets.get("data") or []),
                "topics_rules_count": len(rules.get("data") or []),
                "topics_configured": bool((facets.get("data") or []) or (rules.get("data") or [])),
            }
        except LangfuseAuthError:
            return {"connected": False, "state": "unauthorized", "project_id": None}
        except LangfuseAdapterError as exc:
            return {"connected": False, "state": exc.code, "error": str(exc), "project_id": None}
        finally:
            if close_after:
                await client.aclose()

    async def _fetch_paged(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: dict[str, Any],
        max_items: int,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        all_items: list[dict[str, Any]] = []
        page = 1
        last_body: dict[str, Any] = {}
        while len(all_items) < max_items:
            q = {**params, "page": page, "limit": min(self.settings.page_size, max_items - len(all_items))}
            body = await self._request_json(client, path, q)
            last_body = body
            batch = body.get("data")
            if not isinstance(batch, list):
                raise LangfuseApiChangedError(f"data 配列が欠損しています ({path})")
            all_items.extend(x for x in batch if isinstance(x, dict))
            meta = body.get("meta") or {}
            total_pages = int(meta.get("totalPages") or 0)
            if not batch or page >= total_pages:
                break
            page += 1
        return all_items[:max_items], last_body

    async def _fetch_cursored(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: dict[str, Any],
        max_items: int,
    ) -> list[dict[str, Any]]:
        all_items: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while len(all_items) < max_items:
            q = {**params, "limit": min(self.settings.page_size, max_items - len(all_items))}
            if cursor:
                q["cursor"] = cursor
            body = await self._request_json(client, path, q)
            batch = body.get("data")
            if not isinstance(batch, list):
                raise LangfuseApiChangedError(f"data 配列が欠損しています ({path})")
            all_items.extend(x for x in batch if isinstance(x, dict))
            meta = body.get("meta") or {}
            next_cursor = meta.get("cursor")
            if not next_cursor or not batch or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = str(next_cursor)
        return all_items[:max_items]

    def _is_self_trace(self, trace_name: str | None, environment: str | None) -> bool:
        if trace_name and any(ex in trace_name.lower() for ex in self.settings.excluded_trace_names):
            return True
        if environment and environment.lower() in {e.lower() for e in self.settings.excluded_environments}:
            return True
        return False

    async def sync_topics(
        self,
        *,
        from_timestamp: datetime,
        to_timestamp: datetime,
        max_traces: int,
        environment: str | None = None,
    ) -> TopicsSyncBundle:
        fetched_at = datetime.now(timezone.utc)
        client = self._external_client or self._build_client()
        close_after = self._external_client is None
        warnings: list[str] = []
        try:
            # 1. Project metadata
            project_id = self.settings.langfuse_project_id or None
            try:
                proj = await self._request_json(client, "/api/public/projects")
                items = proj.get("data") or []
                if items and isinstance(items[0], dict):
                    project_id = str(items[0].get("id") or project_id or "") or None
            except LangfuseAdapterError:
                warnings.append("プロジェクト情報の取得をスキップしました。")

            # 2. Facets & Rules
            raw_facets, _ = await self._fetch_paged(client, "/api/public/unstable/topic-facets", {}, 100)
            raw_rules, _ = await self._fetch_paged(client, "/api/public/unstable/topic-rules", {}, 100)

            time_params = {
                "fromTimestamp": from_timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "toTimestamp": to_timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            }

            # 3. Topics + per-facet status counts
            raw_topics, topics_body = await self._fetch_paged(
                client, "/api/public/unstable/topics", time_params, max_items=500
            )
            facet_status_counts: dict[str, dict[str, int]] = {}
            for fc in topics_body.get("facets") or []:
                if not isinstance(fc, dict):
                    continue
                f_obj = fc.get("facet") or {}
                fname = str(f_obj.get("name") or f_obj.get("id") or "").strip().lower()
                counts = fc.get("counts") or {}
                if fname and isinstance(counts, dict):
                    facet_status_counts[fname] = {k: int(v) for k, v in counts.items() if isinstance(v, (int, float))}

            # 4. Summaries & Assignments (up to max_traces * 4 facets)
            item_cap = max_traces * 4
            raw_summaries = await self._fetch_cursored(
                client,
                "/api/public/unstable/topic-summaries",
                {**time_params, "truncateSummaries": "false"},
                max_items=item_cap,
            )
            raw_assignments = await self._fetch_cursored(
                client,
                "/api/public/unstable/topic-assignments",
                time_params,
                max_items=item_cap,
            )

            facets = [self._parse_facet(f) for f in raw_facets]
            topics = [self._parse_topic(t) for t in raw_topics]

            # Build trace_id -> (trace_name, environment) map for self-trace & environment filtering
            excluded_trace_ids: set[str] = set()
            summaries: list[RawTopicSummary] = []
            for s in raw_summaries:
                parsed = self._parse_summary(s)
                if self._is_self_trace(parsed.trace_name, parsed.environment):
                    excluded_trace_ids.add(parsed.trace_id)
                    continue
                if environment and parsed.environment and parsed.environment != environment:
                    excluded_trace_ids.add(parsed.trace_id)
                    continue
                summaries.append(parsed)

            assignments: list[RawTopicAssignment] = []
            for a in raw_assignments:
                parsed = self._parse_assignment(a)
                if parsed.trace_id in excluded_trace_ids:
                    continue
                assignments.append(parsed)

            if environment:
                warnings.append(
                    f"環境フィルタ ({environment}) は取得済みデータに対してローカル適用されました（Cloudクラスタ再生成ではありません）。"
                )

            return TopicsSyncBundle(
                project_id=project_id,
                fetched_at=fetched_at,
                facets=facets,
                rules=raw_rules,
                topics=topics,
                summaries=summaries,
                assignments=assignments,
                facet_status_counts=facet_status_counts,
                warnings=warnings,
            )
        finally:
            if close_after:
                await client.aclose()

    @staticmethod
    def _parse_facet(raw: dict[str, Any]) -> RawTopicFacet:
        pub = raw.get("publishedMap") or {}
        return RawTopicFacet(
            id=str(raw.get("id", "")),
            name=str(raw.get("name", "")),
            description=raw.get("description"),
            is_built_in=bool(raw.get("isBuiltIn", False)),
            active=bool(raw.get("active", True)),
            rule_ids=[str(r) for r in (raw.get("ruleIds") or [])],
            version=raw.get("version"),
            published_map_id=pub.get("id") if isinstance(pub, dict) else None,
            published_map_completed_at=_parse_dt(pub["completedAt"]) if isinstance(pub, dict) and pub.get("completedAt") else None,
            published_map_topic_count=pub.get("topicCount") if isinstance(pub, dict) else None,
        )

    @staticmethod
    def _parse_topic(raw: dict[str, Any]) -> RawTopic:
        facet = raw.get("facet") or {}
        return RawTopic(
            stable_id=str(raw.get("stableId") or raw.get("id") or ""),
            version_id=raw.get("versionId"),
            name=str(raw.get("name") or "無名トピック"),
            description=raw.get("description"),
            facet_id=str(facet.get("id") or raw.get("facetId") or ""),
            facet_name=str(facet.get("name") or raw.get("facetName") or ""),
            facet_version=facet.get("version") if isinstance(facet, dict) else raw.get("facetVersion"),
            rule_id=raw.get("ruleId"),
            map_id=raw.get("mapId"),
            trace_count=int(raw.get("traceCount") or 0),
        )

    @staticmethod
    def _parse_summary(raw: dict[str, Any]) -> RawTopicSummary:
        return RawTopicSummary(
            trace_id=str(raw.get("traceId", "")),
            trace_name=raw.get("traceName"),
            environment=raw.get("environment"),
            timestamp=_parse_dt(raw.get("timestamp")),
            facet_id=str(raw.get("facetId", "")),
            facet_name=str(raw.get("facetName", "")),
            facet_version=raw.get("facetVersion"),
            state=str(raw.get("state") or "completed"),
            summary=raw.get("summary"),
            summary_truncated=bool(raw.get("summaryTruncated", False)),
            created_at=_parse_dt(raw["createdAt"]) if raw.get("createdAt") else None,
        )

    @staticmethod
    def _parse_assignment(raw: dict[str, Any]) -> RawTopicAssignment:
        topic = raw.get("topic") or {}
        coords = raw.get("coordinates") if isinstance(raw.get("coordinates"), dict) else {}
        x_val = raw.get("x", coords.get("x"))
        y_val = raw.get("y", coords.get("y"))
        return RawTopicAssignment(
            trace_id=str(raw.get("traceId", "")),
            timestamp=_parse_dt(raw.get("timestamp")),
            facet_id=str(raw.get("facetId", "")),
            facet_name=str(raw.get("facetName", "")),
            facet_version=raw.get("facetVersion"),
            rule_id=raw.get("ruleId"),
            status=str(raw.get("status") or "unknown"),
            topic_stable_id=topic.get("stableId") if isinstance(topic, dict) else raw.get("topicStableId"),
            topic_version_id=topic.get("versionId") if isinstance(topic, dict) else None,
            topic_name=topic.get("name") if isinstance(topic, dict) else raw.get("topicName"),
            map_id=raw.get("mapId"),
            created_at=_parse_dt(raw["createdAt"]) if raw.get("createdAt") else None,
            x=float(x_val) if isinstance(x_val, (int, float)) else None,
            y=float(y_val) if isinstance(y_val, (int, float)) else None,
        )
