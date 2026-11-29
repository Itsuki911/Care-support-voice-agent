"""Add Mem0 pgvector table, legacy-to-Mem0 ID map, and memory_history audit columns.

Revision ID: 0004_mem0_memory_schema
Revises: 0003_secretary_schema
Create Date: 2026-11-29
"""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_mem0_memory_schema"
down_revision = "0003_secretary_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    dims = int(os.getenv("EMBEDDING_DIMENSION") or "768")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # 1. Mem0 dedicated pgvector table (matches mem0ai==2.2.1 PGVector schema)
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS mem0_memories (
            id UUID PRIMARY KEY,
            vector vector({dims}),
            payload JSONB
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS mem0_memories_hnsw_idx
        ON mem0_memories USING hnsw (vector vector_cosine_ops)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS mem0_memories_text_lemmatized_idx
        ON mem0_memories USING gin (to_tsvector('simple', payload->>'text_lemmatized'))
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_mem0_memories_user_id
        ON mem0_memories ((payload->>'user_id'))
        """
    )

    # 2. Legacy <-> Mem0 ID mapping table for idempotent migration & rollback audit
    op.create_table(
        "mem0_memory_id_map",
        sa.Column("legacy_memory_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("mem0_memory_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("migrated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_mem0_memory_id_map_user", "mem0_memory_id_map", ["user_id"])

    # 3. Extend memory_history to support Mem0 audit entries without breaking legacy FK
    op.add_column(
        "memory_history",
        sa.Column("backend", sa.String(length=32), nullable=False, server_default="postgres"),
    )
    op.add_column(
        "memory_history",
        sa.Column("external_memory_id", sa.String(length=128), nullable=True),
    )
    op.create_index(
        "ix_memory_history_backend_ext",
        "memory_history",
        ["backend", "external_memory_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_memory_history_backend_ext", table_name="memory_history")
    op.drop_column("memory_history", "external_memory_id")
    op.drop_column("memory_history", "backend")
    op.drop_index("ix_mem0_memory_id_map_user", table_name="mem0_memory_id_map")
    op.drop_table("mem0_memory_id_map")
    op.execute("DROP TABLE IF EXISTS mem0_memories")
