"""Zero-mock unit tests for pure engine IpApiModule, LaunchableApiModule protocol, and IP API dependencies."""

from __future__ import annotations

import contextlib
import importlib.metadata
import os
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from database.router import DatabaseRouter
from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from helpers.pdp_fakes import wire_test_pdp_runtime
from identity.adapters.outbound.cache.in_memory_global_authz_catalog import (
    InMemoryGlobalAuthzCatalog,
)
from identity.adapters.outbound.cache.l1_lru_principal_cache import L1LruPrincipalCache
from identity.application.authorize_use_case import HybridLocalAuthorizationEngine
from identity.domain.constants import (
    ActorType,
    AuthzReasonCode,
    TenantIsolationMode,
    TenantTierType,
    UserStatus,
)
from identity.domain.dtos import (
    MembershipDTO,
    PrincipalContext,
    PrincipalSnapshotDTO,
    RoleDefinitionDTO,
    TenantNodeDTO,
    UserRoleAssignmentDTO,
)
from identity.domain.identity_context import PLATFORM_TENANT_ID, IdentityContext
from identity.ports.outbound.authorization_engine_port import AuthorizationEnginePort
from identity.ports.outbound.tenant_entitlement_port import TenantEntitlementPort
from identity.ports.outbound.tenant_hierarchy_port import AuthzDirectoryPort
from ip.engine.adapters.inbound.api.dependencies import (
    get_blueprint_registry,
    get_catalog_registry,
    get_cipher,
    get_connectors,
    get_effective_ucp_tenant_id,
    get_inbound_ack,
    get_inbound_decoder,
    get_inbound_verifier,
    get_normalizer_registry,
    get_stitch_catalog_registry,
    get_tiered_storage,
    get_token_refresh_lock,
    get_token_refresher,
    get_workflow_definition_registry,
    require_canonical_records_read,
    require_flows_read,
    require_flows_write,
    require_raw_records_read,
    require_sync_trigger,
    require_tenant_member,
    require_traces_read,
    resolve_tenant_id_by_slug,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import (
    ErrorDetailHttpResponse,
    from_ip_error,
    to_error_response,
)
from ip.engine.bootstrap.config_sync_provider import create_ip_config_catalog_provider
from ip.engine.domain.authorization import IP_APP_SLUG, IpPermission, IpRole, TenantSummary
from ip.engine.domain.exceptions import ConnectorNotFoundError
from ip.engine.module import IpApiModule
from ip.engine.ports.outbound.tenant_repository_port import TenantRepositoryPort
from ip.module import IpApiModule as SolutionIpApiModule
from seedwork.infra.api import LaunchableApiModule, TenantExemptPrefixContributor
from starlette.requests import Request


class _StubTenantRepository(TenantRepositoryPort):
    def __init__(
        self,
        *,
        by_slug: dict[str, TenantSummary] | None = None,
        by_idp: dict[str, TenantSummary] | None = None,
    ) -> None:
        self._by_slug = by_slug or {}
        self._by_idp = by_idp or {}

    async def get_by_idp_realm(self, idp_realm_name: str) -> TenantSummary | None:
        return self._by_idp.get(idp_realm_name.strip())

    async def get_by_slug(self, tenant_slug: str) -> TenantSummary | None:
        return self._by_slug.get(tenant_slug.strip().lower())


def _make_request(app: FastAPI, identity: IdentityContext | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/tenants/ten_01/ip/connections",
        "headers": [],
        "app": app,
    }
    req = Request(scope)
    if identity is not None:
        req.state.identity = identity
    return req


def _assert_route_dep(app: FastAPI, path: str, method: str, expected_dep: object) -> None:
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == path and method in route.methods:
            dep_calls = {dep.call for dep in route.dependant.dependencies}
            assert expected_dep in dep_calls


def _assert_connection_route_rbac(app: FastAPI) -> None:
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/entities",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/entities",
        "POST",
        require_flows_write,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/policy",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/policy",
        "PUT",
        require_flows_write,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/sync-runs",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/sync-runs",
        "POST",
        require_sync_trigger,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/blueprints",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/blueprints/{blueprint_id}",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/entities",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/stitches",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/stitches",
        "POST",
        require_flows_write,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/stitches/{stitch_id}",
        "PATCH",
        require_flows_write,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/stitches/{stitch_id}",
        "DELETE",
        require_flows_write,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/stitches/dispatch",
        "POST",
        require_flows_write,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/stitches/runs",
        "GET",
        require_flows_read,
    )
    _assert_route_dep(
        app,
        "/api/v1/tenants/{tenant_id}/ip/traces/{trace_id}",
        "GET",
        require_traces_read,
    )


