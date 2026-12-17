"""Document, chunk, ingestion-job, and outbox tables.

Revision ID: 0002_ingestion_foundation
Revises: 0001_rls_foundation
Create Date: 2026-12-17

Parents exist so the composite foreign keys are real. Memberships, sessions,
and authentication are not part of this revision. rag_app is the role that
must read and write tenant rows. The migration user remains the owner and is
expected to be able to bypass row-level security, so request code sets the
local role before touching these tables.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_ingestion_foundation"
down_revision: str | None = "0001_rls_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_TABLES = (
    "organizations",
    "knowledge_bases",
    "documents",
    "chunks",
    "ingestion_jobs",
    "outbox_events",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute(_CREATE_ROLE)
    op.execute("ALTER ROLE rag_app NOLOGIN NOBYPASSRLS")
    op.execute("GRANT rag_app TO CURRENT_USER")
    for statement in _TABLES:
        op.execute(statement)
    for statement in _INDEXES:
        op.execute(statement)
    _enable_rls("organizations", "id = current_organization_id()")
    for table in _TENANT_TABLES[1:]:
        _enable_rls(table, "organization_id = current_organization_id()")
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE, DELETE ON
          organizations, knowledge_bases, documents, chunks, ingestion_jobs, outbox_events
        TO rag_app
        """
    )
    op.execute(
        """
        GRANT REFERENCES ON users, organizations, knowledge_bases, documents, chunks
        TO rag_app
        """
    )


