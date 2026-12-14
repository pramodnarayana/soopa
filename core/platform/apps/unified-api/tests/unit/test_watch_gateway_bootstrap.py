"""Unit tests verifying standalone `config-watch-gateway` settings and ASGI bootstrap."""

from __future__ import annotations

import importlib.metadata
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import httpx
import pytest
from config_sync.domain.dtos import (
    ChangelogVisibilityWatermark,
    ConfigCursor,
    ConfigDeltaEvent,
    ConfigSnapshot,
)
from config_sync.domain.enums import ConfigChangeAction
from config_sync.ports.config_catalog_provider_port import (
    ConfigCatalogProviderFactory,
    ConfigCatalogProviderPort,
)
from identity.domain.identity_context import PLATFORM_TENANT_ID
from seedwork.domain.types import JsonDict
from sqlalchemy.ext.asyncio import AsyncSession

import unified_api.bootstrap.config_sync as watch_bootstrap
from unified_api.bootstrap.config_sync import (
    PLATFORM_SHARED_CONFIG_TENANT_IDS,
    WatchGatewaySettings,
    build_config_catalog_providers,
    create_watch_gateway_app,
)


class _DummyConfigProvider:
    @property
    def app_id(self) -> str:
        return "alpha"

    async def get_tenant_snapshot(self, *, tenant_id: str) -> ConfigSnapshot:
        return ConfigSnapshot(
            app_id="alpha",
            tenant_id=tenant_id,
            cursor=ConfigCursor.zero(),
            entities={},
        )

    async def get_deltas_since(
        self,
        *,
        tenant_id: str,
        since_cursor: ConfigCursor,
    ) -> list[ConfigDeltaEvent]:
        del tenant_id, since_cursor
        return []


def _provider_factory(**_kwargs: object) -> ConfigCatalogProviderPort:
    return _DummyConfigProvider()


class _SyntheticProviderEntryPoint(importlib.metadata.EntryPoint):
    def load(self) -> ConfigCatalogProviderFactory:
        return _provider_factory


@asynccontextmanager
async def _fake_session_scope() -> AsyncIterator[AsyncSession]:
    yield cast(AsyncSession, object())


class _FakeDbProvider:
    def __init__(self) -> None:
        self.closed = False

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, object())

    async def close(self) -> None:
        self.closed = True


class _FakeChangelogRepository:
    async def append_change(
        self,
        *,
        app_id: str,
        tenant_id: str,
        entity_type: str,
        entity_id: str,
        action: ConfigChangeAction,
        payload: JsonDict,
        event_id: str | None = None,
    ) -> ConfigDeltaEvent:
        del app_id, tenant_id, entity_type, entity_id, action, payload, event_id
        raise NotImplementedError

    async def get_latest_cursor(self, *, app_id: str, tenant_id: str) -> ConfigCursor:
        del app_id, tenant_id
        return ConfigCursor.zero()

    async def get_global_safe_cursor(self) -> ConfigCursor:
        return ConfigCursor.zero()

    async def get_deltas_since(
        self,
        *,
        app_id: str,
        tenant_id: str,
        since_cursor: ConfigCursor,
        limit: int = 1000,
    ) -> list[ConfigDeltaEvent]:
        del app_id, tenant_id, since_cursor, limit
        return []

    async def get_entries_after_cursor(
        self,
        *,
        since_cursor: ConfigCursor,
        limit: int = 1000,
    ) -> list[ConfigDeltaEvent]:
        del since_cursor, limit
        return []

    async def get_visibility_lag_metrics(self) -> ChangelogVisibilityWatermark:
        return ChangelogVisibilityWatermark(
            safe_cursor=ConfigCursor.zero(),
            raw_cursor=ConfigCursor.zero(),
            lag_versions=0,
        )

    async def cleanup_old_entries(self, *, retention_days: int = 30) -> int:
        del retention_days
        return 0


