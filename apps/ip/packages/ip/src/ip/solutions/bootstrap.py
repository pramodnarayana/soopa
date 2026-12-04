"""Solution-layer IoC bootstrap wiring vertical domain plugins into the generic IP Engine."""

from __future__ import annotations

from collections.abc import Mapping

from database.provider import DatabaseProvider
from database.router import DatabaseRouterPort
from dependency_injector import errors as di_errors
from dependency_injector import providers
from fastapi import FastAPI
from orchestration.domain.handler import HandlerExecutionScope
from pubsub.ports.message_consumer_port import MessageConsumerPort
from seedwork.domain.types import JsonDict
from shttp import HttpRequestAuthenticator
from sqlalchemy.ext.asyncio import AsyncSession

from ip.engine.adapters.outbound.connectors.catalog_registry import ConnectorCatalogRegistry
from ip.engine.adapters.outbound.database.data_plane.uow import (
    SqlAlchemyIpDataPlaneUnitOfWork,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.bootstrap.api_provider import IpApiProvider
from ip.engine.bootstrap.container import (
    Container,
    DomainRepositoryFactory,
    create_empty_workflow_definition_registry,
    create_engine_catalog_registry,
    create_ip_data_plane_uow,
    create_ip_runtime_handler_ports_factory,
)
from ip.engine.bootstrap.workers.ip_delivery_worker import IpDeliveryWorkerModule
from ip.engine.bootstrap.workers.ip_orchestrator_worker import IpOrchestratorWorkerModule
from ip.engine.domain.normalization.registries import (
    CanonicalReaderRegistry,
    CanonicalWriterRegistry,
)
from ip.engine.ports.outbound.auth_resolver_port import AuthStrategyResolverPort
from ip.engine.ports.outbound.canonical_reader_port import CanonicalReaderPort
from ip.engine.ports.outbound.canonical_writer_port import CanonicalWriterPort
from ip.engine.ports.outbound.handler_ports import HandlerPorts, HandlerPortsFactory
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkPort
from ip.engine.settings import IpEngineSettings
from ip.solutions.connectors.registry_loader import register_solution_connectors
from ip.solutions.connectors.sandbox.universal.ports import (
    SimulatorApiProviderPort,
    SimulatorEntityReaderPort,
    SimulatorUnitOfWorkPort,
)
from ip.solutions.connectors.sandbox.universal.repository import (
    SqlAlchemySimulatorRepository,
    SqlAlchemySimulatorUnitOfWork,
)
from ip.solutions.connectors.sandbox.universal.router import (
    router as universal_simulator_router,
)
from ip.solutions.connectors.sandbox.universal.session_reader import (
    SessionScopedSimulatorEntityReader,
)
from ip.solutions.domains.energy.ports import (
    ENERGY_DOMAIN_REPOSITORY_KEY,
    EnergyDomainRepositoryPort,
)
from ip.solutions.domains.energy.readers import create_default_canonical_reader_registry
from ip.solutions.domains.energy.repository import SqlAlchemyEnergyDomainRepository
from ip.solutions.domains.energy.router import (
    router as energy_meter_readings_router,
)
from ip.solutions.domains.energy.writers import create_default_canonical_writer_registry
from ip.solutions.domains.tms.ports import TMS_DOMAIN_REPOSITORY_KEY
from ip.solutions.domains.tms.repository import SqlAlchemyTmsDomainRepository
from ip.solutions.registry_loader import (
    create_solution_handler_registry,
    register_default_stitches,
)
from ip.solutions.transformers.registry_loader import create_default_transformer_registry

SOLUTION_DOMAIN_REPOSITORY_FACTORIES: Mapping[str, DomainRepositoryFactory] = {
    ENERGY_DOMAIN_REPOSITORY_KEY.name: SqlAlchemyEnergyDomainRepository,
    TMS_DOMAIN_REPOSITORY_KEY.name: SqlAlchemyTmsDomainRepository,
}


class SolutionSimulatorApiProvider(SimulatorApiProviderPort[AsyncSession]):
    """Composition-root factory wiring SQLAlchemy Simulator UoW and Repository adapters."""

    def create_uow(self, global_session: AsyncSession) -> SimulatorUnitOfWorkPort:
        return SqlAlchemySimulatorUnitOfWork(
            global_session,
            entities=SqlAlchemySimulatorRepository(global_session),
        )

    def get_entity_reader(self, global_session: AsyncSession) -> SimulatorEntityReaderPort:
        return SqlAlchemySimulatorRepository(global_session)


class SolutionDatabaseRuntime:
    """Instance-scoped runtime bridge resolving `DatabaseRouterPort` or `DatabaseProvider` from a host FastAPI app."""

    def __init__(self, app: FastAPI | None = None) -> None:
        self._app = app

    def bind_app(self, app: FastAPI) -> None:
        self._app = app

    def get_db_router(self) -> DatabaseRouterPort | None:
        if self._app is None:
            return None
        try:
            router: DatabaseRouterPort | None = self._app.state.db_router
        except AttributeError:
            return None
        return router

    def get_db_provider(self) -> DatabaseProvider | None:
        if self._app is None:
            return None
        try:
            provider: DatabaseProvider | None = self._app.state.db_provider
        except AttributeError:
            return None
        return provider


def _resolve_container_db_router(container: Container) -> DatabaseRouterPort | None:
    try:
        return container.db_router()
    except di_errors.Error:
        return None


def resolve_energy_domain_repo(
    uow: IpDataPlaneUnitOfWorkPort,
) -> EnergyDomainRepositoryPort | None:
    """Resolves EnergyDomainRepositoryPort from IpDataPlaneUnitOfWorkPort without downcasting."""
    return uow.resolve_domain_repository(ENERGY_DOMAIN_REPOSITORY_KEY)


def create_solution_catalog_registry(
    allow_private_ips: bool = False,
    *,
    auth_resolver: AuthStrategyResolverPort[HttpRequestAuthenticator] | None = None,
    entity_reader: SimulatorEntityReaderPort | None = None,
) -> ConnectorCatalogRegistry:
    """Composes the pure engine protocol catalog registry with built-in solution connectors."""
    registry = create_engine_catalog_registry(
        allow_private_ips=allow_private_ips,
        auth_resolver=auth_resolver,
    )
    register_solution_connectors(registry, entity_reader=entity_reader)
    return registry


def create_solution_stitch_catalog() -> InMemoryStitchCatalogRegistry:
    """Creates an InMemoryStitchCatalogRegistry populated with built-in vertical stitches."""
    registry = InMemoryStitchCatalogRegistry()
    register_default_stitches(registry)
    return registry


def create_solution_canonical_writer_registry() -> CanonicalWriterRegistry[CanonicalWriterPort]:
    """Creates a CanonicalWriterRegistry populated with built-in vertical domain writers."""
    return create_default_canonical_writer_registry(repo_factory=resolve_energy_domain_repo)


def create_solution_canonical_reader_registry() -> CanonicalReaderRegistry[CanonicalReaderPort]:
    """Creates a CanonicalReaderRegistry populated with built-in vertical domain readers."""
    return create_default_canonical_reader_registry()


def create_solution_data_plane_uow(
    tenant_session: AsyncSession,
    storage: TieredStoragePort | None = None,
) -> SqlAlchemyIpDataPlaneUnitOfWork:
    """Creates a Data Plane UoW pre-configured with registered solution domain repositories."""
    return create_ip_data_plane_uow(
        tenant_session,
        storage=storage,
        domain_repository_factories=SOLUTION_DOMAIN_REPOSITORY_FACTORIES,
        reader_registry=create_solution_canonical_reader_registry(),
    )


def configure_solution_container(container: Container) -> Container:
    """Injects built-in SaaS connectors, vertical domains, transformers, and stitches into `Container`."""
    entity_reader = SessionScopedSimulatorEntityReader(
        reader_factory=SqlAlchemySimulatorRepository,
        db_router_getter=lambda: _resolve_container_db_router(container),
    )
    container.domain_repository_factories.override(
        providers.Object(SOLUTION_DOMAIN_REPOSITORY_FACTORIES)
    )
    container.catalog_registry.override(
        providers.Singleton(
            create_solution_catalog_registry,
            allow_private_ips=container.config.allow_private_ips.as_(bool),
            auth_resolver=container.auth_resolver,
            entity_reader=providers.Object(entity_reader),
        )
    )
    container.transformer_registry.override(
        providers.Singleton(create_default_transformer_registry)
    )
    container.writer_registry.override(
        providers.Singleton(create_solution_canonical_writer_registry)
    )
    container.reader_registry.override(
        providers.Singleton(create_solution_canonical_reader_registry)
    )
    wf_def_registry = create_empty_workflow_definition_registry()
    cached_runtime_factory: HandlerPortsFactory | None = None

    def _lazy_runtime_ports_factory(
        scope: HandlerExecutionScope, payload: JsonDict
    ) -> HandlerPorts:
        nonlocal cached_runtime_factory
        if cached_runtime_factory is None:
            cached_runtime_factory = create_ip_runtime_handler_ports_factory(
                db_router=container.db_router(),
                dp_uow_provider=container.dp_uow_provider(),
                definition_registry=wf_def_registry,
                cipher=container.cipher(),
                payload_storage=container.payload_storage(),
                runtime_config_registry=container.runtime_config_registry(),
                auth_resolver=container.auth_resolver(),
                token_refresh_lock=container.token_refresh_lock(),
                token_refresher=container.oauth2_token_refresher(),
                allow_private_ips=bool(container.config.allow_private_ips()),
            )
        return cached_runtime_factory(scope, payload)

    solution_handler_registry = create_solution_handler_registry(
        definition_registry=wf_def_registry,
        ports_factory=_lazy_runtime_ports_factory,
    )

    container.stitch_catalog.override(providers.Singleton(create_solution_stitch_catalog))
    container.workflow_definition_registry.override(providers.Object(wf_def_registry))
    container.job_handler_registry.override(providers.Object(solution_handler_registry))
    return container


def create_solution_api_provider(
    runtime: SolutionDatabaseRuntime | None = None,
) -> IpApiProvider:
    """Creates an IpApiProvider wired with all built-in vertical solution registries."""
    entity_reader = (
        SessionScopedSimulatorEntityReader(
            reader_factory=SqlAlchemySimulatorRepository,
            db_router_getter=runtime.get_db_router,
            db_provider_getter=runtime.get_db_provider,
        )
        if runtime is not None
        else None
    )
    wf_def_registry = create_empty_workflow_definition_registry()
    solution_handler_registry = create_solution_handler_registry(
        definition_registry=wf_def_registry,
    )
    return IpApiProvider(
        catalog_registry_factory=lambda allow_private_ips: create_solution_catalog_registry(
            allow_private_ips=allow_private_ips,
            entity_reader=entity_reader,
        ),
        transformer_registry_factory=create_default_transformer_registry,
        reader_registry_factory=create_solution_canonical_reader_registry,
        stitch_catalog_factory=create_solution_stitch_catalog,
        workflow_definition_registry_factory=lambda: wf_def_registry,
        handler_registry_factory=lambda: solution_handler_registry,
        domain_repository_factories=SOLUTION_DOMAIN_REPOSITORY_FACTORIES,
    )


def register_solution_routes(app: FastAPI) -> None:
    """Registers solution-layer DI providers and HTTP routers onto `app`."""
    app.state.ip_simulator_provider = SolutionSimulatorApiProvider()
    app.include_router(universal_simulator_router)
    app.include_router(energy_meter_readings_router)


class IpSolutionOrchestratorWorkerModule(IpOrchestratorWorkerModule):
    """LaunchableWorker composition root for `ip-orchestrator-worker` wired with vertical solutions."""

    def __init__(
        self,
        settings: IpEngineSettings | None = None,
        *,
        db_router: DatabaseRouterPort | None = None,
        realtime_consumer: MessageConsumerPort | None = None,
        bulk_consumer: MessageConsumerPort | None = None,
    ) -> None:
        super().__init__(
            settings,
            db_router=db_router,
            realtime_consumer=realtime_consumer,
            bulk_consumer=bulk_consumer,
            container_configurator=configure_solution_container,
        )


class IpSolutionDeliveryWorkerModule(IpDeliveryWorkerModule):
    """LaunchableWorker composition root for `ip-delivery-worker` wired with vertical solutions."""

    def __init__(
        self,
        settings: IpEngineSettings | None = None,
        *,
        db_router: DatabaseRouterPort | None = None,
        realtime_consumer: MessageConsumerPort | None = None,
        bulk_consumer: MessageConsumerPort | None = None,
    ) -> None:
        super().__init__(
            settings,
            db_router=db_router,
            realtime_consumer=realtime_consumer,
            bulk_consumer=bulk_consumer,
            container_configurator=configure_solution_container,
        )


__all__ = [
    "SOLUTION_DOMAIN_REPOSITORY_FACTORIES",
    "IpSolutionDeliveryWorkerModule",
    "IpSolutionOrchestratorWorkerModule",
    "SolutionDatabaseRuntime",
    "SolutionSimulatorApiProvider",
    "configure_solution_container",
    "create_solution_api_provider",
    "create_solution_canonical_reader_registry",
    "create_solution_canonical_writer_registry",
    "create_solution_catalog_registry",
    "create_solution_data_plane_uow",
    "create_solution_stitch_catalog",
    "register_solution_routes",
    "resolve_energy_domain_repo",
]
