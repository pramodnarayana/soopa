"""Reusable domain-level security invariants for UCP control-plane use cases."""

from __future__ import annotations

from collections.abc import Iterable

from identity.domain.authorization import Role
from identity.domain.identity_context import PLATFORM_TENANT_ID
from seedwork.domain.exceptions import Result

from ucp.domain.exceptions import (
    ProtectedPlatformTenantError,
    RoleScopeForbiddenError,
    SelfModificationForbiddenError,
    UcpError,
    UcpRoleNotFoundError,
)

PLATFORM_CAPABILITY_PREFIX = "platform:"
WILDCARD_CAPABILITY = "*"


def is_platform_capability(capability: str) -> bool:
    """Return True when ``capability`` grants global platform-plane privileges."""
    return capability == WILDCARD_CAPABILITY or capability.startswith(PLATFORM_CAPABILITY_PREFIX)


def validate_mutable_tenant(tenant_id: str, *, action: str) -> Result[None, UcpError]:
    """Reject destructive or lifecycle mutations against the global platform sentinel tenant."""
    if tenant_id == PLATFORM_TENANT_ID:
        return Result.fail(ProtectedPlatformTenantError.for_tenant(tenant_id, action=action))
    return Result.ok(None)


def validate_role_capabilities_for_tenant(
    capabilities: Iterable[str],
    tenant_id: str | None,
    *,
    role_id: str = "",
    role_name: str = "",
) -> Result[None, UcpError]:
    """Enforce strict separation between platform-plane and customer-tenant capabilities."""
    if tenant_id is None:
        return Result.ok(None)

    cap_list = tuple(capabilities)
    has_platform_cap = any(is_platform_capability(cap) for cap in cap_list)
    is_platform_tenant = tenant_id == PLATFORM_TENANT_ID

    if not is_platform_tenant and has_platform_cap:
        label = f"'{role_name}'" if role_name else "with platform capabilities"
        return Result.fail(
            RoleScopeForbiddenError.for_mismatch(
                role_id=role_id,
                role_name=role_name,
                tenant_id=tenant_id,
                reason=(
                    f"Platform-scoped role {label} cannot be used in customer tenant '{tenant_id}'."
                ),
            )
        )

    if is_platform_tenant and not has_platform_cap:
        label = f"'{role_name}'" if role_name else "without platform capabilities"
        return Result.fail(
            RoleScopeForbiddenError.for_mismatch(
                role_id=role_id,
                role_name=role_name,
                tenant_id=tenant_id,
                reason=(
                    f"Customer-scoped role {label} cannot be used in the global "
                    "platform organization."
                ),
            )
        )

    return Result.ok(None)


def validate_role_scope_for_tenant(role: Role, tenant_id: str) -> Result[None, UcpError]:
    """Enforce tenant ownership and strict plane separation for PBAC role assignments."""
    if role.tenant_id not in (None, PLATFORM_TENANT_ID, tenant_id):
        return Result.fail(
            UcpRoleNotFoundError.for_id(
                role.id,
                message=(
                    f"Role '{role.id}' belongs to tenant '{role.tenant_id}' and cannot be "
                    f"assigned in tenant '{tenant_id}'."
                ),
            )
        )

    return validate_role_capabilities_for_tenant(
        role.capabilities,
        tenant_id,
        role_id=role.id,
        role_name=role.name,
    )


def validate_not_self_action(
    *,
    target_user_id: str,
    target_idp_user_id: str | None,
    actor_user_id: str | None,
    action: str,
) -> Result[None, UcpError]:
    """Prevent an authenticated actor from deactivating or deleting their own account."""
    if not actor_user_id:
        return Result.ok(None)

    target_identifiers = {target_user_id}
    if target_idp_user_id:
        target_identifiers.add(target_idp_user_id)

    if actor_user_id in target_identifiers:
        return Result.fail(
            SelfModificationForbiddenError.for_action(user_id=target_user_id, action=action)
        )
    return Result.ok(None)