@pytest.mark.asyncio
async def test_ip_api_module_registers_routes_with_rbac_guards() -> None:
    module = IpApiModule()
    assert isinstance(module, LaunchableApiModule)
    assert module.name == "ip"

    app = FastAPI()
    module.register_routes(app)

    route_paths = {r.path for r in app.routes if isinstance(r, APIRoute)}
    assert "/api/v1/tenants/{tenant_id}/ip/catalog/apps" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/catalog/apps/{app_id}/spec" in route_paths

    catalog_routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path
        in {
            "/api/v1/tenants/{tenant_id}/ip/catalog/apps",
            "/api/v1/tenants/{tenant_id}/ip/catalog/apps/{app_id}/spec",
        }
    ]
    assert len(catalog_routes) == 2
    for catalog_route in catalog_routes:
        dep_calls = {dep.call for dep in catalog_route.dependant.dependencies}
        assert require_tenant_member in dep_calls
    assert "/api/v1/tenants/{tenant_id}/ip/connections" in route_paths
    assert "/api/v1/webhooks/{tenant_slug}/{app_id}/{connection_id}" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/traces/{trace_id}" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/sync-runs" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/policy" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/entities" in route_paths
    assert (
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/entities/{stream_name}"
        in route_paths
    )
    assert (
        "/api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/entities/{stream_name}/reset-checkpoint"
        in route_paths
    )
    assert "/api/v1/tenants/{tenant_id}/ip/blueprints" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/blueprints/{blueprint_id}" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/entities" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/handlers" not in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/stitches/definitions" not in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/stitches" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/stitches/dispatch" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/stitches/runs/{run_id}" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/records/normalized" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/records/gem" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/records/replica" in route_paths
    assert "/api/v1/tenants/{tenant_id}/ip/records/inbound" in route_paths

    # Verify strict RBAC guards on connection entities and sync-runs routes
    _assert_connection_route_rbac(app)

    router = DatabaseRouter(global_db_url=os.environ.get("DATABASE_URL", "sqlite+aiosqlite://"))
    await module.startup(app, router)
    assert app.state.ip_container is not None
    assert app.state.ip_tenant_resolver is not None

    await module.shutdown(app)
    await router.close_all()
    assert app.state.ip_container is None
    assert app.state.ip_tenant_resolver is None


@pytest.mark.asyncio
async def test_require_tenant_member_rejects_unauthenticated_requests() -> None:
    app = FastAPI()
    IpApiModule().register_routes(app)
    tenant_repo = _StubTenantRepository()
    unauth_req = _make_request(app, identity=None)

    with pytest.raises(HTTPException) as exc_info:
        await require_tenant_member(
            request=unauth_req,
            tenant_repo=tenant_repo,
            tenant_id="ten_01",
        )
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_require_tenant_member_validates_federated_tenant_scope() -> None:
    app = FastAPI()
    IpApiModule().register_routes(app)
    tenant_repo = _StubTenantRepository(
        by_idp={
            "org_01": TenantSummary(
                id="ten_01",
                slug="acme-tenant",
                idp_realm_name="org_01",
                name="Acme",
            )
        }
    )
    member_identity = IdentityContext(
        subject="usr_01",
        claims={},
        tenant_id="org_01",
        authorized_tenants={"org_01"},
        tenant_mapping={"org_01": "ten_01"},
        tenant_roles={"org_01": [IpRole.CUSTOMER_SUPPORT.value]},
    )
    member_req = _make_request(app, identity=member_identity)
    resolved = await require_tenant_member(
        request=member_req,
        tenant_repo=tenant_repo,
        tenant_id="org_01",
    )
    assert resolved.subject == "usr_01"
    assert member_req.state.ucp_tenant_id == "ten_01"

    effective_id = get_effective_ucp_tenant_id(
        request=member_req,
        tenant_id="org_01",
        _identity=resolved,
    )
    assert effective_id == "ten_01"

    member_req.state.principal = wire_test_pdp_runtime(
        app,
        user_id="usr_01",
        tenant_id=effective_id,
        capabilities=(
            IpPermission.IP_FLOWS_READ.value,
            IpPermission.IP_SYNC_TRIGGER.value,
        ),
        attach_principal_middleware=False,
    )

    flows_read_ctx = await require_flows_read(
        request=member_req, identity=resolved, effective_tenant_id=effective_id
    )
    assert flows_read_ctx.subject == "usr_01"
    sync_ctx = await require_sync_trigger(
        request=member_req, identity=resolved, effective_tenant_id=effective_id
    )
    assert sync_ctx.subject == "usr_01"
    with pytest.raises(HTTPException) as support_write_exc:
        await require_flows_write(
            request=member_req, identity=resolved, effective_tenant_id=effective_id
        )
    assert support_write_exc.value.status_code == 403

    other_req = _make_request(app, identity=member_identity)
    with pytest.raises(HTTPException) as forbidden_exc:
        await require_tenant_member(
            request=other_req,
            tenant_repo=tenant_repo,
            tenant_id="ten_unauthorized",
        )
    assert forbidden_exc.value.status_code == 403
    assert PLATFORM_TENANT_ID not in member_identity.authorized_tenants


