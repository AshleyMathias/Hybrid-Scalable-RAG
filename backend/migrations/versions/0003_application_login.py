"""Allow the application role to log in.

Revision ID: 0003_application_login
Revises: 0002_ingestion_foundation
Create Date: 2026-12-17

rag_app stays a non-owner without BYPASSRLS. Its password comes from
DATABASE_URL at migrate time and is not stored in this file.
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text
from sqlalchemy.engine import make_url

revision: str = "0003_application_login"
down_revision: str | None = "0002_ingestion_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from app.core.config import get_settings

    password = make_url(str(get_settings().database_url)).password
    if not isinstance(password, str) or password == "":
        raise RuntimeError("DATABASE_URL must include the rag_app password.")
    op.execute(
        text("SELECT set_config('app.role_password', :password, true)").bindparams(
            password=password
        )
    )
    op.execute(
        """
        DO $body$
        BEGIN
          EXECUTE format(
            'ALTER ROLE rag_app WITH LOGIN PASSWORD %L',
            current_setting('app.role_password')
          );
        END
        $body$
        """
    )
    op.execute("ALTER ROLE rag_app NOSUPERUSER NOBYPASSRLS")
    op.execute(
        """
        DO $body$
        BEGIN
          EXECUTE format(
            'GRANT CONNECT ON DATABASE %I TO rag_app',
            current_database()
          );
        END
        $body$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO rag_app")


def downgrade() -> None:
    op.execute("REVOKE USAGE ON SCHEMA public FROM rag_app")
    op.execute(
        """
        DO $body$
        BEGIN
          EXECUTE format(
            'REVOKE CONNECT ON DATABASE %I FROM rag_app',
            current_database()
          );
        END
        $body$
        """
    )
    op.execute("ALTER ROLE rag_app NOLOGIN")
