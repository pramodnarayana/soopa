"""
Integration tests for V1 tenant-scoped AS2 Connection testing & provisioning endpoints:
- POST /api/v1/tenants/{tenant_id}/edi/as2/profiles/provision
- POST /api/v1/tenants/{tenant_id}/edi/trading-partners/onboard-as2
- POST /api/v1/tenants/{tenant_id}/edi/as2/connections/{id}/test

All infrastructure is injected via FakeControlPlaneUnitOfWork, FakeAS2Tester,
FakeTenantSlugResolver, and FakeVault — zero real network connections or Vault required.
"""

import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext
from identity.testing.authz_fakes import StandaloneIdentityAuthzFallback
from secret_store.ports.secret_store_port import (
    Category,
    normalize_prefixed_category_ref,
)

from edi.adapters.inbound.http.dependencies.auth import (
    get_current_tenant_id,
    get_current_user_profile,
)
from edi.adapters.inbound.http.dependencies.database import get_control_plane_uow
from edi.adapters.inbound.http.dependencies.services import (
    get_as2_tester,
    get_secret_store,
    get_tenant_slug_resolver,
)
from edi.bootstrap.container import Container
from edi.module import EdiApiModule
from edi.ports.outbound.tenant_slug_resolver_port import TenantRoutingInfo
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork
from tests.test_settings import get_test_settings

pytestmark = pytest.mark.integration

TENANT_ID = "ten_as2_test"
app = FastAPI()
EdiApiModule().register_routes(app)
_container = Container()
_container.config.from_pydantic(get_test_settings())
app.state.edi_container = _container
app.state.authz_fallback_strategy = StandaloneIdentityAuthzFallback()


@app.middleware("http")
async def _attach_test_identity(request: Request, call_next) -> Response:
    request.state.identity = IdentityContext(
        subject="usr_as2_test",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("TenantAdmin",),
        permissions=(),
        claims={},
        capabilities={
            Capability.TENANT_ADMIN.value,
            Capability.EDI_AS2_READ.value,
            Capability.EDI_AS2_WRITE.value,
            Capability.EDI_PARTNERS_READ.value,
            Capability.EDI_PARTNERS_WRITE.value,
        },
    )
    return await call_next(request)


class FakeAS2Tester:
    """Controllable fake for AS2TesterPort."""

    def __init__(self, *, transport_ok: bool, result: str) -> None:
        self._transport_ok = transport_ok
        self._result = result

    async def test_connection(self, **kwargs) -> tuple[bool, str | None, str | None, str | None]:
        return self._transport_ok, self._result, "fake-sent-payload", "fake-raw-mdn"


class FakeVault:
    def normalize_category_ref(self, vault_ref: str, category: Category) -> str | None:
        return normalize_prefixed_category_ref(vault_ref, category=category)

    async def retrieve_secret(self, vault_ref: str) -> bytes:
        return b"-----BEGIN PRIVATE KEY-----\nfake\n-----END PRIVATE KEY-----"

    async def retrieve_private_key(self, vault_ref: str) -> bytes:
        return await self.retrieve_secret(vault_ref)

    async def store_private_key(
        self, private_key_pem: bytes, category: Category | None = None
    ) -> str:
        _ = (private_key_pem, category)
        return "vault_ref_123"

    async def delete_secret(self, vault_ref: str) -> None:
        pass


class FakeSlugResolver:
    async def resolve_by_slug(self, slug: str) -> TenantRoutingInfo | None:
        if slug == "acme":
            return TenantRoutingInfo(tenant_id=TENANT_ID, slug="acme", status="active")
        return None

    async def get_slug_by_tenant_id(self, tenant_id: str) -> str | None:
        return "acme" if tenant_id == TENANT_ID else None


@pytest.fixture
def fake_uow() -> FakeControlPlaneUnitOfWork:
    return FakeControlPlaneUnitOfWork()


