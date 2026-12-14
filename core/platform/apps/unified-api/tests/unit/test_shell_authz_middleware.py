"""Unit tests enforcing Unified API perimeter AuthZ middleware, M2M guards, and platform role capabilities."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Depends, FastAPI, Request, Response
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from identity.adapters.inbound.http.guards import RequireCapability
from identity.domain.abac_evaluator import evaluate_m2m_guard
from identity.domain.authorization import Capability, CapabilityDescriptor
from identity.domain.constants import AuthzReasonCode
from identity.domain.identity_context import IdentityContext
from identity.testing.authz_fakes import StandaloneIdentityAuthzFallback
from ucp.application.use_cases.api_key_authenticator import _build_machine_identity
from ucp.bootstrap.identity_bootstrap import _CANONICAL_PLATFORM_ROLES

from unified_api.adapters.inbound.http.identity.routers import auth_router
from unified_api.adapters.inbound.http.middleware.authentication import _to_principal_context
from unified_api.adapters.inbound.http.middleware.tenant_context import TenantContextMiddleware
from unified_api.adapters.inbound.http.notifications.routers import (
    notification_preferences_router,
    notification_templates_router,
)

TENANT_ID = "ten_shell_authz"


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
        capabilities={Capability.WEBHOOKS_WRITE.value},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller
        return await call_next(request)

    @app.delete("/api/v1/tenants/{tenant_id}/resources/{resource_id}")
    async def delete_stub(tenant_id: str, resource_id: str) -> dict[str, str]:
        return {"tenant_id": tenant_id, "resource_id": resource_id}

    client = TestClient(app)
    res = client.delete(
        "/api/v1/tenants/ten_b/resources/res_1",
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
        capabilities={Capability.WEBHOOKS_READ.value},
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


def test_tenant_context_blocks_cross_tenant_header_spoofing_with_403() -> None:
    app = FastAPI()
    app.state.authz_fallback_strategy = StandaloneIdentityAuthzFallback()
    app.add_middleware(TenantContextMiddleware, public_paths=frozenset())

    caller = IdentityContext(
        subject="usr_tenant_a",
        tenant_id="ten_a",
        organization_id=None,
        authorized_tenants={"ten_a"},
        roles=("TenantAdmin",),
        permissions=(),
        claims={},
        capabilities={Capability.WEBHOOKS_WRITE.value},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller
        return await call_next(request)

    @app.post(
        "/api/v1/webhooks/dispatch",
        dependencies=[
            Depends(RequireCapability(Capability.WEBHOOKS_WRITE, app_slug="integration"))
        ],
    )
    async def dispatch_stub() -> dict[str, str]:
        return {"status": "ok"}

    client = TestClient(app)
    res = client.post(
        "/api/v1/webhooks/dispatch",
        headers={"X-Tenant-Id": "ten_b"},
    )
    assert res.status_code == 403


def test_canonical_platform_roles_preserve_viewer_read_only_boundary() -> None:
    roles_by_name = {spec.name: set(spec.capabilities) for spec in _CANONICAL_PLATFORM_ROLES}
    assert Capability.WEBHOOKS_WRITE.value in roles_by_name["TenantAdmin"]
    assert Capability.WEBHOOKS_READ.value in roles_by_name["Viewer"]
    assert Capability.WEBHOOKS_WRITE.value not in roles_by_name["Viewer"]
    assert Capability.API_KEYS_WRITE.value not in roles_by_name["Viewer"]


def _webhooks_write_capability_descriptor() -> CapabilityDescriptor:
    return CapabilityDescriptor(
        code=Capability.WEBHOOKS_WRITE.value,
        domain="integration",
        resource="webhooks",
        action="write",
        display_name="Webhooks Write",
        description="Manage webhook subscriptions.",
        machine_allowed=True,
    )


def test_m2m_api_token_with_granted_scope_passes_m2m_guard() -> None:
    identity = _build_machine_identity(
        client_id="cli_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.WEBHOOKS_WRITE.value,),
    )
    principal = _to_principal_context(identity)

    assert (
        evaluate_m2m_guard(
            principal=principal,
            target_tenant_id=TENANT_ID,
            action=Capability.WEBHOOKS_WRITE.value,
            capability=_webhooks_write_capability_descriptor(),
        )
        is None
    )


def test_tenant_context_does_not_leak_unverified_header_on_exempt_routes() -> None:
    app = FastAPI()
    app.add_middleware(
        TenantContextMiddleware,
        public_paths=frozenset(),
        tenant_exempt_prefixes=("/api/v1/exempt/",),
    )

    caller = IdentityContext(
        subject="usr_ten_a",
        tenant_id="ten_a",
        organization_id=None,
        authorized_tenants={"ten_a"},
        claims={},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller
        return await call_next(request)

    @app.get("/api/v1/exempt/ping")
    async def exempt_ping(request: Request) -> dict[str, object]:
        return {
            "tenant_id": request.state.tenant_id,
            "ucp_tenant_id": request.state.ucp_tenant_id,
        }

    client = TestClient(app)
    res = client.get("/api/v1/exempt/ping", headers={"X-Tenant-Id": "ten_victim"})
    assert res.status_code == 200
    assert res.json() == {"tenant_id": None, "ucp_tenant_id": None}


def test_m2m_api_token_without_requested_scope_is_denied_missing_capability() -> None:
    identity = _build_machine_identity(
        client_id="cli_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.WEBHOOKS_READ.value,),
    )
    principal = _to_principal_context(identity)

    decision = evaluate_m2m_guard(
        principal=principal,
        target_tenant_id=TENANT_ID,
        action=Capability.WEBHOOKS_WRITE.value,
        capability=_webhooks_write_capability_descriptor(),
    )
    assert decision is not None
    assert decision.reason_code == AuthzReasonCode.DENIED_MISSING_CAPABILITY


def test_m2m_api_token_targeting_different_tenant_is_denied_scope_mismatch() -> None:
    identity = _build_machine_identity(
        client_id="cli_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.WEBHOOKS_WRITE.value,),
    )
    principal = _to_principal_context(identity)

    decision = evaluate_m2m_guard(
        principal=principal,
        target_tenant_id="ten_other",
        action=Capability.WEBHOOKS_WRITE.value,
        capability=_webhooks_write_capability_descriptor(),
    )
    assert decision is not None
    assert decision.reason_code == AuthzReasonCode.DENIED_TENANT_SCOPE_MISMATCH


def test_m2m_api_token_targeting_human_only_capability_is_denied_machine_forbidden() -> None:
    identity = _build_machine_identity(
        client_id="cli_sender",
        tenant_id=TENANT_ID,
        scopes=(Capability.WEBHOOKS_WRITE.value,),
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
