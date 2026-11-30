from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from seedwork.domain.aggregate import AggregateRoot

from identity.domain.events import RoleCreatedEvent


class Capability(StrEnum):
    """
    Standard dynamic capabilities representing discrete permissions across the platform.
    These map to PostgreSQL arrays inside the Identity Roles table.
    """

    # Global / Platform capabilities
    PLATFORM_ADMIN = "platform:admin"  # Grants full control over everything
    PLATFORM_IMPERSONATE = "platform:impersonate"  # Audited break-glass support impersonation

    # Tenant Management
    TENANT_ADMIN = "tenant:admin"  # Grants full control over a specific tenant
    TENANT_SETTINGS_READ = "tenant_settings:read"
    TENANT_SETTINGS_WRITE = "tenant_settings:write"

    # Identity & Access Management (IAM)
    USERS_READ = "users:read"
    USERS_WRITE = "users:write"
    ROLES_READ = "roles:read"
    ROLES_WRITE = "roles:write"

    # Integration
    API_KEYS_READ = "api_keys:read"
    API_KEYS_WRITE = "api_keys:write"
    WEBHOOKS_READ = "webhooks:read"
    WEBHOOKS_WRITE = "webhooks:write"

    # Business Domains
    INVOICES_READ = "invoices:read"
    INVOICES_WRITE = "invoices:write"

    # Integration Platform (IP)
    IP_RECORDS_CANONICAL_READ = "ip:records:canonical:read"
    IP_RECORDS_RAW_READ = "ip:records:raw:read"
    IP_TRACES_READ = "ip:traces:read"
    IP_SYNC_TRIGGER = "ip:sync:trigger"
    IP_FLOWS_READ = "ip:flows:read"
    IP_FLOWS_WRITE = "ip:flows:write"
    IP_FLOWS_EXECUTE = "ip:flows:execute"

    # Electronic Data Interchange (EDI)
    EDI_AS2_READ = "edi:as2:read"
    EDI_AS2_WRITE = "edi:as2:write"
    EDI_PARTNERS_READ = "edi:partners:read"
    EDI_PARTNERS_WRITE = "edi:partners:write"
    EDI_ROUTES_READ = "edi:routes:read"
    EDI_ROUTES_WRITE = "edi:routes:write"
    EDI_TRANSACTIONS_READ = "edi:transactions:read"
    EDI_TRANSACTIONS_WRITE = "edi:transactions:write"


# Capabilities strictly eligible for tenant-scoped M2M API tokens.
# Privileged platform, IAM, user, role, API-key, and tenant-settings capabilities
# are intentionally excluded and additionally enforced with machine_allowed=False in the PDP catalog.
M2M_ALLOWED_CAPABILITIES: frozenset[str] = frozenset(
    {
        Capability.EDI_AS2_READ.value,
        Capability.EDI_AS2_WRITE.value,
        Capability.EDI_PARTNERS_READ.value,
        Capability.EDI_PARTNERS_WRITE.value,
        Capability.EDI_ROUTES_READ.value,
        Capability.EDI_ROUTES_WRITE.value,
        Capability.EDI_TRANSACTIONS_READ.value,
        Capability.EDI_TRANSACTIONS_WRITE.value,
        Capability.IP_RECORDS_CANONICAL_READ.value,
        Capability.IP_RECORDS_RAW_READ.value,
        Capability.IP_TRACES_READ.value,
        Capability.IP_SYNC_TRIGGER.value,
        Capability.IP_FLOWS_READ.value,
        Capability.IP_FLOWS_WRITE.value,
        Capability.IP_FLOWS_EXECUTE.value,
        Capability.WEBHOOKS_READ.value,
        Capability.WEBHOOKS_WRITE.value,
        Capability.INVOICES_READ.value,
    }
)

# Least-privilege default scopes when creating an API token without specifying explicit scopes.
M2M_DEFAULT_CAPABILITIES: tuple[str, ...] = (
    Capability.EDI_TRANSACTIONS_READ.value,
    Capability.EDI_TRANSACTIONS_WRITE.value,
)

