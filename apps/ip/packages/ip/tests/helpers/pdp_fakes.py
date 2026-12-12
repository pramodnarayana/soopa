"""Shared fail-closed Local PDP test helpers for IP API router unit tests."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import FastAPI, Request, Response
from identity.adapters.outbound.cache.in_memory_global_authz_catalog import (
    InMemoryGlobalAuthzCatalog,
)
from identity.adapters.outbound.cache.l1_lru_principal_cache import L1LruPrincipalCache
from identity.application.authorize_use_case import HybridLocalAuthorizationEngine
from identity.domain.constants import (
    ActorType,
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
from identity.ports.outbound.authorization_engine_port import (
    AuthorizationEnginePort,
    AuthzRuntimePort,
)
from identity.ports.outbound.tenant_entitlement_port import TenantEntitlementPort
from identity.ports.outbound.tenant_hierarchy_port import AuthzDirectoryPort
from ip.engine.domain.authorization import IP_APP_SLUG


@dataclass
class StubAuthzDirectory(AuthzDirectoryPort):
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
class StubEntitlements(TenantEntitlementPort):
    enabled_by_tenant: dict[str, frozenset[str]] = field(default_factory=dict)

    async def get_enabled_app_slugs(self, *, tenant_id: str) -> frozenset[str]:
        return self.enabled_by_tenant.get(tenant_id, frozenset())


class StubDbProvider:
    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[None]:
        yield None


@dataclass
class StubAuthzRuntime(AuthzRuntimePort[object]):
    directory: StubAuthzDirectory
    entitlements: StubEntitlements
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
        engine = self.build_engine(None)
        return await engine.has_active_tenant_access(
            user_id=user_id,
            target_tenant_id=target_tenant_id,
        )


def wire_test_pdp_runtime(
    app: FastAPI,
    *,
    user_id: str = "usr_rbac_test",
    tenant_id: str = "ten_01",
    capabilities: Iterable[str] = (),
    attach_principal_middleware: bool = True,
) -> PrincipalContext:
    """Attaches a real fail-closed Local PDP runtime to a test FastAPI app."""
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    old_epoch = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)
    cap_set = frozenset(capabilities)
    directory = StubAuthzDirectory(
        principals={
            user_id: PrincipalSnapshotDTO(
                user_id=user_id,
                status=UserStatus.ACTIVE,
                tokens_valid_after=old_epoch,
                memberships=(MembershipDTO(user_id=user_id, tenant_id=tenant_id),),
                role_assignments=(
                    UserRoleAssignmentDTO(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        role_id="rol_test_pdp",
                    ),
                ),
            )
        },
        tenants={
            tenant_id: TenantNodeDTO(
                id=tenant_id,
                parent_tenant_id=None,
                hierarchy_path=tenant_id,
                tier_type=TenantTierType.ORGANIZATION,
                isolation_mode=TenantIsolationMode.POOLED_REALM,
                status="active",
                block_parent_inheritance=False,
                tokens_valid_after=old_epoch,
            )
        },
        roles={
            "rol_test_pdp": RoleDefinitionDTO(
                id="rol_test_pdp",
                tenant_id=tenant_id,
                name="TestRole",
                capabilities=cap_set,
            )
        },
    )
    entitlements = StubEntitlements(enabled_by_tenant={tenant_id: frozenset({IP_APP_SLUG})})
    runtime = StubAuthzRuntime(directory=directory, entitlements=entitlements)
    app.state.identity_authz = runtime
    app.state.db_provider = StubDbProvider()

    principal = PrincipalContext(
        user_id=user_id,
        idp_issuer="https://idp.example",
        idp_subject=user_id,
        actor_type=ActorType.HUMAN,
        token_issued_at=now,
    )
    if attach_principal_middleware:

        @app.middleware("http")
        async def _attach_principal(
            request: Request,
            call_next: Callable[[Request], Awaitable[Response]],
        ) -> Response:
            request.state.principal = principal
            return await call_next(request)

    return principal
