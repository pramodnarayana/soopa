"""Composition Root helpers wiring Universal Control-to-Data Plane Dynamic Watch."""

from __future__ import annotations

import importlib.metadata
import os
from collections.abc import Mapping
from typing import Literal, cast

from config_sync.adapters.inbound.watch_auth_strategies import (
    AllowUnauthenticatedDevWatchAuthStrategy,
    BearerTokenWatchAuthStrategy,
    FailClosedUnconfiguredAuthStrategy,
)
from config_sync.gateway import create_config_watch_gateway_app
from config_sync.ports.config_catalog_provider_port import (
    ConfigCatalogProviderFactory,
    ConfigCatalogProviderPort,
    SessionScopeFactory,
)
from config_sync.ports.config_changelog_port import ConfigChangelogRepositoryPort
from config_sync.ports.config_watch_auth_port import ConfigWatchAuthStrategyPort
from config_sync.provider import ConfigSyncProvider
from database.config_changelog import CONTROL_PLANE_OLTP_SERVER_SETTINGS
from database.provider import DatabaseProvider
from fastapi import FastAPI
from identity.adapters.outbound.config_sync.identity_config_catalog_provider import (
    IdentityConfigCatalogProvider,
)
from identity.domain.identity_context import PLATFORM_TENANT_ID
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import SettingsConfigDict
from seedwork.infra.config import CleanBaseSettings, load_settings_safely, normalize_env_alias
from seedwork.infra.config_models import PlatformDatabaseSettings
from sqlalchemy.ext.asyncio import AsyncSession

from unified_api.bootstrap.observability import setup_observability
from unified_api.registry import discover_api_module_entry_points, parse_enabled_app_names

# Single canonical platform sentinel tenant shared across all tenants (zero dual `*` sentinel).
PLATFORM_SHARED_CONFIG_TENANT_IDS: tuple[str, ...] = (PLATFORM_TENANT_ID,)

CONFIG_CATALOG_PROVIDERS_ENTRY_POINT_GROUP = "soopa.config_catalog_providers"


class WatchGatewaySettings(CleanBaseSettings):
    """Minimal self-contained settings for the standalone `config-watch-gateway` container.

    Decouples the Watch Gateway from web-only API requirements such as `CORS_ALLOWED_ORIGINS`
    and OIDC configuration so it boots cleanly on ECS Fargate, Kubernetes, and on-prem.
    """

    model_config = SettingsConfigDict(extra="ignore")

    env: Literal["development", "staging", "production"] = Field(
        validation_alias=AliasChoices("ENV", "ENVIRONMENT"), default="development"
    )

    @field_validator("env", mode="before")
    @classmethod
    def _normalize_env_alias(cls, value: object) -> object:
        return normalize_env_alias(value)

    database: PlatformDatabaseSettings = Field(default_factory=PlatformDatabaseSettings)
    enabled_apps: str = Field(
        default="*",
        validation_alias="ENABLED_APPS",
    )
    config_sync_internal_token: str = Field(
        default="",
        validation_alias="CONFIG_SYNC_INTERNAL_TOKEN",
    )
    poll_interval_seconds: float = Field(
        default=0.15,
        validation_alias="CONFIG_WATCH_POLL_INTERVAL_SECONDS",
    )
    batch_size: int = Field(
        default=500,
        validation_alias="CONFIG_WATCH_BATCH_SIZE",
    )


def discover_config_catalog_provider_entry_points() -> dict[str, importlib.metadata.EntryPoint]:
    """Discovers installed ``soopa.config_catalog_providers`` entry points by app name."""
    discovered: dict[str, importlib.metadata.EntryPoint] = {}
    for ep in importlib.metadata.entry_points(group=CONFIG_CATALOG_PROVIDERS_ENTRY_POINT_GROUP):
        normalized = ep.name.strip().lower()
        if normalized:
            discovered[normalized] = ep
    return discovered


def resolve_watch_auth_strategy(
    *,
    internal_token: str,
    env: str,
) -> ConfigWatchAuthStrategyPort:
    """Selects fail-closed Bearer auth in all environments, permitting anonymous access only in local dev."""
    cleaned = internal_token.strip()
    if cleaned:
        return BearerTokenWatchAuthStrategy(cleaned)
    if env == "development":
        return AllowUnauthenticatedDevWatchAuthStrategy()
    return FailClosedUnconfiguredAuthStrategy()


