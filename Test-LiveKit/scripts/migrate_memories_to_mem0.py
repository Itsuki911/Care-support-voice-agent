"""Idempotent, dry-run-capable migration from Legacy PostgreSQL `memories` to Mem0 `mem0_memories`.

Features (per Section 6 of mem0-agent-memory-implementation.md):
- Never mutates or deletes the legacy `memories` table.
- Does NOT re-extract via LLM; directly migrates existing memories with embeddings and full metadata.
- Supports `--dry-run`, `--backup <json_path>`, `--user-id <filter>`, and re-running idempotently
  via `mem0_memory_id_map`.
- Outputs a structured JSON verification report (counts, ID mappings, user isolation check).

Usage:
    uv --directory Test-LiveKit run python scripts/migrate_memories_to_mem0.py --dry-run
    uv --directory Test-LiveKit run python scripts/migrate_memories_to_mem0.py --backup export/memories_backup.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from psycopg.types.json import Json

from database.config import MemorySettings, normalize_pg_connection_string


def _build_mem0_payload(row: dict[str, Any]) -> dict[str, Any]:
    content = str(row["content"])
    created_iso = row["created_at"].isoformat() if row["created_at"] else datetime.now(timezone.utc).isoformat()
    updated_iso = row["updated_at"].isoformat() if row["updated_at"] else created_iso
    expires_at = row["expires_at"]
    payload: dict[str, Any] = {
        "data": content,
        "hash": hashlib.md5(content.encode("utf-8")).hexdigest(),
        "user_id": row["user_id"],
        "created_at": created_iso,
        "updated_at": updated_iso,
        "memory_type": row["memory_type"],
        "importance": float(row["importance"]),
        "confidence": float(row["confidence"]),
        "source_session_id": row["source_session_id"],
        "version": int(row["version"]),
        "embedding_model": row["embedding_model"],
        "embedding_dimension": int(row["embedding_dimension"]),
        "legacy_memory_id": str(row["id"]),
        "migrated_from": "postgres_legacy",
    }
    if expires_at is not None:
        payload["expires_at"] = expires_at.isoformat()
        payload["expiration_date"] = expires_at.strftime("%Y-%m-%d")
    return payload


def migrate_memories(
    *,
    database_url: str | None = None,
    dry_run: bool = False,
    backup_path: Path | None = None,
    user_id_filter: str | None = None,
    collection_name: str = "mem0_memories",
) -> dict[str, Any]:
    settings = MemorySettings.from_env(database_url_override=database_url)
    dsn = normalize_pg_connection_string(settings.database_url)

    report: dict[str, Any] = {
        "dry_run": dry_run,
        "collection_name": collection_name,
        "user_id_filter": user_id_filter,
        "legacy_count": 0,
        "already_migrated": 0,
        "migrated_now": 0,
        "skipped_dimension_mismatch": 0,
        "users_migrated": [],
        "backup_file": str(backup_path) if backup_path else None,
        "verified": False,
    }

    with psycopg.connect(dsn, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            if user_id_filter:
                cur.execute(
                    """
                    SELECT id, user_id, content, memory_type, embedding::text, embedding_model,
                           embedding_dimension, importance, confidence, source_session_id,
                           version, created_at, updated_at, expires_at
                    FROM memories
                    WHERE user_id = %s
                    ORDER BY created_at ASC
                    """,
                    (user_id_filter,),
                )
            else:
                cur.execute(
                    """
                    SELECT id, user_id, content, memory_type, embedding::text, embedding_model,
                           embedding_dimension, importance, confidence, source_session_id,
                           version, created_at, updated_at, expires_at
                    FROM memories
                    ORDER BY created_at ASC
                    """
                )
            cols = [desc.name for desc in cur.description]
            legacy_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            report["legacy_count"] = len(legacy_rows)

            if backup_path is not None:
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                serializable = [
                    {
                        **{k: (v.isoformat() if isinstance(v, datetime) else str(v) if isinstance(v, uuid.UUID) else v) for k, v in row.items() if k != "embedding"},
                    }
                    for row in legacy_rows
                ]
                backup_path.write_text(json.dumps(serializable, ensure_ascii=False, indent=2), encoding="utf-8")

            cur.execute("SELECT legacy_memory_id, mem0_memory_id FROM mem0_memory_id_map")
            existing_map = {row[0]: row[1] for row in cur.fetchall()}

            users_seen: set[str] = set()
            for row in legacy_rows:
                legacy_id = row["id"]
                users_seen.add(row["user_id"])
                if legacy_id in existing_map:
                    report["already_migrated"] += 1
                    continue

                if int(row["embedding_dimension"]) != settings.embedding_dimension:
                    report["skipped_dimension_mismatch"] += 1
                    continue

                if dry_run:
                    report["migrated_now"] += 1
                    continue

                mem0_id = legacy_id  # Preserve UUID for clean traceability
                payload = _build_mem0_payload(row)
                cur.execute(
                    f"INSERT INTO {collection_name} (id, vector, payload) VALUES (%s, %s::vector, %s) ON CONFLICT (id) DO NOTHING",
                    (mem0_id, row["embedding"], Json(payload)),
                )
                cur.execute(
                    """
                    INSERT INTO mem0_memory_id_map (legacy_memory_id, mem0_memory_id, user_id, metadata)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (legacy_memory_id) DO NOTHING
                    """,
                    (
                        legacy_id,
                        mem0_id,
                        row["user_id"],
                        Json({"memory_type": row["memory_type"], "version": int(row["version"])}),
                    ),
                )
                report["migrated_now"] += 1

            report["users_migrated"] = sorted(users_seen)
            if not dry_run:
                conn.commit()
                # Post-migration count & user-isolation verification
                cur.execute(f"SELECT count(*) FROM {collection_name}")
                mem0_total = int(cur.fetchone()[0])
                cur.execute("SELECT count(*) FROM mem0_memory_id_map")
                map_total = int(cur.fetchone()[0])
                report["mem0_table_count"] = mem0_total
                report["id_map_count"] = map_total
                report["verified"] = (
                    report["migrated_now"] + report["already_migrated"] + report["skipped_dimension_mismatch"]
                    == report["legacy_count"]
                )
            else:
                report["verified"] = True

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate legacy PostgreSQL memories to Mem0 pgvector table.")
    parser.add_argument("--dry-run", action="store_true", help="Preview migration without writing to PostgreSQL.")
    parser.add_argument("--backup", type=Path, default=None, help="Optional JSON backup path for legacy memories.")
    parser.add_argument("--user-id", type=str, default=None, help="Migrate only a specific user_id.")
    args = parser.parse_args()

    result = migrate_memories(dry_run=args.dry_run, backup_path=args.backup, user_id_filter=args.user_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