# Tenant-wide capability domains that do not require an app-specific subscription.
# All other machine-eligible domains (e.g., "edi", "ip") require an active tenant app subscription.
CORE_TENANT_MACHINE_DOMAINS: frozenset[str] = frozenset({"integration", "billing"})


@dataclass(frozen=True, kw_only=True)
class CapabilityDescriptor:
    """
    Domain entity representing a discrete system capability / permission in the catalog.
    Used by the IAM Admin UI to render permission matrices, checkboxes, tooltips, and category trees.
    """

    code: str
    domain: str
    resource: str
    action: str
    display_name: str
    description: str
    is_sensitive: bool = False
    requires_mfa: bool = False
    machine_allowed: bool = True
    tier_scope: str = "TENANT"


def is_capability_domain_enabled_for_tenant(
    domain: str,
    enabled_app_slugs: frozenset[str],
) -> bool:
    """Return True when a capability domain is either core tenant-wide or subscribed by the tenant."""
    normalized_domain = domain.strip().lower()
    if normalized_domain in CORE_TENANT_MACHINE_DOMAINS:
        return True
    return normalized_domain in {slug.strip().lower() for slug in enabled_app_slugs}


def filter_grantable_machine_capabilities(
    catalog: Iterable[CapabilityDescriptor],
    *,
    enabled_app_slugs: frozenset[str],
    caller_capabilities: frozenset[str],
    is_admin_caller: bool,
) -> list[CapabilityDescriptor]:
    """
    Filter the authoritative capability catalog to scopes grantable to a tenant M2M API token.

    Enforces three invariants simultaneously:
    1. Machine eligibility (`cap.machine_allowed` and `cap.code in M2M_ALLOWED_CAPABILITIES`).
    2. Tenant app entitlement (`cap.domain` is core tenant-wide or in `enabled_app_slugs`).
    3. Caller privilege ceiling (non-admin callers cannot mint scopes they do not hold).
    """
    grantable: list[CapabilityDescriptor] = []
    for cap in catalog:
        if not cap.machine_allowed or cap.code not in M2M_ALLOWED_CAPABILITIES:
            continue
        if not is_capability_domain_enabled_for_tenant(cap.domain, enabled_app_slugs):
            continue
        if not is_admin_caller and cap.code not in caller_capabilities:
            continue
        grantable.append(cap)
    return sorted(grantable, key=lambda c: (c.domain, c.resource, c.action))


class StandardRole(StrEnum):
    """
    Standard out-of-the-box roles that should be seeded.
    """

    PLATFORM_ADMIN = "PlatformAdmin"
    TENANT_ADMIN = "TenantAdmin"
    CUSTOMER_SUPPORT = "CustomerSupport"
    CUSTOMER = "Customer"
    VIEWER = "Viewer"
    DEVELOPER = "Developer"


@dataclass(kw_only=True)
class Role(AggregateRoot):
    """
    Domain entity representing a PBAC Role.
    """

    id: str
    tenant_id: str | None
    name: str
    description: str | None
    capabilities: list[str] = field(default_factory=list)
    deny_capabilities: list[str] = field(default_factory=list)
    is_system: bool = False

    def __post_init__(self) -> None:
        super().__init__()

    @classmethod
    def create(
        cls,
        id: str,
        tenant_id: str | None,
        name: str,
        description: str | None,
        capabilities: list[str],
        deny_capabilities: list[str] | None = None,
        is_system: bool = False,
    ) -> "Role":
        role = cls(
            id=id,
            tenant_id=tenant_id,
            name=name,
            description=description,
            capabilities=capabilities,
            deny_capabilities=list(deny_capabilities or []),
            is_system=is_system,
        )
        role.add_domain_event(
            RoleCreatedEvent(
                role_id=role.id,
                name=role.name,
                capabilities=tuple(role.capabilities),
            )
        )
        return role