@pytest.mark.asyncio
async def test_ip_permission_rbac_enforcement() -> None:
    support_app = FastAPI()
    support_identity = IdentityContext(
        subject="usr_support",
        claims={},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
        roles=(IpRole.CUSTOMER_SUPPORT.value,),
        tenant_roles={"ten_01": [IpRole.CUSTOMER_SUPPORT.value]},
    )
    support_req = _make_request(support_app, identity=support_identity)
    support_req.state.principal = wire_test_pdp_runtime(
        support_app,
        user_id="usr_support",
        tenant_id="ten_01",
        capabilities=(
            IpPermission.IP_RECORDS_CANONICAL_READ.value,
            IpPermission.IP_RECORDS_RAW_READ.value,
        ),
        attach_principal_middleware=False,
    )
    res_canon = await require_canonical_records_read(
        request=support_req, identity=support_identity, effective_tenant_id="ten_01"
    )
    assert res_canon.subject == "usr_support"

    res_raw = await require_raw_records_read(
        request=support_req, identity=support_identity, effective_tenant_id="ten_01"
    )
    assert res_raw.subject == "usr_support"

    customer_app = FastAPI()
    customer_identity = IdentityContext(
        subject="usr_customer",
        claims={},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
        roles=(IpRole.CUSTOMER.value,),
        tenant_roles={"ten_01": [IpRole.CUSTOMER.value]},
    )
    customer_req = _make_request(customer_app, identity=customer_identity)
    customer_req.state.principal = wire_test_pdp_runtime(
        customer_app,
        user_id="usr_customer",
        tenant_id="ten_01",
        capabilities=(IpPermission.IP_RECORDS_CANONICAL_READ.value,),
        attach_principal_middleware=False,
    )
    customer_canon = await require_canonical_records_read(
        request=customer_req, identity=customer_identity, effective_tenant_id="ten_01"
    )
    assert customer_canon.subject == "usr_customer"

    with pytest.raises(HTTPException) as exc_info:
        await require_raw_records_read(
            request=customer_req, identity=customer_identity, effective_tenant_id="ten_01"
        )
    assert exc_info.value.status_code == 403

    with pytest.raises(HTTPException) as sync_exc:
        await require_sync_trigger(
            request=customer_req, identity=customer_identity, effective_tenant_id="ten_01"
        )
    assert sync_exc.value.status_code == 403

    with pytest.raises(HTTPException) as cross_exc:
        await require_canonical_records_read(
            request=customer_req, identity=customer_identity, effective_tenant_id="ten_other"
        )
    assert cross_exc.value.status_code == 403

    direct_app = FastAPI()
    direct_perm_identity = IdentityContext(
        subject="usr_custom_agent",
        claims={},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
        permissions=(IpPermission.IP_RECORDS_RAW_READ.value,),
    )
    direct_req = _make_request(direct_app, identity=direct_perm_identity)
    direct_req.state.principal = wire_test_pdp_runtime(
        direct_app,
        user_id="usr_custom_agent",
        tenant_id="ten_01",
        capabilities=(IpPermission.IP_RECORDS_RAW_READ.value,),
        attach_principal_middleware=False,
    )
    direct_res = await require_raw_records_read(
        request=direct_req, identity=direct_perm_identity, effective_tenant_id="ten_01"
    )
    assert direct_res.subject == "usr_custom_agent"


