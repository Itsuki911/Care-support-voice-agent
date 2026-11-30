"""CLI bridge for evaluation-web to read real conversation logs and manage annotations in PostgreSQL/Supabase."""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import psycopg
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
load_dotenv(BASE_DIR / ".env", override=False)

ANNOTATIONS_DDL = """
CREATE TABLE IF NOT EXISTS lab_annotations (
    id UUID PRIMARY KEY,
    target_type VARCHAR(32) NOT NULL,
    target_id VARCHAR(255) NOT NULL,
    actor VARCHAR(128) NOT NULL DEFAULT 'reviewer',
    comment TEXT NOT NULL DEFAULT '',
    label VARCHAR(64) NOT NULL DEFAULT '',
    manual_score DOUBLE PRECISION NULL,
    state VARCHAR(32) NOT NULL DEFAULT 'reviewed',
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_lab_annotations_target ON lab_annotations (target_type, target_id);
"""


def _dsn() -> str:
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError("DATABASE_URL is not configured")
    return raw.replace("postgresql+psycopg://", "postgresql://", 1)


def _fallback_local_conversation(session_id: str) -> list[dict[str, Any]]:
    """Fallback to local export/evaluation_reports/**/session_input.json when DB has no rows."""
    reports_dir = REPO_ROOT / "export" / "evaluation_reports"
    if not reports_dir.is_dir():
        return []
    for path in sorted(reports_dir.rglob("session_input.json"), reverse=True):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if doc.get("session_id") == session_id:
            turns = doc.get("turns") or []
            return [
                {
                    "id": f"local-{idx}",
                    "role": str(t.get("role") or "user"),
                    "content": str(t.get("content") or t.get("text") or ""),
                    "created_at": t.get("timestamp") or t.get("created_at") or None,
                    "source": "local_export",
                }
                for idx, t in enumerate(turns)
                if str(t.get("content") or t.get("text") or "").strip()
            ]
    return []


def get_conversations(session_id: str) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    source = "Supabase / PostgreSQL"
    try:
        with psycopg.connect(_dsn(), connect_timeout=8) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute(
                    """
                    SELECT id, user_id, role, content, created_at, trace_id, trace_span_id, livekit_item_id
                    FROM conversations
                    WHERE session_id = %s
                    ORDER BY created_at ASC
                    LIMIT 200
                    """,
                    (session_id,),
                )
                rows = cur.fetchall()
                for row_id, user_id, role, content, created_at, trace_id, trace_span_id, livekit_item_id in rows:
                    messages.append(
                        {
                            "id": str(row_id),
                            "user_id": user_id,
                            "role": role,
                            "content": content,
                            "created_at": created_at.isoformat() if created_at else None,
                            "trace_id": trace_id,
                            "trace_span_id": trace_span_id,
                            "livekit_item_id": livekit_item_id,
                            "source": "database",
                        }
                    )
    except Exception as exc:
        source = f"DB接続エラー ({type(exc).__name__})"

    if not messages:
        local = _fallback_local_conversation(session_id)
        if local:
            messages = local
            source = "ローカル export (session_input.json)"

    return {"session_id": session_id, "source": source, "messages": messages}


def list_annotations(target_type: str | None = None, target_id: str | None = None) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    with psycopg.connect(_dsn(), connect_timeout=8) as conn:
        with conn.cursor() as cur:
            cur.execute(ANNOTATIONS_DDL)
            conn.commit()
            conditions: list[str] = []
            params: list[Any] = []
            if target_type:
                conditions.append("target_type = %s")
                params.append(target_type)
            if target_id:
                conditions.append("target_id = %s")
                params.append(target_id)
            where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""
            cur.execute(
                f"""
                SELECT id, target_type, target_id, actor, comment, label, manual_score, state, revision, created_at
                FROM lab_annotations
                {where_sql}
                ORDER BY created_at DESC
                LIMIT 200
                """,
                params,
            )
            for r in cur.fetchall():
                items.append(
                    {
                        "id": str(r[0]),
                        "target_type": r[1],
                        "target_id": r[2],
                        "actor": r[3],
                        "comment": r[4],
                        "label": r[5],
                        "manual_score": float(r[6]) if r[6] is not None else None,
                        "state": r[7],
                        "revision": int(r[8]),
                        "created_at": r[9].isoformat() if r[9] else None,
                    }
                )
    return {"items": items}


def add_annotation(payload: dict[str, Any]) -> dict[str, Any]:
    target_type = str(payload.get("target_type") or "").strip()
    target_id = str(payload.get("target_id") or "").strip()
    comment = str(payload.get("comment") or "").strip()
    label = str(payload.get("label") or "").strip()
    state = str(payload.get("state") or "reviewed").strip()
    actor = str(payload.get("actor") or "reviewer").strip()
    manual_score = payload.get("manual_score")
    if target_type not in ("session", "trace", "span", "finding", "metric_result", "evaluation"):
        raise ValueError("Invalid target_type")
    if not target_id or not comment:
        raise ValueError("target_id and comment are required")
    if manual_score is not None:
        manual_score = float(manual_score)
        if not 0.0 <= manual_score <= 1.0:
            raise ValueError("manual_score must be between 0 and 1")

    new_id = uuid.uuid4()
    with psycopg.connect(_dsn(), connect_timeout=8) as conn:
        with conn.cursor() as cur:
            cur.execute(ANNOTATIONS_DDL)
            cur.execute(
                """
                INSERT INTO lab_annotations (id, target_type, target_id, actor, comment, label, manual_score, state)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING created_at
                """,
                (new_id, target_type, target_id, actor, comment, label, manual_score, state),
            )
            created_at = cur.fetchone()[0]
            conn.commit()
    return {
        "id": str(new_id),
        "target_type": target_type,
        "target_id": target_id,
        "actor": actor,
        "comment": comment,
        "label": label,
        "manual_score": manual_score,
        "state": state,
        "revision": 1,
        "created_at": created_at.isoformat() if created_at else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_conv = sub.add_parser("conversations")
    p_conv.add_argument("session_id")

    p_list = sub.add_parser("list-annotations")
    p_list.add_argument("--target-type", default=None)
    p_list.add_argument("--target-id", default=None)

    sub.add_parser("add-annotation")

    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.cmd == "conversations":
        print(json.dumps(get_conversations(args.session_id), ensure_ascii=True))
    elif args.cmd == "list-annotations":
        print(json.dumps(list_annotations(args.target_type, args.target_id), ensure_ascii=True))
    elif args.cmd == "add-annotation":
        raw_in = sys.stdin.read()
        payload = json.loads(raw_in)
        print(json.dumps(add_annotation(payload), ensure_ascii=True))


if __name__ == "__main__":
    main()
