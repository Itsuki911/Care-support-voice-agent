"""Programmatic verification of LLM-generated recommendations against actual Topics data."""

from __future__ import annotations

from insights_engine.schemas.report import AgentConfigSnapshot, RecommendationItem
from insights_engine.schemas.topics import NormalizedAssignment, TopicsPayload


def verify_recommendations(
    recommendations: list[RecommendationItem],
    *,
    payload: TopicsPayload,
    assignments: list[NormalizedAssignment],
    config_snapshot: AgentConfigSnapshot,
) -> list[RecommendationItem]:
    """Cross-check evidence topic_ids, trace_ids, affected counts, and existing tools."""

    valid_topic_counts: dict[str, int] = {}
    for fr in payload.facets.values():
        for topic in fr.topics:
            valid_topic_counts[topic.topic_id] = topic.trace_count

    valid_trace_ids = {a.trace_id for a in assignments}
    topic_to_traces: dict[str, set[str]] = {}
    for a in assignments:
        if a.topic_id:
            topic_to_traces.setdefault(a.topic_id, set()).add(a.trace_id)

    enabled_tool_names = {t.name.lower() for t in config_snapshot.tools if t.enabled}

    verified: list[RecommendationItem] = []
    for rec in recommendations:
        notes: list[str] = list(rec.verification_notes)

        kept_topics = [tid for tid in rec.evidence_topic_ids if tid in valid_topic_counts]
        dropped_topics = [tid for tid in rec.evidence_topic_ids if tid not in valid_topic_counts]
        if dropped_topics:
            notes.append(f"実データに存在しないtopic_idを除外しました: {', '.join(dropped_topics)}")

        kept_traces = [tid for tid in rec.evidence_trace_ids if tid in valid_trace_ids]
        dropped_traces = [tid for tid in rec.evidence_trace_ids if tid not in valid_trace_ids]
        if dropped_traces:
            notes.append(f"実データに存在しないtrace_idを除外しました: {', '.join(dropped_traces)}")

        # Compute programmatic affected trace count from verified evidence topics/traces
        evidence_traces: set[str] = set(kept_traces)
        for tid in kept_topics:
            evidence_traces.update(topic_to_traces.get(tid, set()))
        verified_count = len(evidence_traces) if evidence_traces else sum(
            valid_topic_counts[tid] for tid in kept_topics
        )

        if rec.affected_trace_count != verified_count and verified_count > 0:
            notes.append(
                f"影響件数をプログラム照合値に補正しました（LLM推定: {rec.affected_trace_count} → 実測: {verified_count}）。"
            )

        # Warn if a new_tool proposal appears to overlap an already enabled tool
        if rec.category == "new_tool":
            lowered_text = f"{rec.title} {rec.proposed_change}".lower()
            overlaps = [name for name in enabled_tool_names if name in lowered_text]
            if overlaps:
                notes.append(
                    f"既存有効Tool ({', '.join(sorted(overlaps))}) との重複可能性があります。新規追加前に既存Toolの活用を確認してください。"
                )

        # Ensure expected_effect is framed as a hypothesis before validation
        expected_effect = rec.expected_effect
        if "仮説" not in expected_effect and "見込み" not in expected_effect:
            expected_effect = f"{expected_effect}（仮説・要検証）"

        evidence_ok = bool(kept_topics or kept_traces)
        if not evidence_ok:
            notes.append("実データと照合できる根拠topic_id/trace_idが不足しています。")

        verified.append(
            rec.model_copy(
                update={
                    "evidence_topic_ids": kept_topics,
                    "evidence_trace_ids": kept_traces,
                    "affected_trace_count": verified_count if verified_count > 0 else rec.affected_trace_count,
                    "verified_trace_count": verified_count,
                    "evidence_verified": evidence_ok,
                    "expected_effect": expected_effect,
                    "verification_notes": notes,
                }
            )
        )
    return verified
