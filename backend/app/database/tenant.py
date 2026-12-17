"""Transaction-local tenant setting for future row-level security.

Organization ids must come from an authenticated server session. This module
does not read headers, query parameters, or request bodies. Client-supplied
organization ids are not a tenant boundary.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SET_ORGANIZATION = text("SELECT set_config('app.organization_id', :organization_id, true)")
_CURRENT_ORGANIZATION = text("SELECT current_organization_id()")
_ASSUME_APPLICATION_ROLE = text("SET LOCAL ROLE rag_app")
APPLICATION_ROLE = "rag_app"


async def assume_application_role(session: AsyncSession) -> None:
    """Use rag_app for the rest of this transaction.

    The application logs in as rag_app. This remains so a migration-owner
    connection cannot bypass row-level security inside a repository call.
    SET LOCAL resets at commit, so a pooled connection cannot keep the role.
    """

    await session.execute(_ASSUME_APPLICATION_ROLE)


async def bind_organization(session: AsyncSession, organization_id: UUID) -> None:
    """Set `app.organization_id` for the current transaction only."""

    await session.execute(_SET_ORGANIZATION, {"organization_id": str(organization_id)})


async def current_organization_id(session: AsyncSession) -> UUID | None:
    result = await session.execute(_CURRENT_ORGANIZATION)
    value = result.scalar_one()
    if value is None:
        return None
    return value if isinstance(value, UUID) else UUID(str(value))
