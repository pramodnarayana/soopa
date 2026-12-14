"""Unit tests enforcing 4-Layer Local PDP capability guards on EDI self-service routers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from identity.adapters.inbound.http.guards import RequireCapability
from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext
from identity.testing.authz_fakes import StandaloneIdentityAuthzFallback

from edi.adapters.inbound.http.dependencies.auth import get_current_tenant_id
from edi.adapters.inbound.http.dependencies.database import (
    get_control_plane_uow,
    get_data_plane_uow,
)
from edi.adapters.inbound.http.dependencies.services import (
    get_certificate_generator,
    get_certificate_inspector,
    get_secret_store,
    get_tenant_slug_resolver,
)
from edi.adapters.inbound.http.presenters import safe_cert_filename
from edi.adapters.inbound.http.routers import (
    as2_connections,
    as2_settings,
    edi_envelopes,
    edi_json,
    edi_tools,
    inbound_routes,
    local_as2_profiles,
    outbound_routes,
    partner_accounts,
    sftp_connections,
    trading_partners,
    transactions,
)
from edi.adapters.inbound.http.routers.tenant import dashboard
from edi.adapters.outbound.security.certificates import (
    CryptographyCertificateGeneratorAdapter,
    CryptographyCertificateInspectorAdapter,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork, FakeTenantSlugResolver
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork, FakeVault

TENANT_ID = "ten_edi_authz"


def _build_edi_authz_app(
    identity: IdentityContext | None,
    *,
    uow: FakeControlPlaneUnitOfWork | None = None,
) -> FastAPI:
    app = FastAPI()
    app.state.authz_fallback_strategy = StandaloneIdentityAuthzFallback()

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if identity is not None:
            request.state.identity = identity
        return await call_next(request)

    app.include_router(local_as2_profiles.router)
    app.include_router(trading_partners.router)
    app.include_router(partner_accounts.router)
    app.include_router(as2_connections.router)
    app.include_router(sftp_connections.router)
    app.include_router(edi_envelopes.router)
    app.include_router(inbound_routes.router)
    app.include_router(outbound_routes.router)
    app.include_router(transactions.router)

    fake_uow = uow or FakeControlPlaneUnitOfWork()
    fake_dp_uow = FakeDataPlaneUnitOfWork()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register(TENANT_ID, "greatlakes")

    app.dependency_overrides[get_current_tenant_id] = lambda: TENANT_ID
    app.dependency_overrides[get_control_plane_uow] = lambda: fake_uow
    app.dependency_overrides[get_data_plane_uow] = lambda: fake_dp_uow
    app.dependency_overrides[get_certificate_generator] = lambda: (
        CryptographyCertificateGeneratorAdapter()
    )
    app.dependency_overrides[get_certificate_inspector] = lambda: (
        CryptographyCertificateInspectorAdapter()
    )
    app.dependency_overrides[get_secret_store] = lambda: FakeVault()
    app.dependency_overrides[get_tenant_slug_resolver] = lambda: slug_resolver
    return app


def test_every_self_service_edi_route_enforces_require_capability_for_edi_app() -> None:
    routers = (
        local_as2_profiles.router,
        trading_partners.router,
        partner_accounts.router,
        as2_connections.router,
        as2_settings.router,
        sftp_connections.router,
        edi_envelopes.router,
        edi_json.router,
        edi_tools.router,
        inbound_routes.router,
        outbound_routes.router,
        transactions.router,
        dashboard.router,
    )
    for router in routers:
        api_routes = [route for route in router.routes if isinstance(route, APIRoute)]
        assert len(api_routes) > 0
        for route in api_routes:
            guards = [
                dep.dependency
                for dep in route.dependencies
                if isinstance(dep.dependency, RequireCapability)
            ]
            assert len(guards) >= 1, f"Route {route.methods} {route.path} missing RequireCapability"
            for guard in guards:
                assert guard.app_slug == EDI_CONFIG_APP_ID


def test_unauthenticated_request_is_rejected_with_401() -> None:
    client = TestClient(_build_edi_authz_app(identity=None))
    res = client.get(f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles")
    assert res.status_code == 401


def test_read_only_viewer_can_read_but_is_blocked_from_mutations() -> None:
    viewer = IdentityContext(
        subject="usr_viewer",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("Viewer",),
        permissions=(),
        claims={},
        capabilities={
            Capability.EDI_AS2_READ.value,
            Capability.EDI_PARTNERS_READ.value,
            Capability.EDI_ROUTES_READ.value,
            Capability.EDI_TRANSACTIONS_READ.value,
        },
    )
    client = TestClient(_build_edi_authz_app(identity=viewer))

    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/trading-partners").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/accounts").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/as2/connections").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/sftp/connections").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/envelopes").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/inbound-routes").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/outbound-routes").status_code == 200
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/transactions").status_code == 200

    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/transactions/trc_1/replay",
            json={"checkpoint": "TRANSFORM"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/transactions/trc_1/modify-and-replay",
            json={"modified_payload": "ISA*00*...~"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/transactions/bulk-replay",
            json={"trace_ids": ["trc_1"], "checkpoint": "DELIVERY"},
        ).status_code
        == 403
    )

    assert (
        client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles/initialize").status_code == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/accounts",
            json={
                "trading_partner_id": "tp_1",
                "account_id": "bluebuffalo",
                "name": "Blue Buffalo",
                "match_mode": "ENVELOPE",
                "edi_envelope_id": "env_1",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/envelopes",
            json={
                "trading_partner_id": "tp_1",
                "name": "Blocked Envelope",
                "standard": "X12",
                "interchange_sender_id": "ME",
                "interchange_receiver_id": "THEM",
                "gs_sender_id": "ME",
                "gs_receiver_id": "THEM",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/inbound-routes",
            json={"name": "Blocked Route", "trading_partner_id": "tp_1", "webhook_id": "wh_1"},
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/tenants/{TENANT_ID}/edi/outbound-routes/rt_1").status_code == 403
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles/lap_1/rotate-certificate",
            json={"action": "generate"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles/lap_1/rollover-certificate"
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/trading-partners/onboard-as2",
            json={
                "partner_name": "Walmart",
                "remote_as2_id": "WALMART",
                "remote_url": "https://as2.walmart.com/inbox",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/connections/as2c_1/test").status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/sftp/connections",
            json={
                "trading_partner_id": "tp_1",
                "name": "SFTP",
                "host": "sftp.example.com",
                "port": 22,
                "username": "edi",
            },
        ).status_code
        == 403
    )


def test_edi_as2_write_capability_initializes_both_stations_atomically() -> None:
    editor = IdentityContext(
        subject="usr_edi_admin",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("EdiOperator",),
        permissions=(),
        claims={},
        capabilities={
            Capability.EDI_AS2_READ.value,
            Capability.EDI_AS2_WRITE.value,
        },
    )
    client = TestClient(_build_edi_authz_app(identity=editor))

    res = client.post(f"/api/v1/tenants/{TENANT_ID}/edi/as2/profiles/initialize")
    assert res.status_code == 200, res.text
    stations = res.json()
    assert len(stations) == 2
    assert {s["environment"] for s in stations} == {"PROD", "TEST"}
    prod = next(s for s in stations if s["environment"] == "PROD")
    test = next(s for s in stations if s["environment"] == "TEST")
    assert ".test.as2." not in prod["as2_url"]
    assert ".test.as2." in test["as2_url"]


def test_patch_outbound_route_rejects_inbound_only_fields_with_422() -> None:
    editor = IdentityContext(
        subject="usr_routes_admin",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("EdiOperator",),
        permissions=(),
        claims={},
        capabilities={
            Capability.EDI_ROUTES_READ.value,
            Capability.EDI_ROUTES_WRITE.value,
        },
    )
    client = TestClient(_build_edi_authz_app(identity=editor))
    res = client.patch(
        f"/api/v1/tenants/{TENANT_ID}/edi/outbound-routes/rt_1",
        json={"webhook_id": "wh_1", "processing_mode": "TRANSFORM"},
    )
    assert res.status_code == 422


def test_patch_inbound_route_rejects_outbound_only_fields_with_422() -> None:
    editor = IdentityContext(
        subject="usr_routes_admin",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("EdiOperator",),
        permissions=(),
        claims={},
        capabilities={
            Capability.EDI_ROUTES_READ.value,
            Capability.EDI_ROUTES_WRITE.value,
        },
    )
    client = TestClient(_build_edi_authz_app(identity=editor))
    res = client.patch(
        f"/api/v1/tenants/{TENANT_ID}/edi/inbound-routes/rt_1",
        json={"edi_envelope_id": "env_1"},
    )
    assert res.status_code == 422


def test_list_outbound_routes_rejects_out_of_bounds_pagination_with_422() -> None:
    viewer = IdentityContext(
        subject="usr_viewer",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("Viewer",),
        permissions=(),
        claims={},
        capabilities={Capability.EDI_ROUTES_READ.value},
    )
    client = TestClient(_build_edi_authz_app(identity=viewer))
    assert client.get(f"/api/v1/tenants/{TENANT_ID}/edi/outbound-routes?limit=0").status_code == 422
    assert (
        client.get(f"/api/v1/tenants/{TENANT_ID}/edi/outbound-routes?limit=501").status_code == 422
    )
    assert (
        client.get(f"/api/v1/tenants/{TENANT_ID}/edi/outbound-routes?offset=-1").status_code == 422
    )


def test_safe_cert_filename_sanitizes_header_injection_characters() -> None:
    assert safe_cert_filename("SOOPA_ACME") == "SOOPA_ACME.cer"
    assert safe_cert_filename('bad"\r\nX-Injected: 1/../evil') == "bad_X-Injected_1_evil.cer"
    assert safe_cert_filename("...") == "as2-certificate.cer"


def test_onboard_as2_rejects_caller_missing_as2_write_capability() -> None:
    payload = {
        "partner_name": "Walmart",
        "remote_as2_id": "WALMART",
        "remote_url": "https://as2.walmart.com/inbox",
    }
    partner_only_editor = IdentityContext(
        subject="usr_partners_only",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("PartnerEditor",),
        permissions=(),
        claims={},
        capabilities={Capability.EDI_PARTNERS_WRITE.value},
    )
    client = TestClient(_build_edi_authz_app(identity=partner_only_editor))
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/trading-partners/onboard-as2",
            json=payload,
        ).status_code
        == 403
    )


def test_onboard_as2_rejects_caller_missing_routes_write_capability() -> None:
    payload = {
        "partner_name": "Walmart",
        "remote_as2_id": "WALMART",
        "remote_url": "https://as2.walmart.com/inbox",
    }
    missing_routes_editor = IdentityContext(
        subject="usr_no_routes",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("As2PartnerEditor",),
        permissions=(),
        claims={},
        capabilities={
            Capability.EDI_PARTNERS_WRITE.value,
            Capability.EDI_AS2_WRITE.value,
        },
    )
    client = TestClient(_build_edi_authz_app(identity=missing_routes_editor))
    assert (
        client.post(
            f"/api/v1/tenants/{TENANT_ID}/edi/trading-partners/onboard-as2",
            json=payload,
        ).status_code
        == 403
    )
