import inspect
from uuid import UUID

from app.database.tenant import bind_organization


def test_tenant_binding_accepts_only_a_server_side_uuid() -> None:
    signature = inspect.signature(bind_organization)
    assert list(signature.parameters) == ["session", "organization_id"]
    assert signature.parameters["organization_id"].annotation is UUID
    source = inspect.getsource(bind_organization)
    assert "header" not in source.lower()
    assert "x-organization-id" not in source.lower()
