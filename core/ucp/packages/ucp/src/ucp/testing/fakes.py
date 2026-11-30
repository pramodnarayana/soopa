from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Self

from identity.domain.api_token import ApiToken
from identity.domain.authorization import (
    M2M_ALLOWED_CAPABILITIES,
    CapabilityDescriptor,
    Role,
)
from identity.domain.constants import MembershipScope, MembershipStatus, TenantIsolationMode
from identity.domain.identity_context import PLATFORM_TENANT_ID
from identity.domain.user import User
from identity.ports.outbound.api_token_repository_port import ApiTokenRepositoryPort
from identity.ports.outbound.capability_repository_port import CapabilityRepositoryPort
from identity.ports.outbound.role_repository_port import RoleRepositoryPort
from identity.ports.outbound.tenant_entitlement_port import TenantEntitlementPort
from identity.ports.outbound.user_repository_port import UserRepositoryPort
from seedwork.domain.types import JsonDict

from ucp.application.dto.shard_allocation import ShardCandidateDTO
from ucp.domain.app import App
from ucp.domain.constants import LifecycleStatus
from ucp.domain.tenant import Tenant
from ucp.domain.webhook import Webhook
from ucp.ports.outbound.app_repository_port import AppRepositoryPort
from ucp.ports.outbound.idempotency_repository_port import IdempotencyRepositoryPort
from ucp.ports.outbound.tenant_repository_port import TenantRepositoryPort
from ucp.ports.outbound.uow_port import UcpUnitOfWorkPort
from ucp.ports.outbound.webhook_repository_port import WebhookRepositoryPort


class FakeTenantRepository(TenantRepositoryPort):
    def __init__(self) -> None:
        self.tenants: list[Tenant] = []
        self.saved_tenants: list[Tenant] = []
        self.allocations: list[tuple[str, str, str]] = []
        self.subscriptions: dict[tuple[str, str], str] = {}
        self.shard_statuses: dict[tuple[str, str], str] = {}
        self.candidate_shards: list[ShardCandidateDTO] | None = None

    async def save(self, tenant: Tenant, idempotency_key: str | None = None) -> None:
        self.saved_tenants.append(tenant)
        self.tenants = [t for t in self.tenants if t.id != tenant.id]
        self.tenants.append(tenant)

    async def insert_if_slug_available(
        self, tenant: Tenant, idempotency_key: str | None = None
    ) -> bool:
        if any(t.slug == tenant.slug for t in self.tenants):
            return False
        await self.save(tenant, idempotency_key)
        return True

    async def find_by_id(self, id: str) -> Tenant | None:
        return next((t for t in self.tenants if t.id == id), None)

    async def find_by_idp_realm(self, idp_realm_name: str) -> Tenant | None:
        return next(
            (
                t
                for t in self.tenants
                if t.idp_realm_name == idp_realm_name
                and t.isolation_mode == TenantIsolationMode.DEDICATED_IDP_ORG
            ),
            None,
        )

    async def find_all(self) -> list[Tenant]:
        return self.tenants

    async def delete(self, tenant: Tenant, idempotency_key: str | None = None) -> None:
        self.tenants = [t for t in self.tenants if t.id != tenant.id]

    async def soft_delete_tenant_infrastructure(self, tenant_id: str) -> None:
        pass

    async def allocate_shard(self, tenant_id: str, app_id: str, shard_id: str) -> None:
        self.allocations.append((tenant_id, app_id, shard_id))
        self.shard_statuses[(tenant_id, app_id)] = LifecycleStatus.ACTIVE.value

    async def upsert_app_subscription(self, tenant_id: str, app_id: str, status: str) -> None:
        self.subscriptions[(tenant_id, app_id)] = status

    async def update_shard_status(self, tenant_id: str, app_id: str, status: str) -> None:
        self.shard_statuses[(tenant_id, app_id)] = status

    async def get_allocated_shard(self, tenant_id: str, app_id: str) -> str | None:
        for t_id, a_id, s_id in reversed(self.allocations):
            if (
                t_id == tenant_id
                and a_id == app_id
                and self.shard_statuses.get((t_id, a_id), LifecycleStatus.ACTIVE.value)
                == LifecycleStatus.ACTIVE.value
            ):
                return s_id
        return None

    async def get_retained_shard(self, tenant_id: str, app_id: str) -> str | None:
        for t_id, a_id, s_id in reversed(self.allocations):
            if t_id == tenant_id and a_id == app_id:
                return s_id
        return None

    async def list_active_candidate_shards(
        self, app_slug: str, app_id: str
    ) -> list[ShardCandidateDTO]:
        if self.candidate_shards is not None:
            return [
                c
                for c in self.candidate_shards
                if c.status == "active" and c.shard_id.startswith(f"{app_slug}_")
            ]
        return [
            ShardCandidateDTO(
                shard_id=f"{app_slug}_shard_1",
                shard_name=f"{app_slug.upper()} Primary Shard",
                current_tenant_count=0,
                status="active",
            )
        ]


