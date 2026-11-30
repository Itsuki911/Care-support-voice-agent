"""Normalization of Langfuse Topics facets, topics, summaries, and assignments."""

from __future__ import annotations

from insights_engine.analytics.topics.sdk_adapter import TopicsSyncBundle
from insights_engine.preprocessing.pii import PiiAnonymizer, get_anonymizer
from insights_engine.schemas.topics import AssignmentStatus, NormalizedAssignment

_FACET_ALIAS_MAP: dict[str, str] = {
    "intent": "intent",
    "intents": "intent",
    "user_intent": "intent",
    "sentiment": "sentiment",
    "sentiments": "sentiment",
    "outcome": "outcome",
    "outcomes": "outcome",
    "issue": "issues",
    "issues": "issues",
    "problem": "issues",
    "problems": "issues",
}

_STATUS_MAP: dict[str, AssignmentStatus] = {
    "assigned": "assigned",
    "outlier": "outlier",
    "awaiting_map": "awaiting_map",
    "awaitingmap": "awaiting_map",
    "not_applicable": "not_applicable",
    "notapplicable": "not_applicable",
    "insufficient_input": "insufficient_input",
    "insufficientinput": "insufficient_input",
    "empty_input": "empty_input",
    "emptyinput": "empty_input",
    "input_too_large": "input_too_large",
    "inputtoolarge": "input_too_large",
    "unassigned": "unassigned",
    "unparsed": "unparsed",
    "fetch_failed": "fetch_failed",
}


def canonicalize_facet(name: str) -> str:
    cleaned = name.strip().lower().replace("-", "_").replace(" ", "_")
    return _FACET_ALIAS_MAP.get(cleaned, cleaned or "unknown")


def canonicalize_status(raw_status: str | None, has_topic: bool) -> AssignmentStatus:
    if not raw_status:
        return "assigned" if has_topic else "unassigned"
    key = raw_status.strip().lower().replace("-", "_").replace(" ", "_")
    mapped = _STATUS_MAP.get(key)
    if mapped:
        return mapped
    return "assigned" if has_topic else "unknown"


def normalize_bundle(
    bundle: TopicsSyncBundle,
    *,
    anonymizer: PiiAnonymizer | None = None,
) -> list[NormalizedAssignment]:
    """Merge summaries and assignments into deduplicated NormalizedAssignment records.

    Preserves the Langfuse Cloud invariant: within a single map, at most 1 topic per (trace_id, facet).
    Also includes traces that have a facet summary but no assignment yet (marked `awaiting_map`).
    """
    anon = anonymizer or get_anonymizer()

    # Index summaries by (trace_id, canonical_facet)
    summary_index: dict[tuple[str, str], tuple[str | None, str | None, str | None, object]] = {}
    for s in bundle.summaries:
        facet = canonicalize_facet(s.facet_name or s.facet_id)
        key = (s.trace_id, facet)
        if key not in summary_index or (s.summary and not summary_index[key][0]):
            summary_index[key] = (s.summary, s.trace_name, s.environment, s.timestamp)

    # Deduplicate assignments per (map_id, trace_id, facet) keeping latest created_at/timestamp
    dedup: dict[tuple[str, str, str], NormalizedAssignment] = {}
    seen_trace_facets: set[tuple[str, str]] = set()

    for a in bundle.assignments:
        facet = canonicalize_facet(a.facet_name or a.facet_id)
        seen_trace_facets.add((a.trace_id, facet))
        s_info = summary_index.get((a.trace_id, facet))
        raw_summary = s_info[0] if s_info else None
        trace_name = s_info[1] if s_info else None
        environment = s_info[2] if s_info else None

        anon_res = anon.anonymize(raw_summary) if raw_summary else None
        status = canonicalize_status(a.status, has_topic=bool(a.topic_stable_id))

        record = NormalizedAssignment(
            project_id=bundle.project_id,
            map_id=a.map_id,
            facet=facet,
            facet_id=a.facet_id or None,
            topic_id=a.topic_stable_id,
            topic_label=a.topic_name,
            trace_id=a.trace_id,
            trace_name=trace_name,
            environment=environment,
            timestamp=a.timestamp,
            status=status,
            summary=None,  # Do not persist unredacted summary in Gold/normalized output
            summary_anonymized=anon_res.text if anon_res and anon_res.text else None,
            summary_pii_redacted=bool(anon_res and anon_res.redacted),
            native_x=a.x,
            native_y=a.y,
            fetched_at=bundle.fetched_at,
        )
        dedup_key = (a.map_id or "live", a.trace_id, facet)
        existing = dedup.get(dedup_key)
        if existing is None or record.timestamp >= existing.timestamp:
            dedup[dedup_key] = record

    # Include summaries that do not yet have an assignment row
    for s in bundle.summaries:
        facet = canonicalize_facet(s.facet_name or s.facet_id)
        if (s.trace_id, facet) in seen_trace_facets:
            continue
        anon_res = anon.anonymize(s.summary) if s.summary else None
        status: AssignmentStatus = "awaiting_map"
        if s.state.lower() in {"empty", "empty_input"}:
            status = "empty_input"
        elif s.state.lower() in {"insufficient", "insufficient_input"}:
            status = "insufficient_input"
        elif s.state.lower() in {"not_applicable", "notapplicable"}:
            status = "not_applicable"

        record = NormalizedAssignment(
            project_id=bundle.project_id,
            map_id=None,
            facet=facet,
            facet_id=s.facet_id or None,
            topic_id=None,
            topic_label=None,
            trace_id=s.trace_id,
            trace_name=s.trace_name,
            environment=s.environment,
            timestamp=s.timestamp,
            status=status,
            summary=None,
            summary_anonymized=anon_res.text if anon_res and anon_res.text else None,
            summary_pii_redacted=bool(anon_res and anon_res.redacted),
            native_x=None,
            native_y=None,
            fetched_at=bundle.fetched_at,
        )
        dedup[("live", s.trace_id, facet)] = record

    return list(dedup.values())
