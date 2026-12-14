from __future__ import annotations

from collections.abc import Callable

import structlog
from database.router import DatabaseRouterPort
from dependency_injector import providers
from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import JSONResponse
from secret_store import PlatformSecretStoreSettings
from seedwork.infra.config import load_settings_safely
from storage import PlatformStorageSettings

from edi.adapters.inbound.http.routers import (
    as2_connections,
    as2_settings,
    edi_envelopes,
    edi_json,
    edi_tools,
    inbound_routes,
    local_as2_profiles,
    outbound_routes,
    partner_accounts,
    sftp_connections,
    trading_partners,
    transactions,
)
from edi.adapters.inbound.http.routers.tenant import dashboard
from edi.bootstrap.container import Container
from edi.bootstrap.lifespan import shutdown, startup
from edi.config.models import EdiApiSettings, EdiAwsSettings
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.exceptions import OrchestrationError, VaultError

logger = structlog.get_logger(__name__)


def _register_edi_domain_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(OrchestrationError)
    async def orchestration_exception_handler(
        request: Request, exc: OrchestrationError
    ) -> JSONResponse:
        logger.error(
            "orchestration_error",
            request_url_path=request.url.path,
            exc=str(exc),
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )

    @app.exception_handler(VaultError)
    async def vault_exception_handler(request: Request, exc: VaultError) -> JSONResponse:
        logger.error(
            "vault_error",
            request_url_path=request.url.path,
            exc=str(exc),
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )


def _include_edi_routers(app: FastAPI) -> None:
    """Registers all EDI self-service & operational API routers on `app`."""
    app.include_router(local_as2_profiles.router)
    app.include_router(trading_partners.router)
    app.include_router(partner_accounts.router)
    app.include_router(as2_connections.router)
    app.include_router(sftp_connections.router)
    app.include_router(as2_settings.router)
    app.include_router(inbound_routes.router)
    app.include_router(outbound_routes.router)
    app.include_router(edi_envelopes.router)
    app.include_router(edi_tools.router)
    app.include_router(edi_json.router)
    app.include_router(transactions.router)
    app.include_router(dashboard.router)


def _build_edi_container() -> Container:
    """Assembles and configures the EDI Declarative IoC Container for HTTP serving."""
    edi_api_settings = load_settings_safely(EdiApiSettings)
    storage_settings = load_settings_safely(PlatformStorageSettings)
    secrets_settings = load_settings_safely(PlatformSecretStoreSettings)
    aws_settings = load_settings_safely(EdiAwsSettings)

    secrets_settings.validate_against_aws(aws_settings)
    storage_settings.validate_against_aws(aws_settings)

    container = Container()
    container.config.allow_private_ips.from_value(edi_api_settings.allow_private_ips)
    container.config.storage.from_pydantic(storage_settings)
    container.config.secrets.from_pydantic(secrets_settings)
    container.config.aws.from_pydantic(aws_settings)
    container.config.aws.resolved_region.from_value(aws_settings.resolved_region)
    container.config.aws.endpoint_url.from_value(aws_settings.endpoint_url)

    container.api_settings.override(providers.Object(edi_api_settings))
    container.secrets_settings.override(providers.Object(secrets_settings))
    container.storage_settings.override(providers.Object(storage_settings))
    container.aws_settings.override(providers.Object(aws_settings))
    return container


class EdiApiModule:
    """Self-contained API module for the EDI bounded context."""

    def __init__(
        self,
        *,
        container_configurator: Callable[[Container], object] | None = None,
    ) -> None:
        self._container_configurator = container_configurator

    @property
    def name(self) -> str:
        return EDI_CONFIG_APP_ID

    def register_routes(self, app: FastAPI) -> None:
        """Registers EDI HTTP routers and exception handlers directly on the host shell."""
        _register_edi_domain_exception_handlers(app)
        _include_edi_routers(app)

        app.state.edi_owns_db_router = False
        app.state.edi_tenant_resolver = None
        app.state.edi_tenant_slug_resolver = None
        app.state.edi_container = None
        app.state.edi_settings = None
        logger.info("edi_api_module_routes_registered")

    async def startup(self, app: FastAPI, db_router: DatabaseRouterPort) -> None:
        """Initializes EDI IoC container, settings, and tenant resolvers using host DatabaseRouter."""
        container = _build_edi_container()
        if self._container_configurator is not None:
            self._container_configurator(container)
        app.state.edi_container = container
        app.state.edi_settings = container.api_settings()
        await startup(app, db_router=db_router)

    async def shutdown(self, app: FastAPI) -> None:
        """Gracefully shuts down EDI module resources on application shutdown."""
        await shutdown(app)


__all__ = ["EdiApiModule"]