class FakeUserRepository(UserRepositoryPort):
    def __init__(self) -> None:
        self.users: list[User] = []
        self.tenant_memberships: set[tuple[str, str]] = set()

    async def find_users_by_tenant(self, tenant_id: str) -> list[User]:
        return [user for user in self.users if (tenant_id, user.id) in self.tenant_memberships]

    async def has_any_tenant_memberships(self, user_id: str) -> bool:
        return any(
            member_user_id == user_id and tenant_id != PLATFORM_TENANT_ID
            for tenant_id, member_user_id in self.tenant_memberships
        )

    async def upsert_tenant_membership(
        self,
        *,
        tenant_id: str,
        user_id: str,
        scope: MembershipScope = MembershipScope.DIRECT,
        status: MembershipStatus = MembershipStatus.ACTIVE,
    ) -> None:
        del scope
        if status == MembershipStatus.ACTIVE:
            self.tenant_memberships.add((tenant_id, user_id))
        else:
            self.tenant_memberships.discard((tenant_id, user_id))

    async def remove_tenant_membership(self, *, tenant_id: str, user_id: str) -> None:
        self.tenant_memberships.discard((tenant_id, user_id))

    async def find_by_email(self, email: str) -> User | None:
        return next((u for u in self.users if u.email == email), None)

    async def find_by_id(self, user_id: str) -> User | None:
        return next((u for u in self.users if u.id == user_id), None)

    async def find_by_idp_user_id(self, idp_user_id: str) -> User | None:
        return next((u for u in self.users if u.idp_user_id == idp_user_id), None)

    async def find_by_id_and_tenant(self, user_id: str, tenant_id: str) -> User | None:
        return next(
            (
                u
                for u in self.users
                if u.id == user_id and (tenant_id, u.id) in self.tenant_memberships
            ),
            None,
        )

    async def delete(self, user: User) -> None:
        self.users = [u for u in self.users if u.id != user.id]

    async def save(self, user: User) -> None:
        self.users = [u for u in self.users if u.id != user.id]
        self.users.append(user)


class FakeRoleRepository(RoleRepositoryPort):
    def __init__(self) -> None:
        self.roles: list[Role] = []
        self.user_roles: list[tuple[str | None, str, str]] = []

    async def get_user_capabilities(self, tenant_id: str | None, user_id: str) -> set[str]:
        return set()

    async def get_by_id(self, role_id: str) -> Role | None:
        return next((r for r in self.roles if r.id == role_id), None)

    async def get_platform_role_by_id(self, role_id: str) -> Role | None:
        return next(
            (r for r in self.roles if r.id == role_id and r.tenant_id == PLATFORM_TENANT_ID), None
        )

    async def get_platform_role_by_name(self, name: str) -> Role | None:
        return next(
            (r for r in self.roles if r.tenant_id == PLATFORM_TENANT_ID and r.name == name), None
        )

    async def get_platform_roles(self) -> list[Role]:
        return [r for r in self.roles if r.tenant_id == PLATFORM_TENANT_ID]

    async def save(self, role: Role) -> None:
        self.roles = [r for r in self.roles if r.id != role.id]
        self.roles.append(role)

    async def assign_user_role(self, tenant_id: str | None, user_id: str, role_id: str) -> None:
        self.user_roles.append((tenant_id, user_id, role_id))

    async def remove_user_roles(self, tenant_id: str | None, user_id: str) -> None:
        self.user_roles = [
            r for r in self.user_roles if not (r[0] == tenant_id and r[1] == user_id)
        ]


class DummyApiTokenRepository(ApiTokenRepositoryPort):
    def __init__(self) -> None:
        self.tokens: list[ApiToken] = []

    async def get_all_by_tenant(self, tenant_id: str) -> list[ApiToken]:
        return [t for t in self.tokens if t.tenant_id == tenant_id]

    async def get_by_id(self, token_id: str, tenant_id: str) -> ApiToken | None:
        return next((t for t in self.tokens if t.id == token_id and t.tenant_id == tenant_id), None)

    async def save(self, token: ApiToken) -> ApiToken:
        existing = await self.get_by_id(token.id, token.tenant_id)
        if existing is not None:
            self.tokens.remove(existing)
        self.tokens.append(token)
        return token

    async def delete(self, token_id: str, tenant_id: str) -> bool:
        token = await self.get_by_id(token_id, tenant_id)
        if token is not None:
            self.tokens.remove(token)
            return True
        return False

    async def get_by_client_id(
        self, client_id: str, now: datetime | None = None
    ) -> ApiToken | None:
        return next(
            (
                t
                for t in self.tokens
                if t.client_id == client_id and t.active and not t.is_expired(at=now)
            ),
            None,
        )

    async def record_last_used(
        self,
        token_id: str,
        *,
        used_at: datetime,
        min_interval: timedelta = timedelta(minutes=5),
    ) -> bool:
        token = next((t for t in self.tokens if t.id == token_id), None)
        if token is None:
            return False
        effective_used_at = (
            used_at.replace(tzinfo=UTC) if used_at.tzinfo is None else used_at.astimezone(UTC)
        )
        if token.last_used_at is not None:
            last_used = (
                token.last_used_at.replace(tzinfo=UTC)
                if token.last_used_at.tzinfo is None
                else token.last_used_at.astimezone(UTC)
            )
            if (effective_used_at - last_used) < min_interval:
                return False
        token.last_used_at = effective_used_at
        return True


