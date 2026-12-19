"""Initial 6-schema foundation for Agent Memory System.

Schemas: identity, memory, conversation, runtime, queue, audit
(Design: AGENT_MEMORY_SYSTEM_DETAILED_DESIGN.md Section 6)

Revision ID: 0001_six_schema_foundation
Revises: None
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op

revision = "0001_six_schema_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    for schema in ("identity", "memory", "conversation", "runtime", "queue", "audit"):
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    # 6.1 identity
    op.execute(
        """
        CREATE TABLE identity.users (
            id VARCHAR(128) PRIMARY KEY,
            display_name VARCHAR(255),
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    # 6.4 runtime (created before conversation/memory_sources for FK references)
    op.execute(
        """
        CREATE TABLE runtime.sessions (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            controller_session_id VARCHAR(255) NOT NULL UNIQUE,
            agent_id VARCHAR(128) NOT NULL,
            config_version VARCHAR(128) NOT NULL,
            owner_epoch BIGINT NOT NULL DEFAULT 1,
            state VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ended_at TIMESTAMPTZ,
            UNIQUE (id, user_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_runtime_sessions_user ON runtime.sessions (user_id, started_at DESC)")

    op.execute(
        """
        CREATE TABLE runtime.state_snapshots (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL,
            session_id UUID NOT NULL,
            epoch BIGINT NOT NULL,
            revision BIGINT NOT NULL,
            state JSONB NOT NULL DEFAULT '{}'::jsonb,
            saved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (session_id, user_id) REFERENCES runtime.sessions(id, user_id),
            UNIQUE (session_id, epoch, revision)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE runtime.tool_executions (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL,
            session_id UUID NOT NULL,
            external_execution_id VARCHAR(128) NOT NULL,
            tool_name VARCHAR(128) NOT NULL,
            result_ref VARCHAR(512),
            sensitivity VARCHAR(20) NOT NULL DEFAULT 'normal',
            trust VARCHAR(20) NOT NULL DEFAULT 'untrusted',
            status VARCHAR(20) NOT NULL DEFAULT 'COMPLETED',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (session_id, user_id) REFERENCES runtime.sessions(id, user_id),
            UNIQUE (session_id, external_execution_id),
            UNIQUE (id, user_id)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE runtime.config_snapshots (
            session_id UUID PRIMARY KEY REFERENCES runtime.sessions(id),
            config_version VARCHAR(128) NOT NULL,
            config JSONB NOT NULL,
            checksum VARCHAR(128) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    # 6.3 conversation
    op.execute(
        """
        CREATE TABLE conversation.messages (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL,
            session_id UUID NOT NULL,
            turn_id VARCHAR(128) NOT NULL,
            sequence BIGINT NOT NULL,
            role VARCHAR(16) NOT NULL,
            content TEXT NOT NULL,
            source_event_id UUID NOT NULL UNIQUE,
            trace_id VARCHAR(64),
            livekit_item_id VARCHAR(255),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (session_id, user_id) REFERENCES runtime.sessions(id, user_id),
            UNIQUE (session_id, sequence),
            UNIQUE (id, user_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_conv_messages_user_created ON conversation.messages (user_id, created_at DESC)")

    op.execute(
        """
        CREATE TABLE conversation.summaries (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL,
            session_id UUID NOT NULL,
            from_seq BIGINT NOT NULL,
            to_seq BIGINT NOT NULL,
            content TEXT NOT NULL,
            config_version VARCHAR(128) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (from_seq <= to_seq),
            FOREIGN KEY (session_id, user_id) REFERENCES runtime.sessions(id, user_id),
            UNIQUE (session_id, from_seq, to_seq, config_version)
        )
        """
    )

    # 6.2 memory
    op.execute(
        """
        CREATE TABLE memory.embedding_profiles (
            id UUID PRIMARY KEY,
            provider VARCHAR(64) NOT NULL,
            model VARCHAR(128) NOT NULL,
            dimension INT NOT NULL CHECK (dimension > 0),
            collection VARCHAR(128) NOT NULL UNIQUE,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE memory.memory_registry (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            mem0_id UUID,
            collection VARCHAR(128) NOT NULL,
            type VARCHAR(20) NOT NULL CHECK (type IN ('episodic', 'semantic', 'procedural')),
            state VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            version INT NOT NULL DEFAULT 1 CHECK (version >= 1),
            importance REAL NOT NULL DEFAULT 0.5 CHECK (importance >= 0.0 AND importance <= 1.0),
            confidence REAL NOT NULL DEFAULT 0.8 CHECK (confidence >= 0.0 AND confidence <= 1.0),
            embedding_profile_id UUID NOT NULL REFERENCES memory.embedding_profiles(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_accessed_at TIMESTAMPTZ,
            expires_at TIMESTAMPTZ,
            deleted_at TIMESTAMPTZ,
            UNIQUE (collection, mem0_id),
            UNIQUE (id, user_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_memory_registry_user_state_type ON memory.memory_registry (user_id, state, type, updated_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_memory_registry_user_expires ON memory.memory_registry (user_id, state, expires_at)"
    )

    op.execute(
        """
        CREATE TABLE memory.memory_sources (
            id UUID PRIMARY KEY,
            memory_id UUID NOT NULL,
            user_id VARCHAR(128) NOT NULL,
            session_id UUID,
            message_id UUID,
            tool_execution_id UUID,
            source_kind VARCHAR(20) NOT NULL,
            generation_method VARCHAR(32) NOT NULL,
            confidence REAL NOT NULL DEFAULT 0.8,
            source_hash VARCHAR(128),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (memory_id, user_id) REFERENCES memory.memory_registry(id, user_id),
            FOREIGN KEY (session_id, user_id) REFERENCES runtime.sessions(id, user_id),
            FOREIGN KEY (message_id, user_id) REFERENCES conversation.messages(id, user_id),
            FOREIGN KEY (tool_execution_id, user_id) REFERENCES runtime.tool_executions(id, user_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_memory_sources_memory ON memory.memory_sources (memory_id)")

    op.execute(
        """
        CREATE TABLE memory.legacy_id_map (
            legacy_id UUID PRIMARY KEY,
            memory_id UUID NOT NULL REFERENCES memory.memory_registry(id),
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            migration_run_id UUID NOT NULL,
            migrated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    # 6.5 queue
    op.execute(
        """
        CREATE TABLE queue.memory_tasks (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            session_id UUID,
            event_id UUID NOT NULL UNIQUE,
            task_type VARCHAR(32) NOT NULL,
            dedup_key VARCHAR(255) NOT NULL UNIQUE,
            config_version VARCHAR(128) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'ACCEPTED',
            attempt INT NOT NULL DEFAULT 0,
            next_run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            lease_until TIMESTAMPTZ,
            owner_token BIGINT,
            error_code VARCHAR(64),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (session_id, user_id) REFERENCES runtime.sessions(id, user_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_queue_tasks_status_next ON queue.memory_tasks (status, next_run_at)")

    op.execute(
        """
        CREATE TABLE queue.outbox (
            id UUID PRIMARY KEY,
            task_id UUID NOT NULL REFERENCES queue.memory_tasks(id),
            event_id UUID NOT NULL UNIQUE,
            payload JSONB NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            stream_id VARCHAR(128),
            publish_attempt INT NOT NULL DEFAULT 0,
            next_publish_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            published_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX ix_queue_outbox_status_next ON queue.outbox (status, next_publish_at)")

    op.execute(
        """
        CREATE TABLE queue.operations (
            id UUID PRIMARY KEY,
            task_id UUID NOT NULL REFERENCES queue.memory_tasks(id),
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            memory_id UUID REFERENCES memory.memory_registry(id),
            action VARCHAR(16) NOT NULL,
            expected_version INT,
            target_version INT,
            state VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            provider_ref VARCHAR(128),
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            finished_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX ix_queue_operations_task_state ON queue.operations (task_id, state)")

    op.execute(
        """
        CREATE TABLE queue.user_write_locks (
            user_id VARCHAR(128) PRIMARY KEY REFERENCES identity.users(id),
            holder VARCHAR(128) NOT NULL,
            fence BIGINT NOT NULL DEFAULT 1,
            lease_until TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    # 6.6 audit
    op.execute(
        """
        CREATE TABLE audit.memory_history (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            memory_id UUID REFERENCES memory.memory_registry(id) ON DELETE SET NULL,
            operation_id UUID UNIQUE REFERENCES queue.operations(id) ON DELETE SET NULL,
            action VARCHAR(16) NOT NULL,
            old_version INT,
            new_version INT,
            reason_code VARCHAR(64) NOT NULL,
            change_summary JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute("CREATE INDEX ix_audit_history_user_created ON audit.memory_history (user_id, created_at DESC)")

    op.execute(
        """
        CREATE TABLE audit.approvals (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128) NOT NULL REFERENCES identity.users(id),
            operation_id UUID NOT NULL REFERENCES queue.operations(id),
            action VARCHAR(32) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            approver_id VARCHAR(128),
            request_hash VARCHAR(128) NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            decided_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE audit.security_events (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128),
            principal_id VARCHAR(128),
            event_type VARCHAR(32) NOT NULL,
            target_ref VARCHAR(128),
            outcome VARCHAR(20) NOT NULL,
            trace_id VARCHAR(64),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE audit.reconciliation_issues (
            id UUID PRIMARY KEY,
            user_id VARCHAR(128),
            operation_id UUID,
            memory_id UUID,
            issue_type VARCHAR(32) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'OPEN',
            detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            resolved_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_audit_reconciliation_status ON audit.reconciliation_issues (status, detected_at DESC)"
    )


def downgrade() -> None:
    for schema in ("audit", "queue", "memory", "conversation", "runtime", "identity"):
        op.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