def downgrade() -> None:
    for table in reversed(_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    for table in (
        "chunks",
        "ingestion_jobs",
        "outbox_events",
        "documents",
        "knowledge_bases",
        "users",
        "organizations",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("DROP EXTENSION IF EXISTS citext")
    op.execute(_DROP_ROLE)


def _enable_rls(table: str, expression: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} USING ({expression}) WITH CHECK ({expression})"
    )


_CREATE_ROLE = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_app') THEN
    CREATE ROLE rag_app NOLOGIN NOBYPASSRLS;
  END IF;
END
$$
"""

_DROP_ROLE = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_app') THEN
    REVOKE rag_app FROM CURRENT_USER;
    DROP ROLE rag_app;
  END IF;
END
$$
"""

_TABLES = (
    """
    CREATE TABLE organizations (
      id uuid PRIMARY KEY,
      name text NOT NULL,
      created_at timestamptz NOT NULL,
      CONSTRAINT organizations_name_not_blank CHECK (char_length(btrim(name)) > 0)
    )
    """,
    """
    CREATE TABLE users (
      id uuid PRIMARY KEY,
      email citext NOT NULL UNIQUE,
      password_hash text NOT NULL,
      display_name text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      disabled_at timestamptz NULL,
      CONSTRAINT users_email_not_blank CHECK (char_length(btrim(email::text)) > 0),
      CONSTRAINT users_display_name_not_blank CHECK (char_length(btrim(display_name)) > 0)
    )
    """,
    """
    CREATE TABLE knowledge_bases (
      id uuid PRIMARY KEY,
      organization_id uuid NOT NULL REFERENCES organizations (id) ON DELETE RESTRICT,
      name text NOT NULL,
      description text NOT NULL DEFAULT '',
      status text NOT NULL,
      embedding_model text NOT NULL,
      embedding_dimension integer NOT NULL,
      reranker_model text NOT NULL,
      chunk_strategy text NOT NULL,
      chunk_tokens integer NOT NULL,
      chunk_overlap integer NOT NULL,
      dense_top_n integer NOT NULL,
      bm25_top_n integer NOT NULL,
      final_top_k integer NOT NULL,
      rrf_k integer NOT NULL,
      context_token_budget integer NOT NULL,
      generation_enabled boolean NOT NULL,
      published_index_version integer NOT NULL DEFAULT 0,
      created_at timestamptz NOT NULL,
      updated_at timestamptz NOT NULL,
      CONSTRAINT uq_knowledge_bases_org_id UNIQUE (organization_id, id),
      CONSTRAINT uq_knowledge_bases_org_name UNIQUE (organization_id, name),
      CONSTRAINT knowledge_bases_status CHECK (status IN ('active', 'archived')),
      CONSTRAINT knowledge_bases_dimension CHECK (embedding_dimension > 0),
      CONSTRAINT knowledge_bases_chunks CHECK (
        chunk_tokens > 0 AND chunk_overlap >= 0 AND chunk_overlap < chunk_tokens
      ),
      CONSTRAINT knowledge_bases_dense CHECK (dense_top_n BETWEEN 1 AND 250),
      CONSTRAINT knowledge_bases_bm25 CHECK (bm25_top_n BETWEEN 1 AND 250),
      CONSTRAINT knowledge_bases_final CHECK (final_top_k BETWEEN 1 AND 20),
      CONSTRAINT knowledge_bases_rrf CHECK (rrf_k >= 1),
      CONSTRAINT knowledge_bases_budget CHECK (context_token_budget > 0),
      CONSTRAINT knowledge_bases_version CHECK (published_index_version >= 0)
    )
    """,
    """
    CREATE TABLE documents (
      id uuid PRIMARY KEY,
      organization_id uuid NOT NULL REFERENCES organizations (id) ON DELETE RESTRICT,
      knowledge_base_id uuid NOT NULL,
      filename text NOT NULL,
      content_type text NOT NULL,
      byte_size bigint NOT NULL,
      checksum_sha256 text NOT NULL,
      object_key text NOT NULL UNIQUE,
      status text NOT NULL,
      error_stage text NULL,
      error_message text NULL,
      attempt_count integer NOT NULL DEFAULT 0,
      index_version integer NULL,
      chunk_count integer NOT NULL DEFAULT 0,
      created_by uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
      created_at timestamptz NOT NULL,
      ready_at timestamptz NULL,
      CONSTRAINT uq_documents_org_id UNIQUE (organization_id, id),
      CONSTRAINT uq_documents_org_kb_id UNIQUE (organization_id, knowledge_base_id, id),
      CONSTRAINT fk_documents_org_kb FOREIGN KEY (organization_id, knowledge_base_id)
        REFERENCES knowledge_bases (organization_id, id) ON DELETE RESTRICT,
      CONSTRAINT documents_status CHECK (status IN (
        'pending_upload', 'uploaded', 'parsing', 'chunking', 'embedding',
        'indexing', 'ready', 'failed', 'deleting'
      )),
      CONSTRAINT documents_counts CHECK (
        byte_size >= 0 AND attempt_count >= 0 AND chunk_count >= 0
        AND (index_version IS NULL OR index_version >= 0)
      ),
      CONSTRAINT documents_text CHECK (
        char_length(btrim(filename)) BETWEEN 1 AND 1024
        AND strpos(filename, '/') = 0
        AND strpos(filename, chr(92)) = 0
        AND char_length(btrim(content_type)) BETWEEN 1 AND 255
        AND checksum_sha256 ~ '^[0-9a-f]{64}$'
      ),
      CONSTRAINT documents_object_key CHECK (
        object_key = 'org/' || organization_id::text
          || '/kb/' || knowledge_base_id::text
          || '/doc/' || id::text || '/original'
      ),
      CONSTRAINT documents_failure CHECK (
        (
          status = 'failed'
          AND error_stage IS NOT NULL
          AND error_message IS NOT NULL
          AND char_length(btrim(error_message)) BETWEEN 1 AND 2000
        )
        OR (
          status = 'deleting'
          AND (
            error_message IS NULL
            OR char_length(btrim(error_message)) BETWEEN 1 AND 2000
          )
        )
        OR (
          status NOT IN ('failed', 'deleting')
          AND error_stage IS NULL
          AND error_message IS NULL
        )
      ),
      CONSTRAINT documents_error_stage CHECK (
        error_stage IS NULL OR error_stage IN (
          'pending_upload', 'uploaded', 'parsing', 'chunking', 'embedding', 'indexing'
        )
      ),
      CONSTRAINT documents_ready CHECK (status <> 'ready' OR ready_at IS NOT NULL)
    )
    """,
    """
    CREATE TABLE chunks (
      id uuid PRIMARY KEY,
      organization_id uuid NOT NULL,
      knowledge_base_id uuid NOT NULL,
      document_id uuid NOT NULL,
      index_version integer NOT NULL,
      chunk_index integer NOT NULL,
      parent_chunk_id uuid NULL,
      text text NOT NULL,
      token_count integer NOT NULL,
      heading_path text NULL,
      page_start integer NULL,
      page_end integer NULL,
      char_start integer NULL,
      char_end integer NULL,
      vector_indexed boolean NOT NULL DEFAULT false,
      lexical_indexed boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL,
      CONSTRAINT uq_chunks_org_id UNIQUE (organization_id, id),
      CONSTRAINT uq_chunks_org_document_id UNIQUE (organization_id, document_id, id),
      CONSTRAINT uq_chunks_identity UNIQUE (document_id, index_version, chunk_index),
      CONSTRAINT fk_chunks_document
        FOREIGN KEY (organization_id, knowledge_base_id, document_id)
        REFERENCES documents (organization_id, knowledge_base_id, id)
        ON DELETE RESTRICT,
      CONSTRAINT fk_chunks_parent
        FOREIGN KEY (organization_id, document_id, parent_chunk_id)
        REFERENCES chunks (organization_id, document_id, id)
        ON DELETE RESTRICT,
      CONSTRAINT chunks_numbers CHECK (
        index_version >= 0 AND chunk_index >= 0 AND token_count >= 0
      ),
      CONSTRAINT chunks_text_size CHECK (
        char_length(text) BETWEEN 1 AND 100000
        AND char_length(btrim(text)) > 0
      ),
      CONSTRAINT chunks_pages CHECK (
        (page_start IS NULL OR page_start >= 1)
        AND (page_end IS NULL OR page_end >= 1)
        AND (page_start IS NULL OR page_end IS NULL OR page_end >= page_start)
      ),
      CONSTRAINT chunks_chars CHECK (
        (char_start IS NULL OR char_start >= 0)
        AND (char_end IS NULL OR char_end >= 0)
        AND (char_start IS NULL OR char_end IS NULL OR char_end >= char_start)
      )
    )
    """,
    """
    CREATE TABLE ingestion_jobs (
      id uuid PRIMARY KEY,
      organization_id uuid NOT NULL,
      document_id uuid NOT NULL,
      stage text NOT NULL,
      status text NOT NULL,
      celery_task_id text NULL,
      attempt integer NOT NULL,
      started_at timestamptz NULL,
      finished_at timestamptz NULL,
      error_message text NULL,
      CONSTRAINT uq_ingestion_jobs_attempt UNIQUE (document_id, attempt),
      CONSTRAINT fk_ingestion_jobs_document
        FOREIGN KEY (organization_id, document_id)
        REFERENCES documents (organization_id, id) ON DELETE RESTRICT,
      CONSTRAINT ingestion_jobs_stage CHECK (
        stage IN ('uploaded', 'parsing', 'chunking', 'embedding', 'indexing', 'deleting')
      ),
      CONSTRAINT ingestion_jobs_status CHECK (
        status IN ('queued', 'running', 'succeeded', 'failed')
      ),
      CONSTRAINT ingestion_jobs_attempt CHECK (attempt >= 1),
      CONSTRAINT ingestion_jobs_shape CHECK (
        (
          status = 'queued'
          AND started_at IS NULL AND finished_at IS NULL AND error_message IS NULL
        )
        OR (
          status = 'running'
          AND started_at IS NOT NULL AND finished_at IS NULL AND error_message IS NULL
        )
        OR (
          status = 'succeeded'
          AND started_at IS NOT NULL AND finished_at IS NOT NULL
          AND finished_at >= started_at AND error_message IS NULL
        )
        OR (
          status = 'failed'
          AND started_at IS NOT NULL AND finished_at IS NOT NULL
          AND finished_at >= started_at
          AND error_message IS NOT NULL
          AND char_length(btrim(error_message)) BETWEEN 1 AND 2000
        )
      )
    )
    """,
    """
    CREATE TABLE outbox_events (
      id uuid PRIMARY KEY,
      organization_id uuid NOT NULL REFERENCES organizations (id) ON DELETE RESTRICT,
      aggregate_type text NOT NULL,
      aggregate_id uuid NOT NULL,
      event_type text NOT NULL,
      payload jsonb NOT NULL,
      created_at timestamptz NOT NULL,
      published_at timestamptz NULL,
      CONSTRAINT outbox_events_text CHECK (
        char_length(btrim(aggregate_type)) > 0
        AND char_length(btrim(event_type)) > 0
      )
    )
    """,
)

_INDEXES = (
    "CREATE INDEX documents_kb_status_idx ON documents (knowledge_base_id, status)",
    "CREATE INDEX documents_org_kb_idx ON documents (organization_id, knowledge_base_id)",
    "CREATE INDEX chunks_kb_version_idx ON chunks (knowledge_base_id, index_version)",
    "CREATE INDEX chunks_document_order_idx ON chunks (document_id, chunk_index)",
    "CREATE INDEX chunks_org_kb_idx ON chunks (organization_id, knowledge_base_id)",
    "CREATE INDEX ingestion_jobs_document_idx ON ingestion_jobs (document_id)",
    "CREATE INDEX ingestion_jobs_org_status_idx ON ingestion_jobs (organization_id, status)",
    """
    CREATE UNIQUE INDEX ingestion_jobs_celery_task_idx
    ON ingestion_jobs (celery_task_id)
    WHERE celery_task_id IS NOT NULL
    """,
    """
    CREATE INDEX outbox_events_org_created_idx
    ON outbox_events (organization_id, created_at)
    """,
    """
    CREATE INDEX outbox_events_unpublished_idx
    ON outbox_events (created_at)
    WHERE published_at IS NULL
    """,
)