def _build_default_test_capabilities() -> list[CapabilityDescriptor]:
    descriptors: list[CapabilityDescriptor] = []
    for code in sorted(M2M_ALLOWED_CAPABILITIES):
        parts = code.split(":")
        if parts[0] in ("edi", "ip"):
            domain = parts[0]
            resource = ":".join(parts[1:-1]) or parts[0]
            action = parts[-1]
        elif parts[0] == "webhooks":
            domain = "integration"
            resource = "webhooks"
            action = parts[-1]
        else:
            domain = "billing"
            resource = parts[0]
            action = parts[-1]
        descriptors.append(
            CapabilityDescriptor(
                code=code,
                domain=domain,
                resource=resource,
                action=action,
                display_name=code.replace(":", " ").title(),
                description=f"Test capability {code}",
                machine_allowed=True,
            )
        )
    descriptors.append(
        CapabilityDescriptor(
            code="users:write",
            domain="identity",
            resource="users",
            action="write",
            display_name="Manage Users",
            description="Manage tenant users.",
            is_sensitive=True,
            machine_allowed=False,
        )
    )
    return descriptors


class FakeCapabilityRepository(CapabilityRepositoryPort):
    def __init__(self, capabilities: list[CapabilityDescriptor] | None = None) -> None:
        self.capabilities: list[CapabilityDescriptor] = (
            list(capabilities) if capabilities is not None else _build_default_test_capabilities()
        )

    async def list_all(self) -> list[CapabilityDescriptor]:
        return sorted(self.capabilities, key=lambda c: (c.domain, c.resource, c.action))

    async def list_by_domain(self, domain: str) -> list[CapabilityDescriptor]:
        return sorted(
            [c for c in self.capabilities if c.domain == domain],
            key=lambda c: (c.domain, c.resource, c.action),
        )

    async def get_by_code(self, code: str) -> CapabilityDescriptor | None:
        return next((c for c in self.capabilities if c.code == code), None)


class FakeTenantEntitlementRepository(TenantEntitlementPort):
    def __init__(self, default_enabled_apps: frozenset[str] = frozenset({"edi", "ip"})) -> None:
        self.default_enabled_apps = default_enabled_apps
        self.enabled_apps_by_tenant: dict[str, frozenset[str]] = {}

    async def get_enabled_app_slugs(self, *, tenant_id: str) -> frozenset[str]:
        return self.enabled_apps_by_tenant.get(tenant_id, self.default_enabled_apps)

    async def is_app_enabled(self, *, tenant_id: str, app_slug: str) -> bool:
        return app_slug.strip().lower() in await self.get_enabled_app_slugs(tenant_id=tenant_id)


class DummyAppRepository(AppRepositoryPort):
    def __init__(self) -> None:
        self.apps: list[App] = []

    async def find_all(self) -> list[App]:
        return self.apps

    async def find_by_id(self, app_id: str) -> App | None:
        return next((a for a in self.apps if a.id == app_id), None)


class DummyWebhookRepository(WebhookRepositoryPort):
    async def list_webhooks(self, tenant_id: str) -> Sequence[Webhook]:
        return []

    async def get_webhooks_by_ids(self, tenant_id: str, ids: Sequence[str]) -> Mapping[str, str]:
        return {}

    async def find_by_id(self, tenant_id: str, webhook_id: str) -> Webhook | None:
        return None

    async def save(self, webhook: Webhook, idempotency_key: str | None = None) -> None:
        pass

    async def delete_webhook(
        self, webhook: Webhook, deleted_by: str, idempotency_key: str | None = None
    ) -> None:
        pass


class DummyIdempotencyRepository(IdempotencyRepositoryPort):
    async def get_result(
        self, tenant_id: str, idempotency_key: str
    ) -> tuple[bool, JsonDict | None, int | None]:
        return False, None, None

    async def save_result(
        self,
        tenant_id: str,
        idempotency_key: str,
        response_body: JsonDict,
        response_status_code: int,
    ) -> None:
        pass


class FakeUcpUnitOfWork(UcpUnitOfWorkPort):
    tenant_entitlement_repo: FakeTenantEntitlementRepository

    def __init__(self) -> None:
        self.tenant_repo = FakeTenantRepository()
        self.user_repo = FakeUserRepository()
        self.role_repo = FakeRoleRepository()
        self.capability_repo = FakeCapabilityRepository()
        self.tenant_entitlement_repo = FakeTenantEntitlementRepository()
        self.api_token_repo = DummyApiTokenRepository()
        self.app_repo = DummyAppRepository()
        self.webhook_repo = DummyWebhookRepository()
        self.idempotency_repo = DummyIdempotencyRepository()
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            self.rolled_back = True

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True
