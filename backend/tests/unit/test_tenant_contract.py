import inspect
from uuid import UUID

from app.database.tenant import APPLICATION_ROLE, assume_application_role, bind_organization


def test_tenant_binding_accepts_only_a_server_side_uuid() -> None:
    signature = inspect.signature(bind_organization)
    assert list(signature.parameters) == ["session", "organization_id"]
    assert signature.parameters["organization_id"].annotation is UUID
    source = inspect.getsource(bind_organization)
    assert "header" not in source.lower()
    assert "x-organization-id" not in source.lower()


def test_application_role_switch_does_not_read_headers() -> None:
    source = inspect.getsource(assume_application_role).lower()
    assert "header" not in source
    assert APPLICATION_ROLE == "rag_app"
