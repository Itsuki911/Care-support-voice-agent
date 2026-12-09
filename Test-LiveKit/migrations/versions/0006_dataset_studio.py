"""Dataset Studio metadata and evaluation ledger."""

from alembic import op

revision = "0006_dataset_studio"
down_revision = "0005_conversation_trace_context"


def upgrade():
    op.execute("""
        CREATE TABLE studio_dataset (
            id uuid PRIMARY KEY,
            name text NOT NULL,
            description text NOT NULL,
            category text NOT NULL CHECK (category IN ('Voice', 'Text')),
            purpose text NOT NULL,
            language text NOT NULL,
            consent boolean NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE studio_version (
            id uuid PRIMARY KEY,
            dataset_id uuid NOT NULL REFERENCES studio_dataset(id),
            number integer NOT NULL,
            state text NOT NULL CHECK (state IN ('Draft', 'Published', 'Archived')),
            source text NOT NULL,
            revision integer NOT NULL DEFAULT 0,
            rows jsonb NOT NULL,
            validation jsonb,
            files jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (dataset_id, number)
        )
    """)
    for state in ("Draft", "Published"):
        op.execute(f"""
            CREATE UNIQUE INDEX studio_one_{state.lower()}
            ON studio_version (dataset_id) WHERE state = '{state}'
        """)
    op.execute("""
        CREATE TABLE studio_audio (
            dataset_id uuid NOT NULL REFERENCES studio_dataset(id),
            id text NOT NULL,
            wav bytea,
            drive_id text,
            PRIMARY KEY (dataset_id, id),
            CHECK (wav IS NOT NULL OR drive_id IS NOT NULL)
        )
    """)
    op.execute("""
        CREATE TABLE studio_run (
            id uuid PRIMARY KEY,
            version_id uuid NOT NULL REFERENCES studio_version(id),
            config jsonb NOT NULL,
            quote jsonb NOT NULL,
            state text NOT NULL CHECK (state IN (
                'Quoted','Superseded','Queued','Running','Completed','Failed','Stopped'
            )),
            first_approved_at timestamptz NOT NULL DEFAULT now(),
            second_approved_at timestamptz,
            cap numeric,
            stop_requested boolean NOT NULL DEFAULT false,
            reason text,
            trace_id text,
            results jsonb NOT NULL DEFAULT '[]'
        )
    """)
    op.execute("""
        CREATE TABLE studio_charge (
            id uuid PRIMARY KEY,
            run_id uuid NOT NULL REFERENCES studio_run(id),
            component text NOT NULL,
            model text NOT NULL,
            reserved numeric NOT NULL,
            actual numeric,
            usage jsonb
        )
    """)


def downgrade():
    for table in ("studio_charge", "studio_run", "studio_audio", "studio_version", "studio_dataset"):
        op.drop_table(table)
