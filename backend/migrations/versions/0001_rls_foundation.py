"""Prepare transaction-local tenant context for row-level security.

Revision ID: 0001_rls_foundation
Revises:
Create Date: 2026-12-17
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_rls_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_organization_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        AS $$
          SELECT NULLIF(current_setting('app.organization_id', true), '')::uuid
        $$
        """
    )
    op.execute(
        """
        COMMENT ON FUNCTION current_organization_id() IS
        'Transaction-local tenant id. Set with set_config and is_local=true '
        'from the authenticated server session. Client-supplied organization '
        'ids are not trusted. Future tenant tables must ENABLE and FORCE '
        'ROW LEVEL SECURITY using organization_id = current_organization_id().'
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS current_organization_id()")