def test_pure_engine_api_dependencies_expose_protocol_only_defaults() -> None:
    app = FastAPI()
    IpApiModule().register_routes(app)
    req = _make_request(app)

    registry = get_catalog_registry(req)
    connectors = get_connectors(registry)
    assert set(connectors) == {"http", "sftp", "kafka", "redpanda", "webhook"}
    assert connectors["http"] is not None
    with pytest.raises(KeyError):
        _ = connectors["non_existent_connector"]

    assert get_cipher(req) is not None
    assert get_tiered_storage(req) is not None
    assert get_inbound_verifier(req) is not None
    assert get_inbound_decoder(req) is not None
    assert get_inbound_ack(req) is not None
    assert get_token_refresh_lock(req) is get_token_refresh_lock(req)
    assert get_token_refresher(req) is get_token_refresher(req)

    normalizer_reg = get_normalizer_registry(req)
    assert normalizer_reg is get_normalizer_registry(req)
    assert normalizer_reg.list_normalizers() == ()

    wf_reg = get_workflow_definition_registry(req)
    assert wf_reg is get_workflow_definition_registry(req)
    assert {d.workflow_id for d in wf_reg.list_definitions()} == {
        "platform.entity_destination_sync"
    }

    bp_reg = get_blueprint_registry(req)
    assert bp_reg is get_blueprint_registry(req)
    assert [b.id for b in bp_reg.list_public()] == ["platform.entity_destination_sync"]

    stitch_cat = get_stitch_catalog_registry(req)
    assert stitch_cat is get_stitch_catalog_registry(req)
    assert stitch_cat.list_stitches(tenant_id=PLATFORM_TENANT_ID) == ()


def test_ip_error_dto_responses_map_domain_errors_to_http_status() -> None:
    err_resp = to_error_response(
        status_code=400,
        code="BAD_INPUT",
        message="Invalid field",
        details=[ErrorDetailHttpResponse(field="name", code="REQUIRED", message="Required")],
        trace_id="ip_trc_01",
    )
    assert err_resp.status_code == 400

    ip_err_resp = from_ip_error(ConnectorNotFoundError.for_app("unknown_app"), trace_id="ip_trc_02")
    assert ip_err_resp.status_code == 404


@pytest.mark.asyncio
async def test_resolve_tenant_id_by_slug_enforces_lookup_isolation() -> None:
    app = FastAPI()
    tenant_repo = _StubTenantRepository(
        by_slug={
            "acme-tenant": TenantSummary(
                id="ten_01",
                slug="acme-tenant",
                idp_realm_name="org_01",
                name="Acme",
            )
        }
    )

    unauth_req = _make_request(app, identity=None)
    resolved_unauth = await resolve_tenant_id_by_slug(
        request=unauth_req,
        tenant_repo=tenant_repo,
        tenant_slug="acme-tenant",
    )
    assert resolved_unauth == "ten_01"

    missing_req = _make_request(app, identity=None)
    with pytest.raises(HTTPException) as missing_exc:
        await resolve_tenant_id_by_slug(
            request=missing_req,
            tenant_repo=tenant_repo,
            tenant_slug="unknown-tenant",
        )
    assert missing_exc.value.status_code == 404

    cross_tenant_identity = IdentityContext(
        subject="usr_other",
        claims={},
        tenant_id="ten_02",
        authorized_tenants={"ten_02"},
    )
    cross_req = _make_request(app, identity=cross_tenant_identity)
    with pytest.raises(HTTPException) as cross_exc:
        await resolve_tenant_id_by_slug(
            request=cross_req,
            tenant_repo=tenant_repo,
            tenant_slug="acme-tenant",
        )
    assert cross_exc.value.status_code == 403


@dataclass
class _StubIpAuthzDirectory(AuthzDirectoryPort):
    principals: dict[str, PrincipalSnapshotDTO] = field(default_factory=dict)
    tenants: dict[str, TenantNodeDTO] = field(default_factory=dict)
    roles: dict[str, RoleDefinitionDTO] = field(default_factory=dict)

    async def get_principal_snapshot(self, *, user_id: str) -> PrincipalSnapshotDTO | None:
        return self.principals.get(user_id)

    async def get_tenant_ancestor_chain(self, *, tenant_id: str) -> tuple[TenantNodeDTO, ...]:
        node = self.tenants.get(tenant_id)
        return (node,) if node is not None else ()

    async def get_roles_by_ids(self, *, role_ids: Sequence[str]) -> dict[str, RoleDefinitionDTO]:
        return {rid: self.roles[rid] for rid in role_ids if rid in self.roles}


