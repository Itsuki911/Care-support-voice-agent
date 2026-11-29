"""Read-only memory table counts, memory_type breakdown, and history metadata for the local dashboard."""

from __future__ import annotations

import json
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from agent_runtime_config import load_runtime_config

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
url = os.getenv("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://", 1)
if not url:
    raise SystemExit(1)

runtime_cfg = {}
try:
    runtime_cfg = load_runtime_config()
except Exception:
    runtime_cfg = {}

active_backend = runtime_cfg.get("memory", {}).get("memory_backend") or os.getenv("MEMORY_BACKEND", "postgres")

with psycopg.connect(url, connect_timeout=5) as conn:
    with conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        counts: dict[str, int] = {}
        for name in ("users", "conversations", "memories", "memory_history", "mem0_memories", "mem0_memory_id_map"):
            cur.execute("SELECT to_regclass(%s)", (name,))
            exists = cur.fetchone()[0] is not None
            if exists:
                cur.execute("SELECT count(*) FROM " + name)
                counts[name] = int(cur.fetchone()[0])
            else:
                counts[name] = 0

        type_counts: dict[str, int] = {}
        if active_backend == "mem0" and counts.get("mem0_memories", 0) > 0:
            cur.execute(
                """
                SELECT COALESCE(payload->>'memory_type', 'fact') AS mtype, count(*)
                FROM mem0_memories
                GROUP BY mtype
                ORDER BY count(*) DESC
                """
            )
            type_counts = {str(mtype): int(cnt) for mtype, cnt in cur.fetchall()}
        elif counts.get("memories", 0) > 0:
            cur.execute(
                """
                SELECT memory_type, count(*)
                FROM memories
                GROUP BY memory_type
                ORDER BY count(*) DESC
                """
            )
            type_counts = {str(mtype): int(cnt) for mtype, cnt in cur.fetchall()}

        cur.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_name = 'memory_history' AND column_name = 'backend'
            """
        )
        has_backend_col = cur.fetchone() is not None
        if has_backend_col:
            cur.execute(
                "SELECT action, created_at, backend FROM memory_history ORDER BY created_at DESC LIMIT 30"
            )
            history = [
                {"action": action, "created_at": timestamp.isoformat(), "backend": backend}
                for action, timestamp, backend in cur.fetchall()
            ]
        else:
            cur.execute("SELECT action, created_at FROM memory_history ORDER BY created_at DESC LIMIT 30")
            history = [
                {"action": action, "created_at": timestamp.isoformat(), "backend": "postgres"}
                for action, timestamp in cur.fetchall()
            ]

print(
    json.dumps(
        {
            "active_backend": active_backend,
            "counts": counts,
            "type_counts": type_counts,
            "history": history,
        }
    )
)
