"""
Unified API Shell — Composition Root.

This is the single public HTTP entrypoint for the Soopa Modular Monolith.
It wires together Core Platform capabilities (`ucp`, `identity`, `notification`)
and dynamically loads enabled bounded-context `LaunchableApiModule` plugins
discovered via `soopa.api_modules` entry points and `ENABLED_APPS`.
"""

from __future__ import annotations

import collections.abc
import contextlib

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from identity.adapters.outbound.database.api_token_repository import SqlAlchemyApiTokenRepository
from identity.adapters.outbound.database.authz_directory_repository import (
    SqlAlchemyAuthzDirectoryRepository,
)
from identity.adapters.outbound.database.external_identity_repository import (
    SqlAlchemyExternalIdentityRepository,
)
from identity.adapters.outbound.database.role_repository import SqlAlchemyRoleRepository
from identity.adapters.outbound.database.user_repository import SqlAlchemyUserRepository
from seedwork.infra.api import LaunchableApiModule, TenantExemptPrefixContributor
from ucp.adapters.outbound.database.tenant_repository import SqlAlchemyTenantRepository
from ucp.application.use_cases.authenticators.api_key_strategy import ApiKeyStrategy
from ucp.application.use_cases.authenticators.jwt_strategy import JwtStrategy
from ucp.bootstrap.container import Container as UcpContainer

from unified_api.adapters.inbound.http.identity.routers import (
    auth_router,
    tokens_router,
)
from unified_api.adapters.inbound.http.middleware.authentication import _PUBLIC_PATHS
from unified_api.adapters.inbound.http.middleware.tenant_context import _TENANT_EXEMPT_PATHS
from unified_api.adapters.inbound.http.notifications.routers.in_app_notifications_router import (
    router as in_app_notifications_router,
)
from unified_api.adapters.inbound.http.notifications.routers.notification_preferences_router import (
    router as notification_preferences_router,
)
from unified_api.adapters.inbound.http.notifications.routers.notification_templates_router import (
    router as notification_templates_router,
)
from unified_api.adapters.inbound.http.notifications.routers.notification_user_preferences_router import (
    router as notification_user_preferences_router,
)
from unified_api.adapters.inbound.http.ucp.routers import (
    apps_router,
    tenants_router,
    users_router,
    webhooks_router,
)
from unified_api.bootstrap.exceptions import setup_shell_exception_handlers
from unified_api.bootstrap.identity_authz import create_identity_authz_runtime
from unified_api.bootstrap.lifespan import shell_lifespan
from unified_api.bootstrap.middleware import AuthenticationMiddleware, TenantContextMiddleware
from unified_api.bootstrap.observability import setup_observability
from unified_api.registry import load_enabled_api_modules
from unified_api.settings import get_settings


def _collect_module_tenant_exempt_prefixes(
    api_modules: list[LaunchableApiModule],
) -> tuple[str, ...]:
    prefixes: list[str] = []
    for module in api_modules:
        if isinstance(module, TenantExemptPrefixContributor):
            prefixes.extend(module.tenant_exempt_prefixes)
    return tuple(prefixes)


