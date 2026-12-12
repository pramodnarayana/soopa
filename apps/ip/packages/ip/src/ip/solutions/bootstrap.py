"""Solution-layer IoC bootstrap wiring vertical domain plugins into the generic IP Engine."""

from __future__ import annotations

from collections.abc import Mapping

from database.provider import DatabaseProvider
from database.router import DatabaseRouterPort
from dependency_injector import errors as di_errors
from dependency_injector import providers
from fastapi import FastAPI
from pubsub.ports.message_consumer_port import MessageConsumerPort
from shttp import HttpRequestAuthenticator
from sqlalchemy.ext.asyncio import AsyncSession

from ip.engine.adapters.outbound.connectors.catalog_registry import ConnectorCatalogRegistry
from ip.engine.adapters.outbound.database.data_plane.uow import (
    SqlAlchemyIpDataPlaneUnitOfWork,
)
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    ManagedHandlerPortsFactory,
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
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkPort
from ip.engine.settings import IpEngineSettings
from ip.solutions.connectors.registry_loader import register_solution_connectors
from ip.solutions.connectors.sandbox.universal.ports import (
    SimulatorApiProviderPort,
    SimulatorEntityReaderPort,
    SimulatorUnitOfWorkPort,
)
from ip.solutions.connectors.sandbox.universal.presets import (
    SimulatorCanonicalPresetDTO,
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
from ip.solutions.domains.energy.canonical import EnergyEntityType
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
from ip.solutions.domains.tms.canonical import TmsEntityType
from ip.solutions.domains.tms.ports import TMS_DOMAIN_REPOSITORY_KEY, TmsDomainRepositoryPort
from ip.solutions.domains.tms.readers import register_tms_canonical_readers
from ip.solutions.domains.tms.repository import SqlAlchemyTmsDomainRepository
from ip.solutions.domains.tms.writers import register_tms_canonical_writers
from ip.solutions.registry_loader import (
    create_solution_registries,
)
from ip.solutions.transformers.registry_loader import create_default_normalizer_registry

SOLUTION_DOMAIN_REPOSITORY_FACTORIES: Mapping[str, DomainRepositoryFactory] = {
    ENERGY_DOMAIN_REPOSITORY_KEY.name: SqlAlchemyEnergyDomainRepository,
    TMS_DOMAIN_REPOSITORY_KEY.name: SqlAlchemyTmsDomainRepository,
}


SOLUTION_SIMULATOR_CANONICAL_PRESETS: tuple[SimulatorCanonicalPresetDTO, ...] = (
    SimulatorCanonicalPresetDTO(
        canonical_type=EnergyEntityType.MDM_METER_READING.value,
        display_name="MDM Meter Readings (Landis+Gyr / AMI)",
        domain="energy",
        table_name="mdm_meter_readings",
        stream_name="meter_readings",
        primary_key="reading_id",
        cursor_field="reading_timestamp",
        description=(
            "Interval smart-meter kWh consumption & voltage readings normalized into "
            "public.mdm_meter_readings."
        ),
        sample_payload={
            "reading_id": "LG-RD-1001",
            "meter_serial_number": "MTR-LG-9001",
            "service_point_id": "SP-1001",
            "reading_timestamp": "2026-12-05T10:00:00Z",
            "interval_minutes": 15,
            "kwh_delivered": 14.75,
            "kwh_received": 0.0,
            "voltage_avg": 240.2,
            "quality_flag": "VALIDATED",
        },
    ),
    SimulatorCanonicalPresetDTO(
        canonical_type=EnergyEntityType.MDM_SERVICE_POINT.value,
        display_name="MDM Service Points (Utility Premise / Meter)",
        domain="energy",
        table_name="mdm_service_points",
        stream_name="service_points",
        primary_key="service_point_id",
        cursor_field="updated_at",
        description=(
            "Master utility service point & meter installation metadata normalized into "
            "public.mdm_service_points."
        ),
        sample_payload={
            "service_point_id": "SP-1001",
            "meter_serial_number": "MTR-LG-9001",
            "customer_external_id": "CUST-5001",
            "service_address": "100 Grid Way, Austin, TX 78701",
            "grid_region": "ERCOT-SOUTH",
            "status": "ACTIVE",
            "updated_at": "2026-12-05T10:00:00Z",
        },
    ),
    SimulatorCanonicalPresetDTO(
        canonical_type=EnergyEntityType.MDM_BILLING_READING.value,
        display_name="MDM Billing Readings (SAP IS-U Target)",
        domain="energy",
        table_name="mdm_billing_readings",
        stream_name="billing_readings",
        primary_key="reading_id",
        cursor_field="reading_timestamp",
        description=(
            "Utility billing determinant meter readings for SAP IS-U normalized into "
            "public.mdm_billing_readings."
        ),
        sample_payload={
            "reading_id": "SAP-BR-2001",
            "meter_serial_number": "MTR-LG-9001",
            "service_point_id": "SP-1001",
            "reading_timestamp": "2026-12-05T10:00:00Z",
            "kwh_delivered": 14.75,
            "quality_flag": "VALIDATED",
        },
    ),
    SimulatorCanonicalPresetDTO(
        canonical_type=TmsEntityType.TMS_LOAD.value,
        display_name="TMS Loads (Freight Shipment)",
        domain="tms",
        table_name="tms_loads",
        stream_name="loads",
        primary_key="load_id",
        cursor_field="updated_at",
        description="Freight load and shipment records normalized into public.tms_loads.",
        sample_payload={
            "load_id": "LD-4001",
            "reference_number": "BOL-2026-4001",
            "status": "IN_TRANSIT",
            "carrier_scac": "SOOP",
            "origin_city": "Dallas",
            "origin_state": "TX",
            "destination_city": "Chicago",
            "destination_state": "IL",
            "total_weight_lbs": 18500.0,
            "freight_charge_usd": 2450.0,
            "updated_at": "2026-12-05T10:00:00Z",
        },
    ),
    SimulatorCanonicalPresetDTO(
        canonical_type=TmsEntityType.TMS_CARRIER.value,
        display_name="TMS Carriers (Freight Carrier)",
        domain="tms",
        table_name="tms_carriers",
        stream_name="carriers",
        primary_key="scac_code",
        cursor_field="updated_at",
        description="Freight carrier master records normalized into public.tms_carriers.",
        sample_payload={
            "carrier_id": "CAR-101",
            "scac_code": "SOOP",
            "carrier_name": "Soopa Freight Lines",
            "mc_number": "MC-998877",
            "dot_number": "DOT-112233",
            "status": "ACTIVE",
            "updated_at": "2026-12-05T10:00:00Z",
        },
    ),
)


class SolutionSimulatorApiProvider(SimulatorApiProviderPort[AsyncSession]):
    """Composition-root factory wiring SQLAlchemy Simulator UoW and Repository adapters."""

    def create_uow(self, global_session: AsyncSession) -> SimulatorUnitOfWorkPort:
        return SqlAlchemySimulatorUnitOfWork(
            global_session,
            entities=SqlAlchemySimulatorRepository(global_session),
        )

    def get_entity_reader(self, global_session: AsyncSession) -> SimulatorEntityReaderPort:
        return SqlAlchemySimulatorRepository(global_session)

    def list_canonical_presets(self) -> tuple[SimulatorCanonicalPresetDTO, ...]:
        return SOLUTION_SIMULATOR_CANONICAL_PRESETS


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


def resolve_tms_domain_repo(
    uow: IpDataPlaneUnitOfWorkPort,
) -> TmsDomainRepositoryPort | None:
    """Resolves TmsDomainRepositoryPort from IpDataPlaneUnitOfWorkPort without downcasting."""
    return uow.resolve_domain_repository(TMS_DOMAIN_REPOSITORY_KEY)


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
    """Creates a clean tenant-only InMemoryStitchCatalogRegistry populated via Config Sync."""
    return InMemoryStitchCatalogRegistry()


def create_solution_canonical_writer_registry() -> CanonicalWriterRegistry[CanonicalWriterPort]:
    """Creates a CanonicalWriterRegistry populated with built-in vertical domain writers."""
    registry = create_default_canonical_writer_registry(repo_factory=resolve_energy_domain_repo)
    register_tms_canonical_writers(registry, repo_factory=resolve_tms_domain_repo)
    return registry


def create_solution_canonical_reader_registry() -> CanonicalReaderRegistry[CanonicalReaderPort]:
    """Creates a CanonicalReaderRegistry populated with built-in vertical domain readers."""
    registry = create_default_canonical_reader_registry()
    register_tms_canonical_readers(registry)
    return registry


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
    container.normalizer_registry.override(providers.Singleton(create_default_normalizer_registry))
    container.writer_registry.override(
        providers.Singleton(create_solution_canonical_writer_registry)
    )
    container.reader_registry.override(
        providers.Singleton(create_solution_canonical_reader_registry)
    )
    wf_def_registry = create_empty_workflow_definition_registry()
    managed_runtime_ports_factory = ManagedHandlerPortsFactory(
        lazy_builder=lambda: create_ip_runtime_handler_ports_factory(
            db_router=container.db_router(),
            dp_uow_provider=container.dp_uow_provider(),
            definition_registry=wf_def_registry,
            cipher=container.cipher(),
            payload_storage=container.payload_storage(),
            tiered_storage=container.tiered_storage(),
            ledger=container.outbound_delivery_ledger(),
            runtime_config_registry=container.runtime_config_registry(),
            auth_resolver=container.auth_resolver(),
            token_refresh_lock=container.token_refresh_lock(),
            token_refresher=container.oauth2_token_refresher(),
            connectors=container.connector_mapping(),
            max_causation_depth=int(container.config.max_causation_depth()),
            allow_private_ips=bool(container.config.allow_private_ips()),
        )
    )

    solution_handler_registry, solution_blueprint_registry = create_solution_registries(
        definition_registry=wf_def_registry,
        ports_factory=managed_runtime_ports_factory,
    )

    container.stitch_catalog.override(providers.Singleton(create_solution_stitch_catalog))
    container.workflow_definition_registry.override(providers.Object(wf_def_registry))
    container.runtime_handler_ports_factory.override(
        providers.Object(managed_runtime_ports_factory)
    )
    container.job_handler_registry.override(providers.Object(solution_handler_registry))
    container.blueprint_registry.override(providers.Object(solution_blueprint_registry))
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
    solution_handler_registry, solution_blueprint_registry = create_solution_registries(
        definition_registry=wf_def_registry,
    )
    return IpApiProvider(
        catalog_registry_factory=lambda allow_private_ips: create_solution_catalog_registry(
            allow_private_ips=allow_private_ips,
            entity_reader=entity_reader,
        ),
        normalizer_registry_factory=create_default_normalizer_registry,
        reader_registry_factory=create_solution_canonical_reader_registry,
        stitch_catalog_factory=create_solution_stitch_catalog,
        workflow_definition_registry_factory=lambda: wf_def_registry,
        handler_registry_factory=lambda: solution_handler_registry,
        blueprint_registry_factory=lambda: solution_blueprint_registry,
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
    "SOLUTION_SIMULATOR_CANONICAL_PRESETS",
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
    "resolve_tms_domain_repo",
]
