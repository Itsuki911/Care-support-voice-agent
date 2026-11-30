"""Save trace context for newly recorded conversation messages.

Revision ID: 0005_conversation_trace_context
Revises: 0004_mem0_memory_schema
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_conversation_trace_context"
down_revision = "0004_mem0_memory_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("trace_id", sa.String(32), nullable=True))
    op.add_column("conversations", sa.Column("trace_span_id", sa.String(16), nullable=True))
    op.add_column("conversations", sa.Column("livekit_item_id", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "livekit_item_id")
    op.drop_column("conversations", "trace_span_id")
    op.drop_column("conversations", "trace_id")