@pytest.fixture
def client_factory(
    fake_uow: FakeControlPlaneUnitOfWork,
) -> Generator[Callable[..., TestClient], None, None]:
    active_clients: list[TestClient] = []

    def _make(*, transport_ok: bool = True, result: str = "processed") -> TestClient:
        fake_tester = FakeAS2Tester(transport_ok=transport_ok, result=result)

        app.dependency_overrides[get_control_plane_uow] = lambda: fake_uow
        app.dependency_overrides[get_current_tenant_id] = lambda: TENANT_ID
        app.dependency_overrides[get_current_user_profile] = lambda: {
            "sub": "test",
            "tenant_id": TENANT_ID,
            "permissions": ["*"],
        }
        app.dependency_overrides[get_secret_store] = lambda: FakeVault()
        app.dependency_overrides[get_as2_tester] = lambda: fake_tester
        app.dependency_overrides[get_tenant_slug_resolver] = lambda: FakeSlugResolver()

        ctx = TestClient(app)
        ctx.__enter__()
        active_clients.append(ctx)
        return ctx

    yield _make

    for ctx in active_clients:
        ctx.__exit__(None, None, None)
    app.dependency_overrides.clear()


def _onboard_as2_connection(client: TestClient) -> tuple[str, str, str]:
    """Onboards a partner + auto-provisions local AS2 profile + creates AS2 connection."""
    resp = client.post(
        f"/api/v1/tenants/{TENANT_ID}/edi/trading-partners/onboard-as2",
        json={
            "partner_name": "Mendelson",
            "remote_as2_id": "MENDELSON",
            "remote_url": "http://localhost:8080/as2/HttpReceiver",
            "encryption_algorithm": "AES256",
            "signature_algorithm": "SHA256",
            "mdn_mode": "SYNC",
            "require_signed_inbound": False,
            "require_encrypted_inbound": False,
            "create_outbound_route": False,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return (
        body["local_as2_profile"]["id"],
        body["trading_partner"]["id"],
        body["as2_connection"]["id"],
    )


def test_as2_connection_ping_success(client_factory) -> None:
    client = client_factory(
        transport_ok=True,
        result="automatic-action/MDN-sent-automatically; processed",
    )
    _, _, connection_id = _onboard_as2_connection(client)

    response = client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/connections/{connection_id}/test")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["mdn_disposition"] == "processed"
    assert data["reason"] is None


def test_as2_connection_ping_failure_mdn_auth(client_factory) -> None:
    client = client_factory(
        transport_ok=True,
        result="automatic-action/MDN-sent-automatically; processed/error: authentication-failed",
    )
    _, _, connection_id = _onboard_as2_connection(client)

    response = client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/connections/{connection_id}/test")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert "authentication-failed" in data["reason"]


def test_as2_connection_ping_connection_refused(client_factory) -> None:
    client = client_factory(
        transport_ok=False,
        result="Connection refused: [Errno 111] Connection refused",
    )
    _, _, connection_id = _onboard_as2_connection(client)

    response = client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/connections/{connection_id}/test")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert "Connection refused" in data["reason"]


def test_as2_connection_ping_not_found(client_factory) -> None:
    client = client_factory()

    response = client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/connections/{uuid.uuid4()!s}/test")

    assert response.status_code == 404


def test_initialize_local_as2_stations_returns_dual_inbox_urls(client_factory) -> None:
    client = client_factory()

    resp = client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles/initialize")
    assert resp.status_code == 200, resp.text
    stations = resp.json()
    assert len(stations) == 2
    prod = next(s for s in stations if s["environment"] == "PROD")
    test = next(s for s in stations if s["environment"] == "TEST")
    assert prod["as2_url"].startswith("https://acme.")
    assert prod["as2_url"].endswith("/inbox")
    assert prod["as2_http_url"].startswith("http://acme.")
    assert prod["as2_http_url"].endswith("/inbox")
    assert ".test.as2." in test["as2_url"]


def test_ad_hoc_sftp_test_rejects_credentials_vault_ref(client_factory) -> None:
    client = client_factory()

    resp = client.post(
        f"/api/v1/tenants/{TENANT_ID}/edi/sftp/connections/test",
        json={
            "host": "sftp.attacker.test",
            "port": 22,
            "username": "probe",
            "credentials_vault_ref": "vault://as2_key/other-tenant-secret",
        },
    )
    assert resp.status_code == 422


def test_create_sftp_connection_rejects_credentials_vault_ref(client_factory) -> None:
    client = client_factory()

    resp = client.post(
        f"/api/v1/tenants/{TENANT_ID}/edi/sftp/connections",
        json={
            "trading_partner_id": "tp_any",
            "name": "IDOR Attempt",
            "host": "sftp.attacker.test",
            "port": 22,
            "username": "probe",
            "credentials_vault_ref": "vault://as2_key/other-tenant-secret",
        },
    )
    assert resp.status_code == 422