async def test_watch_gateway_boots_without_web_cors_or_identity_env_vars_and_enters_lifespan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Proves ECS Fargate `config-watch-gateway` boots cleanly and enters its lifespan hook."""
    expected_token = "staging-watch-tok"  # noqa: S105 - Synthetic bearer token for unit test only
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("IDENTITY_ISSUER", raising=False)
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("ENABLED_APPS", "platform")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/global_db")
    monkeypatch.setenv("CONFIG_SYNC_INTERNAL_TOKEN", expected_token)

    fake_provider = _FakeDbProvider()
    fake_changelog = _FakeChangelogRepository()
    monkeypatch.setattr(watch_bootstrap.DatabaseProvider, "from_url", lambda *a, **k: fake_provider)
    monkeypatch.setattr(
        watch_bootstrap.ConfigSyncProvider,
        "create_changelog_repository",
        lambda *a, **k: fake_changelog,
    )

    settings = WatchGatewaySettings()
    assert settings.env == "staging"
    assert settings.enabled_apps == "platform"
    assert settings.config_sync_internal_token == expected_token
    assert PLATFORM_SHARED_CONFIG_TENANT_IDS == (PLATFORM_TENANT_ID,)

    app = create_watch_gateway_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://watch-gateway.internal",
        ) as client,
    ):
        health_resp = await client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok", "service": "config-watch-gateway"}

        unauth_resp = await client.get(
            "/api/v1/internal/identity/config/snapshot",
            params={"tenant_id": PLATFORM_TENANT_ID},
        )
        assert unauth_resp.status_code == 401

    assert fake_provider.closed is True


async def test_watch_gateway_fails_closed_503_when_token_empty_in_staging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("ENABLED_APPS", "platform")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/global_db")
    monkeypatch.setenv("CONFIG_SYNC_INTERNAL_TOKEN", "")

    app = create_watch_gateway_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://watch-gateway.internal",
    ) as client:
        resp = await client.get(
            "/api/v1/internal/identity/config/snapshot",
            params={"tenant_id": PLATFORM_TENANT_ID},
            headers={"Authorization": "Bearer anything"},
        )
        assert resp.status_code == 503


def test_build_config_catalog_providers_supports_wildcard_partial_and_rejects_unknown() -> None:
    fake_repo = _FakeChangelogRepository()

    none_installed = build_config_catalog_providers(
        session_factory=_fake_session_scope,
        changelog_repo=fake_repo,
        enabled_apps="*",
        provider_entry_points={},
    )
    assert [p.app_id for p in none_installed] == ["identity"]

    synthetic_ep = _SyntheticProviderEntryPoint(
        name="alpha",
        value="synthetic:provider_factory",
        group="soopa.config_catalog_providers",
    )
    wildcard_with_plugin = build_config_catalog_providers(
        session_factory=_fake_session_scope,
        changelog_repo=fake_repo,
        enabled_apps="*",
        provider_entry_points={"alpha": synthetic_ep},
    )
    assert [p.app_id for p in wildcard_with_plugin] == ["identity", "alpha"]

    with pytest.raises(ValueError, match="Unknown API module"):
        build_config_catalog_providers(
            session_factory=_fake_session_scope,
            changelog_repo=fake_repo,
            enabled_apps="unknown_app",
            provider_entry_points={"alpha": synthetic_ep},
        )


def test_build_config_catalog_providers_skips_http_only_apps_and_rejects_invalid_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_repo = _FakeChangelogRepository()
    synthetic_ep = _SyntheticProviderEntryPoint(
        name="alpha",
        value="synthetic:provider_factory",
        group="soopa.config_catalog_providers",
    )
    monkeypatch.setattr(
        watch_bootstrap,
        "discover_api_module_entry_points",
        lambda: {"http_only_app": object()},
    )
    monkeypatch.setattr(
        watch_bootstrap,
        "discover_config_catalog_provider_entry_points",
        lambda: {"alpha": synthetic_ep},
    )
    providers = build_config_catalog_providers(
        session_factory=_fake_session_scope,
        changelog_repo=fake_repo,
        enabled_apps="http_only_app,alpha",
    )
    assert [p.app_id for p in providers] == ["identity", "alpha"]

    class _BadProviderEntryPoint(importlib.metadata.EntryPoint):
        def load(self) -> object:
            return "not_a_factory"

    with pytest.raises(TypeError, match="does not satisfy ConfigCatalogProviderFactory"):
        build_config_catalog_providers(
            session_factory=_fake_session_scope,
            changelog_repo=fake_repo,
            enabled_apps="broken",
            provider_entry_points={
                "broken": _BadProviderEntryPoint(
                    name="broken",
                    value="synthetic:bad",
                    group="soopa.config_catalog_providers",
                )
            },
        )


def test_unified_api_main_does_not_dual_mount_config_sync_router() -> None:
    """Enforces zero dual-mount split-brain: watch_gateway.py is the sole owner of config-sync routes."""
    main_path = Path(__file__).resolve().parents[2] / "src" / "unified_api" / "main.py"
    source = main_path.read_text(encoding="utf-8")
    assert "create_config_sync_router" not in source
    assert "build_config_watch_stream_use_case" not in source
