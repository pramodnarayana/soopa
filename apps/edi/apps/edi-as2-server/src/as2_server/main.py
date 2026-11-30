"""Production-ready FastAPI application for the EDI AS2 Server."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from database.router import DatabaseRouter
from edi.adapters.outbound.database.tenant_resolver import SqlAlchemyTenantResolver
from edi.adapters.outbound.database.tenant_slug_resolver import SqlAlchemyTenantSlugResolver
from edi.adapters.outbound.security.smime_crypto_service import SmimeCryptoService
from edi.bootstrap.container import create_edi_dp_uow_factory
from fastapi import FastAPI
from observability import (
    ObservabilityProvider,
    OtelMetrics,
    OtelTracer,
    StructlogLogger,
)
from storage.provider import StorageProvider

from as2_server.settings import get_settings

from .adapters.inbound.http.routers import as2, ops


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    ObservabilityProvider.configure(
        tracer=OtelTracer(
            service_name=settings.otel.service_name,
            otlp_endpoint=settings.otel.exporter_otlp_endpoint,
        ),
        metrics=OtelMetrics(
            service_name=settings.otel.service_name,
            otlp_endpoint=settings.otel.exporter_otlp_endpoint,
        ),
        logger=StructlogLogger(name="edi", log_level=settings.log_level),
    )

    settings.secrets.validate_against_aws(settings.aws)
    s3_storage = StorageProvider.from_settings(settings.storage, aws_settings=settings.aws)
    app.state.s3_storage = s3_storage
    app.state.crypto_service = SmimeCryptoService()

    logger = ObservabilityProvider.logger(__name__)

    db_router = DatabaseRouter(
        global_db_url=settings.database.global_url,
        shard_overrides=settings.database.shard_overrides,
        pool_size=settings.database.pool_size,
        max_overflow=settings.database.max_overflow,
    )
    app.state.db_router = db_router
    app.state.tenant_resolver = SqlAlchemyTenantResolver(db_router=db_router)
    app.state.tenant_slug_resolver = SqlAlchemyTenantSlugResolver(db_router=db_router)
    logger.info("as2_server_db_router_initialized")

    logger.info(
        "as2_server_started",
        env=settings.env,
        as2_base_domain=settings.as2_base_domain,
    )
    yield
    logger.info("as2_server_stopped")
    if app.state.db_router is not None:
        await app.state.db_router.close_all()
        app.state.db_router = None


def create_as2_app() -> FastAPI:
    application = FastAPI(title="AS2 Server", version="1.0.0", lifespan=lifespan)
    application.state.s3_storage = None
    application.state.db_router = None
    application.state.tenant_resolver = None
    application.state.tenant_slug_resolver = None
    application.state.crypto_service = None
    application.state.dp_uow_factory_cls = create_edi_dp_uow_factory
    application.include_router(ops.router)
    application.include_router(as2.router)
    return application


app = create_as2_app()