@dataclass
class _StubIpEntitlements(TenantEntitlementPort):
    enabled_by_tenant: dict[str, frozenset[str]] = field(default_factory=dict)

    async def get_enabled_app_slugs(self, *, tenant_id: str) -> frozenset[str]:
        return self.enabled_by_tenant.get(tenant_id, frozenset())

    async def is_app_enabled(self, *, tenant_id: str, app_slug: str) -> bool:
        return app_slug in self.enabled_by_tenant.get(tenant_id, frozenset())


class _StubIpDbProvider:
    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[None]:
        yield None


@dataclass
class _StubIpAuthzRuntime:
    directory: _StubIpAuthzDirectory
    entitlements: _StubIpEntitlements
    global_catalog: InMemoryGlobalAuthzCatalog = field(default_factory=InMemoryGlobalAuthzCatalog)
    principal_cache: L1LruPrincipalCache = field(
        default_factory=lambda: L1LruPrincipalCache(max_principals=100, ttl_seconds=60.0)
    )

    def build_engine(self, session: object) -> AuthorizationEnginePort:
        _ = session
        return HybridLocalAuthorizationEngine(
            directory=self.directory,
            global_catalog=self.global_catalog,
            entitlements=self.entitlements,
            cache=self.principal_cache,
        )

    async def has_hierarchical_tenant_access(
        self,
        *,
        session: object,
        user_id: str,
        target_tenant_id: str,
    ) -> bool:
        _ = session
        engine = HybridLocalAuthorizationEngine(
            directory=self.directory,
            global_catalog=self.global_catalog,
            entitlements=self.entitlements,
            cache=self.principal_cache,
        )
        return await engine.has_active_tenant_access(
            user_id=user_id,
            target_tenant_id=target_tenant_id,
        )


def _build_ip_pdp_fixture() -> tuple[
    FastAPI,
    _StubIpAuthzRuntime,
    _StubIpEntitlements,
    datetime,
]:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    old_epoch = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)
    directory = _StubIpAuthzDirectory(
        principals={
            "iam_usr_ip": PrincipalSnapshotDTO(
                user_id="iam_usr_ip",
                status=UserStatus.ACTIVE,
                tokens_valid_after=old_epoch,
                memberships=(MembershipDTO(user_id="iam_usr_ip", tenant_id="ten_01"),),
                role_assignments=(
                    UserRoleAssignmentDTO(
                        tenant_id="ten_01",
                        user_id="iam_usr_ip",
                        role_id="rol_ip_reader",
                    ),
                ),
            ),
            "iam_usr_revoked": PrincipalSnapshotDTO(
                user_id="iam_usr_revoked",
                status=UserStatus.ACTIVE,
                tokens_valid_after=now + timedelta(minutes=5),
                memberships=(MembershipDTO(user_id="iam_usr_revoked", tenant_id="ten_01"),),
                role_assignments=(
                    UserRoleAssignmentDTO(
                        tenant_id="ten_01",
                        user_id="iam_usr_revoked",
                        role_id="rol_ip_reader",
                    ),
                ),
            ),
        },
        tenants={
            "ten_01": TenantNodeDTO(
                id="ten_01",
                parent_tenant_id=None,
                hierarchy_path="ten_01",
                tier_type=TenantTierType.ORGANIZATION,
                isolation_mode=TenantIsolationMode.POOLED_REALM,
                status="active",
                block_parent_inheritance=False,
                tokens_valid_after=old_epoch,
            )
        },
        roles={
            "rol_ip_reader": RoleDefinitionDTO(
                id="rol_ip_reader",
                tenant_id="ten_01",
                name="IpReader",
                capabilities=frozenset({IpPermission.IP_FLOWS_READ.value}),
            )
        },
    )
    entitlements = _StubIpEntitlements(enabled_by_tenant={"ten_01": frozenset()})
    runtime = _StubIpAuthzRuntime(directory=directory, entitlements=entitlements)

    app = FastAPI()
    app.state.identity_authz = runtime
    app.state.db_provider = _StubIpDbProvider()
    return app, runtime, entitlements, now


