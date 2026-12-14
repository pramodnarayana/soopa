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
from identity.domain.identity_context import IdentityContext
from identity.ports.outbound.authorization_engine_port import (
    AuthorizationEnginePort,
    AuthzRuntimePort,
)
from identity.ports.outbound.tenant_entitlement_port import TenantEntitlementPort
from identity.ports.outbound.tenant_hierarchy_port import AuthzDirectoryPort
from ip.engine.domain.authorization import IP_APP_SLUG, IP_ROLE_CAPABILITIES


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

    async def is_app_enabled(self, *, tenant_id: str, app_slug: str) -> bool:
        return app_slug in self.enabled_by_tenant.get(tenant_id, frozenset())


class StubDbProvider:
    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[None]:
        yield None


@dataclass
class StubAuthzRuntime(AuthzRuntimePort[object]):
    directory: AuthzDirectoryPort
    entitlements: TenantEntitlementPort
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


class _DynamicIdentityDirectory(AuthzDirectoryPort):
    """Dynamic AuthzDirectoryPort resolving the active IdentityContext role & tenant grants."""

    def __init__(self, active_identity: dict[str, IdentityContext]) -> None:
        self._active_identity = active_identity
        self._epoch = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)

    async def get_principal_snapshot(self, *, user_id: str) -> PrincipalSnapshotDTO | None:
        ctx = self._active_identity["current"]
        effective_uid = ctx.subject or user_id
        memberships = tuple(
            MembershipDTO(user_id=effective_uid, tenant_id=tid)
            for tid in sorted(ctx.authorized_tenants)
        )
        assignments = tuple(
            UserRoleAssignmentDTO(
                tenant_id=tid,
                user_id=effective_uid,
                role_id=f"role:{tid}:{role}",
            )
            for tid in sorted(ctx.authorized_tenants)
            for role in ctx.roles
        )
        return PrincipalSnapshotDTO(
            user_id=effective_uid,
            status=UserStatus.ACTIVE,
            tokens_valid_after=self._epoch,
            memberships=memberships,
            role_assignments=assignments,
        )

    async def get_tenant_ancestor_chain(self, *, tenant_id: str) -> tuple[TenantNodeDTO, ...]:
        return (
            TenantNodeDTO(
                id=tenant_id,
                parent_tenant_id=None,
                hierarchy_path=tenant_id,
                tier_type=TenantTierType.ORGANIZATION,
                isolation_mode=TenantIsolationMode.POOLED_REALM,
                status="active",
                block_parent_inheritance=False,
                tokens_valid_after=self._epoch,
            ),
        )

    async def get_roles_by_ids(self, *, role_ids: Sequence[str]) -> dict[str, RoleDefinitionDTO]:
        roles: dict[str, RoleDefinitionDTO] = {}
        for rid in role_ids:
            parts = rid.split(":", 2)
            if len(parts) != 3:
                continue
            _, tid, role_name = parts
            caps = IP_ROLE_CAPABILITIES.get(role_name, frozenset())
            roles[rid] = RoleDefinitionDTO(
                id=rid,
                tenant_id=tid,
                name=role_name,
                capabilities=caps,
            )
        return roles


class _AllTenantsIpEntitled(TenantEntitlementPort):
    async def get_enabled_app_slugs(self, *, tenant_id: str) -> frozenset[str]:
        _ = tenant_id
        return frozenset({IP_APP_SLUG})

    async def is_app_enabled(self, *, tenant_id: str, app_slug: str) -> bool:
        _ = tenant_id
        return app_slug == IP_APP_SLUG


def wire_dynamic_pdp_runtime(
    app: FastAPI,
    active_identity: dict[str, IdentityContext],
) -> None:
    """Attaches a real fail-closed Local PDP runtime following `active_identity['current']`."""
    runtime = StubAuthzRuntime(
        directory=_DynamicIdentityDirectory(active_identity),
        entitlements=_AllTenantsIpEntitled(),
        principal_cache=L1LruPrincipalCache(max_principals=100, ttl_seconds=60.0),
    )
    app.state.identity_authz = runtime
    app.state.db_provider = StubDbProvider()

    @app.middleware("http")
    async def _attach_dynamic_principal(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        ctx = active_identity["current"]
        now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
        request.state.principal = PrincipalContext(
            user_id=ctx.subject,
            idp_issuer="https://idp.example",
            idp_subject=ctx.subject,
            actor_type=ActorType.HUMAN,
            token_issued_at=now,
        )
        return await call_next(request)
