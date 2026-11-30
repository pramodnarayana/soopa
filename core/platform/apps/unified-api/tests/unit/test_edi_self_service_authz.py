"""Unit tests enforcing 4-Layer Local PDP capability guards on EDI self-service routers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork, FakeTenantSlugResolver
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork, FakeVault
from fastapi import FastAPI, Request, Response
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from identity.domain.abac_evaluator import evaluate_m2m_guard
from identity.domain.authorization import Capability, CapabilityDescriptor
from identity.domain.constants import AuthzReasonCode
from identity.domain.identity_context import IdentityContext
from ucp.application.use_cases.api_key_authenticator import _build_machine_identity
from ucp.bootstrap.identity_bootstrap import _CANONICAL_PLATFORM_ROLES

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import (
    get_control_plane_uow,
    get_data_plane_uow,
)
from unified_api.adapters.inbound.http.dependencies.edi.services import (
    get_secret_store,
    get_tenant_slug_resolver,
)
from unified_api.adapters.inbound.http.edi.presenters import safe_cert_filename
from unified_api.adapters.inbound.http.edi.routers import (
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
from unified_api.adapters.inbound.http.edi.routers.tenant import dashboard
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability
from unified_api.adapters.inbound.http.identity.routers import auth_router
from unified_api.adapters.inbound.http.middleware.authentication import _to_principal_context
from unified_api.adapters.inbound.http.middleware.tenant_context import TenantContextMiddleware
from unified_api.adapters.inbound.http.notifications.routers import (
    notification_preferences_router,
    notification_templates_router,
)

TENANT_ID = "ten_edi_authz"


def _build_edi_authz_app(
    identity: IdentityContext | None,
    *,
    uow: FakeControlPlaneUnitOfWork | None = None,
) -> FastAPI:
    app = FastAPI()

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


def test_tenant_context_rejects_conflicting_path_and_header_tenant_id() -> None:
    app = FastAPI()
    app.add_middleware(TenantContextMiddleware, public_paths=frozenset())

    caller = IdentityContext(
        subject="usr_multi_tenant",
        tenant_id="ten_a",
        organization_id=None,
        authorized_tenants={"ten_a", "ten_b"},
        roles=("TenantAdmin",),
        permissions=(),
        claims={},
        capabilities={Capability.EDI_AS2_WRITE.value},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller
        return await call_next(request)

    app.include_router(as2_connections.router)
    app.dependency_overrides[get_control_plane_uow] = lambda: FakeControlPlaneUnitOfWork()

    client = TestClient(app)
    res = client.delete(
        "/api/v1/tenants/ten_b/edi/as2/connections/as2c_1",
        headers={"X-Tenant-Id": "ten_a"},
    )
    assert res.status_code == 400


def test_auth_me_blocks_cross_tenant_header_enumeration_with_403() -> None:
    app = FastAPI()
    caller = IdentityContext(
        subject="usr_ten_a",
        tenant_id="ten_a",
        organization_id=None,
        authorized_tenants={"ten_a"},
        roles=("Viewer",),
        permissions=(),
        claims={"email": "viewer@tena.example"},
        capabilities={Capability.EDI_TRANSACTIONS_READ.value},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller
        return await call_next(request)

    app.include_router(auth_router.router, prefix="/api/v1")
    client = TestClient(app)
    res = client.get("/api/v1/auth/me", headers={"X-Tenant-Id": "ten_victim"})
    assert res.status_code == 403


def test_notification_config_routers_enforce_require_capability_on_every_route() -> None:
    for router in (
        notification_preferences_router.router,
        notification_templates_router.router,
    ):
        api_routes = [route for route in router.routes if isinstance(route, APIRoute)]
        assert len(api_routes) > 0
        for route in api_routes:
            guards = [
                dep.dependency
                for dep in route.dependencies
                if isinstance(dep.dependency, RequireCapability)
            ]
            assert len(guards) == 1, f"Route {route.methods} {route.path} missing RequireCapability"


def test_edi_json_blocks_cross_tenant_header_spoofing_with_403() -> None:
    app = FastAPI()
    app.add_middleware(TenantContextMiddleware, public_paths=frozenset())

    caller = IdentityContext(
        subject="usr_tenant_a",
        tenant_id="ten_a",
        organization_id=None,
        authorized_tenants={"ten_a"},
        roles=("TenantAdmin",),
        permissions=(),
        claims={},
        capabilities={Capability.EDI_TRANSACTIONS_WRITE.value},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller
        return await call_next(request)

    app.include_router(edi_json.router)
    app.dependency_overrides[get_data_plane_uow] = lambda: FakeDataPlaneUnitOfWork()

    client = TestClient(app)
    res = client.post(
        "/api/v1/edi_json",
        headers={"X-Tenant-Id": "ten_b"},
        json={"account_id": "acct_1", "transaction_type": "850", "payload": {}},
    )
    assert res.status_code == 403


def test_canonical_platform_roles_grant_expected_edi_capabilities() -> None:
    roles_by_name = {spec.name: set(spec.capabilities) for spec in _CANONICAL_PLATFORM_ROLES}
    all_edi_caps = {
        Capability.EDI_AS2_READ.value,
        Capability.EDI_AS2_WRITE.value,
        Capability.EDI_PARTNERS_READ.value,
        Capability.EDI_PARTNERS_WRITE.value,
        Capability.EDI_ROUTES_READ.value,
        Capability.EDI_ROUTES_WRITE.value,
        Capability.EDI_TRANSACTIONS_READ.value,
        Capability.EDI_TRANSACTIONS_WRITE.value,
    }
    read_only_edi_caps = {
        Capability.EDI_AS2_READ.value,
        Capability.EDI_PARTNERS_READ.value,
        Capability.EDI_ROUTES_READ.value,
        Capability.EDI_TRANSACTIONS_READ.value,
    }
    assert all_edi_caps.issubset(roles_by_name["TenantAdmin"])
    assert read_only_edi_caps.issubset(roles_by_name["Viewer"])
    assert roles_by_name["Viewer"].isdisjoint(all_edi_caps - read_only_edi_caps)


def _edi_write_capability_descriptor() -> CapabilityDescriptor:
    return CapabilityDescriptor(
        code=Capability.EDI_TRANSACTIONS_WRITE.value,
        domain="edi",
        resource="transactions",
        action="write",
        display_name="EDI Transactions Write",
        description="Submit outbound EDI JSON and trigger replays.",
        machine_allowed=True,
    )


def test_m2m_api_token_with_granted_scope_passes_m2m_guard() -> None:
    identity = _build_machine_identity(
        client_id="cli_erp_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,),
    )
    principal = _to_principal_context(identity)

    assert (
        evaluate_m2m_guard(
            principal=principal,
            target_tenant_id=TENANT_ID,
            action=Capability.EDI_TRANSACTIONS_WRITE.value,
            capability=_edi_write_capability_descriptor(),
        )
        is None
    )


def test_m2m_api_token_without_requested_scope_is_denied_missing_capability() -> None:
    identity = _build_machine_identity(
        client_id="cli_erp_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,),
    )
    principal = _to_principal_context(identity)

    decision = evaluate_m2m_guard(
        principal=principal,
        target_tenant_id=TENANT_ID,
        action=Capability.EDI_PARTNERS_WRITE.value,
        capability=None,
    )
    assert decision is not None
    assert decision.reason_code == AuthzReasonCode.DENIED_MISSING_CAPABILITY


def test_m2m_api_token_targeting_different_tenant_is_denied_scope_mismatch() -> None:
    identity = _build_machine_identity(
        client_id="cli_erp_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,),
    )
    principal = _to_principal_context(identity)

    decision = evaluate_m2m_guard(
        principal=principal,
        target_tenant_id="ten_other",
        action=Capability.EDI_TRANSACTIONS_WRITE.value,
        capability=_edi_write_capability_descriptor(),
    )
    assert decision is not None
    assert decision.reason_code == AuthzReasonCode.DENIED_TENANT_SCOPE_MISMATCH


def test_m2m_api_token_targeting_human_only_capability_is_denied_machine_forbidden() -> None:
    identity = _build_machine_identity(
        client_id="cli_erp_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,),
    )
    principal = _to_principal_context(identity)
    users_write_cap = CapabilityDescriptor(
        code=Capability.USERS_WRITE.value,
        domain="identity",
        resource="users",
        action="write",
        display_name="Manage Users",
        description="Manage tenant users.",
        machine_allowed=False,
    )

    decision = evaluate_m2m_guard(
        principal=principal,
        target_tenant_id=TENANT_ID,
        action=Capability.USERS_WRITE.value,
        capability=users_write_cap,
    )
    assert decision is not None
    assert decision.reason_code == AuthzReasonCode.DENIED_MACHINE_ACTION_FORBIDDEN