@pytest.mark.asyncio
async def test_require_ip_permission_enforces_local_pdp_app_entitlements() -> None:
    app, runtime, entitlements, now = _build_ip_pdp_fixture()
    identity = IdentityContext(
        subject="iam_usr_ip",
        claims={},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
    )
    req = _make_request(app, identity=identity)
    req.state.principal = PrincipalContext(
        user_id="iam_usr_ip",
        idp_issuer="https://idp.example",
        idp_subject="ip-user",
        actor_type=ActorType.HUMAN,
        token_issued_at=now,
    )

    with pytest.raises(HTTPException) as unsub_exc:
        await require_flows_read(request=req, identity=identity, effective_tenant_id="ten_01")
    assert unsub_exc.value.status_code == 403
    unsub_detail: object = unsub_exc.value.detail
    assert unsub_detail == {
        "code": AuthzReasonCode.DENIED_APP_NOT_SUBSCRIBED.value,
        "obligations": [],
    }

    entitlements.enabled_by_tenant["ten_01"] = frozenset({IP_APP_SLUG})
    await runtime.principal_cache.evict_enabled_apps("ten_01")
    allowed = await require_flows_read(request=req, identity=identity, effective_tenant_id="ten_01")
    assert allowed.subject == "iam_usr_ip"


@pytest.mark.asyncio
async def test_require_ip_permission_rejects_revoked_token_with_bearer_challenge() -> None:
    app, _, entitlements, now = _build_ip_pdp_fixture()
    entitlements.enabled_by_tenant["ten_01"] = frozenset({IP_APP_SLUG})
    revoked_identity = IdentityContext(
        subject="iam_usr_revoked",
        claims={},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
    )
    revoked_req = _make_request(app, identity=revoked_identity)
    revoked_req.state.principal = PrincipalContext(
        user_id="iam_usr_revoked",
        idp_issuer="https://idp.example",
        idp_subject="revoked-user",
        actor_type=ActorType.HUMAN,
        token_issued_at=now,
    )

    with pytest.raises(HTTPException) as revoked_exc:
        await require_flows_read(
            request=revoked_req, identity=revoked_identity, effective_tenant_id="ten_01"
        )
    assert revoked_exc.value.status_code == 401
    assert revoked_exc.value.headers == {"WWW-Authenticate": "Bearer"}
    revoked_detail: object = revoked_exc.value.detail
    assert revoked_detail == {
        "code": AuthzReasonCode.DENIED_TOKEN_REVOKED.value,
        "obligations": [],
    }


@pytest.mark.asyncio
async def test_require_ip_permission_fails_closed_when_pdp_runtime_incomplete() -> None:
    app, _, _, now = _build_ip_pdp_fixture()
    app.state.db_provider = None
    identity = IdentityContext(
        subject="iam_usr_ip",
        claims={},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
    )
    req = _make_request(app, identity=identity)
    req.state.principal = PrincipalContext(
        user_id="iam_usr_ip",
        idp_issuer="https://idp.example",
        idp_subject="ip-user",
        actor_type=ActorType.HUMAN,
        token_issued_at=now,
    )

    with pytest.raises(HTTPException) as incomplete_exc:
        await require_flows_read(request=req, identity=identity, effective_tenant_id="ten_01")
    assert incomplete_exc.value.status_code == 503


def test_ip_api_module_entry_points_registered() -> None:
    api_eps = {ep.name: ep for ep in importlib.metadata.entry_points(group="soopa.api_modules")}
    assert "ip" in api_eps
    loaded_mod_cls = api_eps["ip"].load()
    assert loaded_mod_cls is SolutionIpApiModule
    assert issubclass(loaded_mod_cls, IpApiModule)

    cfg_eps = {
        ep.name: ep
        for ep in importlib.metadata.entry_points(group="soopa.config_catalog_providers")
    }
    assert "ip" in cfg_eps
    assert cfg_eps["ip"].load() is create_ip_config_catalog_provider


def test_ip_api_module_exempt_prefixes_registered() -> None:
    for mod in (SolutionIpApiModule(), IpApiModule()):
        assert isinstance(mod, LaunchableApiModule)
        assert isinstance(mod, TenantExemptPrefixContributor)
        assert mod.tenant_exempt_prefixes == ("/api/v1/endpoints",)