def create_app(enabled_apps: str | None = None) -> FastAPI:
    """Creates and configures the Unified API Shell application."""
    settings = get_settings()
    resolved_enabled_apps = enabled_apps if enabled_apps is not None else settings.enabled_apps
    api_modules = load_enabled_api_modules(resolved_enabled_apps)
    module_exempt_prefixes = _collect_module_tenant_exempt_prefixes(api_modules)

    shell = FastAPI(
        title="Unified Platform API (Host)",
        description="The centralized composition root for the modular monolith.",
        version="1.0.0",
        lifespan=shell_lifespan,
    )
    shell.state.settings = settings
    shell.state.db_provider = None
    shell.state.db_router = None
    shell.state.ucp_container = None
    shell.state.api_modules = api_modules
    identity_authz = create_identity_authz_runtime(settings.identity)
    shell.state.identity_authz = identity_authz
    setup_observability(shell)

    # Layer 3 — Tenant Context Resolution
    shell.add_middleware(
        TenantContextMiddleware,
        public_paths=_PUBLIC_PATHS,
        tenant_exempt_paths=_TENANT_EXEMPT_PATHS,
        tenant_exempt_prefixes=module_exempt_prefixes,
    )

    # Layer 2 — Perimeter Authentication
    @contextlib.asynccontextmanager
    async def api_token_repo_factory() -> collections.abc.AsyncIterator[
        SqlAlchemyApiTokenRepository
    ]:
        async with shell.state.db_provider.session() as session, session.begin():
            yield SqlAlchemyApiTokenRepository(session)

    @contextlib.asynccontextmanager
    async def tenant_repo_factory() -> collections.abc.AsyncIterator[SqlAlchemyTenantRepository]:
        async with shell.state.db_provider.session() as session:
            yield SqlAlchemyTenantRepository(session)

    @contextlib.asynccontextmanager
    async def user_repo_factory() -> collections.abc.AsyncIterator[SqlAlchemyUserRepository]:
        async with shell.state.db_provider.session() as session:
            yield SqlAlchemyUserRepository(session)

    @contextlib.asynccontextmanager
    async def role_repo_factory() -> collections.abc.AsyncIterator[SqlAlchemyRoleRepository]:
        async with shell.state.db_provider.session() as session:
            yield SqlAlchemyRoleRepository(session)

    @contextlib.asynccontextmanager
    async def external_identity_repo_factory() -> collections.abc.AsyncIterator[
        SqlAlchemyExternalIdentityRepository
    ]:
        async with shell.state.db_provider.session() as session:
            yield SqlAlchemyExternalIdentityRepository(session)

    @contextlib.asynccontextmanager
    async def authz_directory_repo_factory() -> collections.abc.AsyncIterator[
        SqlAlchemyAuthzDirectoryRepository
    ]:
        async with shell.state.db_provider.session() as session:
            yield SqlAlchemyAuthzDirectoryRepository(session)

    shell.add_middleware(
        AuthenticationMiddleware,
        strategies=[
            ApiKeyStrategy(token_repo_factory=api_token_repo_factory),
            JwtStrategy(
                tenant_repo_factory=tenant_repo_factory,
                user_repo_factory=user_repo_factory,
                role_repo_factory=role_repo_factory,
                token_verifier=identity_authz.token_verifier,
                external_identity_repo_factory=external_identity_repo_factory,
                authz_directory_repo_factory=authz_directory_repo_factory,
                principal_cache=identity_authz.principal_cache,
                global_catalog=identity_authz.global_catalog,
            ),
        ],
        public_paths=_PUBLIC_PATHS,
    )

    # Layer 1 — CORS (outermost, handles all browser preflight requests)
    shell.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Layer 4 — Shell-level Exception Handlers (covers all domains)
    setup_shell_exception_handlers(shell)

    # Core Platform Routers (UCP, Identity, Notification)
    shell.include_router(auth_router.router, prefix="/api/v1")
    shell.include_router(tenants_router.router, prefix="/api/v1")
    shell.include_router(users_router.router, prefix="/api/v1")
    shell.include_router(apps_router.router, prefix="/api/v1")
    shell.include_router(tokens_router.router, prefix="/api/v1/tenants/{tenant_id}/tokens")
    shell.include_router(webhooks_router.router)
    shell.include_router(in_app_notifications_router)
    shell.include_router(notification_preferences_router)
    shell.include_router(notification_templates_router)
    shell.include_router(notification_user_preferences_router)

    ucp_container = UcpContainer()
    shell.state.ucp_container = ucp_container

    # Health Check (registered BEFORE bounded-context mounts)
    @shell.get("/health", tags=["System"])
    def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "architecture": "modular_monolith",
            "enabled_apps": ",".join(m.name for m in shell.state.api_modules),
        }

    # Dynamically mount enabled bounded-context API modules
    for module in api_modules:
        module.register_routes(shell)

    return shell


app = create_app()
