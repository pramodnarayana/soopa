"""Unit tests for app-agnostic entry-point discovery and Shell middleware integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from identity.domain.identity_context import IdentityContext
from starlette.routing import Mount, Route

import unified_api.registry as shell_registry
from unified_api.adapters.inbound.http.middleware.tenant_context import TenantContextMiddleware
from unified_api.main import _collect_module_tenant_exempt_prefixes, create_app
from unified_api.registry import (
    ApiModuleEntryPointPort,
    get_api_module_instance,
    load_enabled_api_modules,
    parse_enabled_app_names,
)

if TYPE_CHECKING:
    from database.router import DatabaseRouterPort


class _DummyAlphaModule:
    @property
    def name(self) -> str:
        return "app_alpha"

    @property
    def tenant_exempt_prefixes(self) -> tuple[str, ...]:
        return ("/api/v1/alpha-tools/",)

    def register_routes(self, app: FastAPI) -> None:
        @app.get("/api/v1/alpha-tools/ping")
        async def alpha_ping() -> dict[str, str]:
            return {"status": "ok"}

    async def startup(self, app: FastAPI, db_router: DatabaseRouterPort) -> None:
        del app, db_router

    async def shutdown(self, app: FastAPI) -> None:
        del app


class _DummyBetaModule:
    @property
    def name(self) -> str:
        return "app_beta"

    def register_routes(self, app: FastAPI) -> None:
        @app.get("/api/v1/tenants/{tenant_id}/beta/items")
        async def list_beta(tenant_id: str) -> dict[str, str]:
            return {"tenant_id": tenant_id}

        @app.get("/api/v1/beta/unscoped")
        async def beta_unscoped() -> dict[str, str]:
            return {"status": "ok"}

    async def startup(self, app: FastAPI, db_router: DatabaseRouterPort) -> None:
        del app, db_router

    async def shutdown(self, app: FastAPI) -> None:
        del app


class _SyntheticEntryPoint:
    def __init__(self, *, ep_name: str, target: type[object]) -> None:
        self._name = ep_name
        self._target = target

    @property
    def name(self) -> str:
        return self._name

    @property
    def value(self) -> str:
        return f"synthetic:{self._target.__name__}"

    def load(self) -> type[object]:
        return self._target


def test_parse_enabled_app_names_validates_against_discovered_plugins() -> None:
    available = ("app_beta", "app_alpha")
    assert parse_enabled_app_names("app_beta,app_alpha", available_apps=available) == (
        "app_alpha",
        "app_beta",
    )
    assert parse_enabled_app_names("*", available_apps=available) == ("app_alpha", "app_beta")
    assert parse_enabled_app_names("all", available_apps=available) == ("app_alpha", "app_beta")
    assert parse_enabled_app_names("*", available_apps=()) == ()
    assert parse_enabled_app_names("platform,app_alpha", available_apps=available) == ("app_alpha",)
    assert parse_enabled_app_names("", available_apps=available) == ()
    assert parse_enabled_app_names("platform", available_apps=available) == ()

    with pytest.raises(ValueError, match="Unknown API module"):
        parse_enabled_app_names("app_alpha,unknown_app", available_apps=available)

    with pytest.raises(ValueError, match="Unknown API module"):
        parse_enabled_app_names("*,unknown_app", available_apps=available)


def test_load_enabled_api_modules_discovers_synthetic_entry_points() -> None:
    entry_points: dict[str, ApiModuleEntryPointPort] = {
        "app_alpha": _SyntheticEntryPoint(ep_name="app_alpha", target=_DummyAlphaModule),
        "app_beta": _SyntheticEntryPoint(ep_name="app_beta", target=_DummyBetaModule),
    }

    modules = load_enabled_api_modules("app_beta,app_alpha", entry_points=entry_points)
    assert [m.name for m in modules] == ["app_alpha", "app_beta"]

    with pytest.raises(ValueError, match="Unknown API module"):
        get_api_module_instance("unknown_app", entry_points=entry_points)


def test_create_app_supports_isolated_zero_plugin_and_synthetic_plugin_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shell_registry, "discover_api_module_entry_points", dict)
    empty_wildcard_app = create_app(enabled_apps="*")
    assert empty_wildcard_app.state.api_modules == []
    assert [r for r in empty_wildcard_app.routes if isinstance(r, Mount) and r.path == ""] == []

    synthetic_catalog: dict[str, ApiModuleEntryPointPort] = {
        "app_alpha": _SyntheticEntryPoint(ep_name="app_alpha", target=_DummyAlphaModule),
        "app_beta": _SyntheticEntryPoint(ep_name="app_beta", target=_DummyBetaModule),
    }
    monkeypatch.setattr(
        shell_registry, "discover_api_module_entry_points", lambda: synthetic_catalog
    )

    platform_only = create_app(enabled_apps="platform")
    assert platform_only.state.api_modules == []

    alpha_only = create_app(enabled_apps="app_alpha")
    assert [m.name for m in alpha_only.state.api_modules] == ["app_alpha"]
    alpha_paths = {r.path for r in alpha_only.routes if isinstance(r, Route)}
    assert "/health" in alpha_paths
    assert "/api/v1/tenants" in alpha_paths
    assert "/api/v1/alpha-tools/ping" in alpha_paths
    assert "/api/v1/tenants/{tenant_id}/beta/items" not in alpha_paths

    all_apps = create_app(enabled_apps="*")
    assert [m.name for m in all_apps.state.api_modules] == ["app_alpha", "app_beta"]
    all_paths = {r.path for r in all_apps.routes if isinstance(r, Route)}
    assert "/api/v1/alpha-tools/ping" in all_paths
    assert "/api/v1/tenants/{tenant_id}/beta/items" in all_paths


def test_shell_tenant_context_middleware_honors_contributor_exempt_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    synthetic_catalog: dict[str, ApiModuleEntryPointPort] = {
        "app_alpha": _SyntheticEntryPoint(ep_name="app_alpha", target=_DummyAlphaModule),
        "app_beta": _SyntheticEntryPoint(ep_name="app_beta", target=_DummyBetaModule),
    }
    monkeypatch.setattr(
        shell_registry, "discover_api_module_entry_points", lambda: synthetic_catalog
    )

    shell_app = create_app(enabled_apps="app_alpha,app_beta")
    tenant_mw = next(mw for mw in shell_app.user_middleware if mw.cls is TenantContextMiddleware)
    assert tenant_mw.kwargs["tenant_exempt_prefixes"] == ("/api/v1/alpha-tools/",)

    modules = load_enabled_api_modules("app_alpha,app_beta", entry_points=synthetic_catalog)
    exempt_prefixes = _collect_module_tenant_exempt_prefixes(modules)

    test_app = FastAPI()
    for mod in modules:
        mod.register_routes(test_app)

    test_app.add_middleware(
        TenantContextMiddleware,
        public_paths=frozenset(),
        tenant_exempt_prefixes=exempt_prefixes,
    )

    caller_without_tenant = IdentityContext(
        subject="usr_no_tenant",
        tenant_id=None,
        organization_id=None,
        authorized_tenants=set(),
        claims={},
    )

    @test_app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = caller_without_tenant
        return await call_next(request)

    client = TestClient(test_app)
    res = client.get("/api/v1/alpha-tools/ping")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

    non_exempt_res = client.get("/api/v1/beta/unscoped")
    assert non_exempt_res.status_code == 400