def build_config_catalog_providers(
    *,
    session_factory: SessionScopeFactory[AsyncSession],
    changelog_repo: ConfigChangelogRepositoryPort,
    enabled_apps: str,
    provider_entry_points: Mapping[str, importlib.metadata.EntryPoint] | None = None,
) -> list[ConfigCatalogProviderPort]:
    """Assembles `ConfigCatalogProviderPort` adapters for identity + enabled app plugins."""
    catalog = (
        provider_entry_points
        if provider_entry_points is not None
        else discover_config_catalog_provider_entry_points()
    )
    known_apps = (
        set(catalog)
        if provider_entry_points is not None
        else set(catalog) | set(discover_api_module_entry_points())
    )
    app_names = parse_enabled_app_names(enabled_apps, available_apps=known_apps)
    providers: list[ConfigCatalogProviderPort] = [
        IdentityConfigCatalogProvider(
            session_factory=session_factory,
            changelog_repo=changelog_repo,
        )
    ]
    for app_name in app_names:
        ep = catalog.get(app_name)
        if ep is None:
            continue
        try:
            loaded = ep.load()
        except Exception as exc:
            raise RuntimeError(
                f"Failed to load config catalog provider '{app_name}' ({ep.value}): {exc}"
            ) from exc
        if not isinstance(loaded, ConfigCatalogProviderFactory):
            raise TypeError(
                f"Entry point '{ep.name}' ({ep.value}) does not satisfy ConfigCatalogProviderFactory"
            )
        factory = cast(ConfigCatalogProviderFactory[AsyncSession], loaded)
        provider = factory(
            session_factory=session_factory,
            changelog_repo=changelog_repo,
        )
        if not isinstance(provider, ConfigCatalogProviderPort):
            raise TypeError(
                f"Factory '{ep.name}' ({ep.value}) returned object not satisfying ConfigCatalogProviderPort"
            )
        providers.append(provider)
    return providers


def create_watch_gateway_app(enabled_apps: str | None = None) -> FastAPI:
    """Creates the standalone Shopify-style Control Plane Config Watch Gateway ASGI app.

    Sole canonical owner of `/api/v1/internal/*/config/*` in every environment.
    Runs `ChangelogCursorBroadcasterBridge` (linearizable `(txid, version)` Drain-Until-Empty
    tailer) inside this dedicated container so `unified-api` remains 100% pure stateless HTTP.
    """
    settings = load_settings_safely(WatchGatewaySettings)
    resolved_enabled = enabled_apps if enabled_apps is not None else settings.enabled_apps
    db_url = os.environ.get("DATABASE_URL") or str(settings.database.global_url)
    db_provider = DatabaseProvider.from_url(
        db_url,
        server_settings=CONTROL_PLANE_OLTP_SERVER_SETTINGS,
    )
    changelog_repo = ConfigSyncProvider.create_changelog_repository(
        session_factory=db_provider.session,
        shared_tenant_ids=PLATFORM_SHARED_CONFIG_TENANT_IDS,
    )
    broadcaster = ConfigSyncProvider.create_broadcaster(
        broadcast_tenant_ids=PLATFORM_SHARED_CONFIG_TENANT_IDS,
    )
    providers = build_config_catalog_providers(
        session_factory=db_provider.session,
        changelog_repo=changelog_repo,
        enabled_apps=resolved_enabled,
    )
    auth_strategy = resolve_watch_auth_strategy(
        internal_token=settings.config_sync_internal_token,
        env=settings.env,
    )
    app = create_config_watch_gateway_app(
        changelog_repo=changelog_repo,
        providers=providers,
        auth_strategy=auth_strategy,
        broadcaster=broadcaster,
        poll_interval_seconds=settings.poll_interval_seconds,
        batch_size=settings.batch_size,
        on_shutdown=db_provider.close,
    )
    setup_observability(app, service_name="soopa-config-watch-gateway")
    return app


__all__ = [
    "CONFIG_CATALOG_PROVIDERS_ENTRY_POINT_GROUP",
    "PLATFORM_SHARED_CONFIG_TENANT_IDS",
    "WatchGatewaySettings",
    "build_config_catalog_providers",
    "create_watch_gateway_app",
    "discover_config_catalog_provider_entry_points",
    "resolve_watch_auth_strategy",
]
