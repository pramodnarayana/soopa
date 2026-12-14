"""Entry-point factory for registering the IP Dynamic Watch ConfigCatalogProviderPort."""

from __future__ import annotations

from config_sync.ports.config_catalog_provider_port import (
    ConfigCatalogProviderPort,
    SessionScopeFactory,
)
from config_sync.ports.config_changelog_port import ConfigChangelogRepositoryPort
from sqlalchemy.ext.asyncio import AsyncSession

from ip.engine.adapters.outbound.config_sync.ip_config_catalog_provider import (
    IpConfigCatalogProvider,
)
from ip.engine.bootstrap.container import create_ip_control_plane_uow


def create_ip_config_catalog_provider(
    *,
    session_factory: SessionScopeFactory[AsyncSession],
    changelog_repo: ConfigChangelogRepositoryPort,
) -> ConfigCatalogProviderPort:
    """Builds `IpConfigCatalogProvider` for host Watch Gateway discovery."""
    return IpConfigCatalogProvider(
        session_factory=session_factory,
        changelog_repo=changelog_repo,
        cp_uow_factory=create_ip_control_plane_uow,
    )


__all__ = ["create_ip_config_catalog_provider"]
