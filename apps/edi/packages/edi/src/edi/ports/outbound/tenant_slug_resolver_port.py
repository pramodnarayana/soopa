"""Port for resolving tenant identity from an AS2 Host-header slug."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

__all__ = ["TenantRoutingInfo", "TenantSlugResolverPort"]


@dataclass(frozen=True)
class TenantRoutingInfo:
    """Minimal immutable tenant projection needed for Host-header AS2 routing."""

    tenant_id: str
    slug: str
    status: str

    @property
    def is_active(self) -> bool:
        return self.status.strip().lower() == "active"


class TenantSlugResolverPort(Protocol):
    """Port for resolving a tenant by its unique URL slug (with optional caching in adapters)."""

    async def resolve_by_slug(self, slug: str) -> TenantRoutingInfo | None: ...

    async def get_slug_by_tenant_id(self, tenant_id: str) -> str | None: ...
