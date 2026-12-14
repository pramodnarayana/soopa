"""Entry-point factory for registering the EDI Dynamic Watch ConfigCatalogProviderPort."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from config_sync.ports.config_catalog_provider_port import (
    ConfigCatalogProviderPort,
    SessionScopeFactory,
)
from config_sync.ports.config_changelog_port import ConfigChangelogRepositoryPort
from edi.adapters.outbound.config_sync.edi_config_catalog_provider import EdiConfigCatalogProvider
from edi.adapters.outbound.database.replication_registry import REPLICATION_GRAPH


def create_edi_config_catalog_provider(
    *,
    session_factory: SessionScopeFactory[AsyncSession],
    changelog_repo: ConfigChangelogRepositoryPort,
) -> ConfigCatalogProviderPort:
    """Builds `EdiConfigCatalogProvider` for host Watch Gateway discovery."""
    return EdiConfigCatalogProvider(
        session_factory=session_factory,
        changelog_repo=changelog_repo,
        replication_graph=REPLICATION_GRAPH,
    )


__all__ = ["create_edi_config_catalog_provider"]
