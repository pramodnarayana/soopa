"""SQLAlchemy adapter for resolving tenant identity from an AS2 Host-header slug."""

from __future__ import annotations

import time
from collections import OrderedDict

from sqlalchemy import func, select

from database.models.identity import Tenant
from database.router import DatabaseRouterPort
from edi.ports.outbound.tenant_slug_resolver_port import (
    TenantRoutingInfo,
    TenantSlugResolverPort,
)

_DEFAULT_POSITIVE_TTL_SECS = 60.0
_DEFAULT_NEGATIVE_TTL_SECS = 10.0
_DEFAULT_MAX_ENTRIES = 2048


class SqlAlchemyTenantSlugResolver(TenantSlugResolverPort):
    """Resolves `identity.tenants` by URL slug with bounded positive/negative TTL caching."""

    def __init__(
        self,
        db_router: DatabaseRouterPort,
        *,
        positive_ttl_secs: float = _DEFAULT_POSITIVE_TTL_SECS,
        negative_ttl_secs: float = _DEFAULT_NEGATIVE_TTL_SECS,
        max_entries: int = _DEFAULT_MAX_ENTRIES,
    ) -> None:
        self._db_router = db_router
        self._positive_ttl_secs = positive_ttl_secs
        self._negative_ttl_secs = negative_ttl_secs
        self._max_entries = max_entries
        self._by_slug: OrderedDict[str, tuple[float, TenantRoutingInfo | None]] = OrderedDict()
        self._slug_by_tenant_id: OrderedDict[str, tuple[float, str | None]] = OrderedDict()

    async def resolve_by_slug(self, slug: str) -> TenantRoutingInfo | None:
        normalized = slug.strip().lower()
        if not normalized:
            return None

        now = time.monotonic()
        cached = self._by_slug.get(normalized)
        if cached is not None:
            expires_at, value = cached
            if now < expires_at:
                self._by_slug.move_to_end(normalized)
                return value
            self._by_slug.pop(normalized, None)

        async with self._db_router.global_session_scope() as session:
            result = await session.execute(
                select(Tenant.id, Tenant.slug, Tenant.status).where(
                    func.lower(Tenant.slug) == normalized,
                    Tenant.deleted_at.is_(None),
                )
            )
            row = result.first()

        if row is None:
            self._put_slug_cache(normalized, None, now + self._negative_ttl_secs)
            return None

        info = TenantRoutingInfo(
            tenant_id=str(row.id),
            slug=str(row.slug).strip().lower(),
            status=str(row.status),
        )
        expires_at = now + self._positive_ttl_secs
        self._put_slug_cache(normalized, info, expires_at)
        self._put_tenant_id_cache(info.tenant_id, info.slug, expires_at)
        return info

    async def get_slug_by_tenant_id(self, tenant_id: str) -> str | None:
        normalized_id = tenant_id.strip()
        if not normalized_id:
            return None

        now = time.monotonic()
        cached = self._slug_by_tenant_id.get(normalized_id)
        if cached is not None:
            expires_at, value = cached
            if now < expires_at:
                self._slug_by_tenant_id.move_to_end(normalized_id)
                return value
            self._slug_by_tenant_id.pop(normalized_id, None)

        async with self._db_router.global_session_scope() as session:
            result = await session.execute(
                select(Tenant.slug).where(
                    Tenant.id == normalized_id,
                    Tenant.deleted_at.is_(None),
                )
            )
            slug = result.scalar_one_or_none()

        if slug is None:
            self._put_tenant_id_cache(normalized_id, None, now + self._negative_ttl_secs)
            return None

        normalized_slug = str(slug).strip().lower()
        self._put_tenant_id_cache(normalized_id, normalized_slug, now + self._positive_ttl_secs)
        return normalized_slug

    def invalidate_slug(self, slug: str) -> None:
        self._by_slug.pop(slug.strip().lower(), None)

    def invalidate_tenant(self, tenant_id: str) -> None:
        self._slug_by_tenant_id.pop(tenant_id.strip(), None)

    def _put_slug_cache(
        self, slug: str, value: TenantRoutingInfo | None, expires_at: float
    ) -> None:
        self._by_slug[slug] = (expires_at, value)
        self._by_slug.move_to_end(slug)
        while len(self._by_slug) > self._max_entries:
            self._by_slug.popitem(last=False)

    def _put_tenant_id_cache(self, tenant_id: str, value: str | None, expires_at: float) -> None:
        self._slug_by_tenant_id[tenant_id] = (expires_at, value)
        self._slug_by_tenant_id.move_to_end(tenant_id)
        while len(self._slug_by_tenant_id) > self._max_entries:
            self._slug_by_tenant_id.popitem(last=False)
