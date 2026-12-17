"""Alembic environment. Migrations connect with MIGRATION_DATABASE_URL."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.database.base import Base
from app.modules.documents.orm import ChunkRow, DocumentRow
from app.modules.identity.orm import OrganizationRow, UserRow
from app.modules.ingestion.orm import IngestionJobRow, OutboxEventRow
from app.modules.knowledge.orm import KnowledgeBaseRow

_REGISTERED_TABLES = (
    OrganizationRow,
    UserRow,
    KnowledgeBaseRow,
    DocumentRow,
    ChunkRow,
    IngestionJobRow,
    OutboxEventRow,
)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
if not _REGISTERED_TABLES:
    raise RuntimeError("Document tables were not imported.")


def _migration_database_url() -> str:
    url = get_settings().migration_database_url
    if url is None:
        raise RuntimeError("MIGRATION_DATABASE_URL is required for migrations.")
    return str(url)


config.set_main_option("sqlalchemy.url", _migration_database_url())


def run_migrations_offline() -> None:
    context.configure(
        url=_migration_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}) or {},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
