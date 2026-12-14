"""Outbound Port implemented by each bounded context (`billing`, `orders`, etc.) to serve Dynamic Watch catalogs."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol, TypeVar, runtime_checkable

from config_sync.domain.dtos import ConfigCursor, ConfigDeltaEvent, ConfigSnapshot
from config_sync.ports.config_changelog_port import ConfigChangelogRepositoryPort

_SessionT_co = TypeVar("_SessionT_co", covariant=True)
_SessionT_contra = TypeVar("_SessionT_contra", contravariant=True)
SessionScopeFactory = Callable[[], AbstractAsyncContextManager[_SessionT_co]]


@runtime_checkable
class ConfigCatalogProviderPort(Protocol):
    """Domain-implemented provider supplying authoritative snapshots and incremental deltas for one app."""

    @property
    def app_id(self) -> str:
        """Logical application identifier (e.g. `'billing'`, `'orders'`)."""
        ...

    async def get_tenant_snapshot(self, *, tenant_id: str) -> ConfigSnapshot:
        """Returns the complete authoritative active configuration snapshot for `tenant_id`."""
        ...

    async def get_deltas_since(
        self, *, tenant_id: str, since_cursor: ConfigCursor
    ) -> list[ConfigDeltaEvent]:
        """Returns ordered incremental delta events strictly newer than `since_cursor`."""
        ...


@runtime_checkable
class ConfigCatalogProviderFactory(Protocol[_SessionT_contra]):
    """Plugin factory contract registered via `soopa.config_catalog_providers` entry points."""

    def __call__(
        self,
        *,
        session_factory: SessionScopeFactory[_SessionT_contra],
        changelog_repo: ConfigChangelogRepositoryPort,
    ) -> ConfigCatalogProviderPort: ...


__all__ = [
    "ConfigCatalogProviderFactory",
    "ConfigCatalogProviderPort",
    "SessionScopeFactory",
]
