import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import structlog
from database.router import DatabaseRouter
from dotenv import load_dotenv
from edi.adapters.outbound.database.tenant_resolver import SqlAlchemyTenantResolver
from edi.adapters.outbound.database.tenant_uow_provider import SqlAlchemyTenantUoWProvider
from edi.adapters.outbound.transformer.bots_transformer_adapter import BotsTransformerAdapter
from edi.adapters.outbound.transformer.x12_functional_ack_adapter import X12FunctionalAckAdapter
from edi.application.use_cases.pipeline.delivery_router_use_case import DeliveryRouterUseCase
from edi.application.use_cases.pipeline.delivery_use_case import DeliveryUseCase
from edi.application.use_cases.pipeline.dispatch_inbound_transform_use_case import (
    DispatchInboundTransformUseCase,
)
from edi.application.use_cases.pipeline.dispatch_outbound_transform_use_case import (
    DispatchOutboundTransformUseCase,
)
from edi.application.use_cases.pipeline.issue_functional_ack_use_case import (
    IssueFunctionalAckUseCase,
    functional_ack_command_from_transform_event,
)
from edi.application.use_cases.pipeline.pipeline_lifecycle_use_case import PipelineLifecycleUseCase
from edi.application.use_cases.pipeline.reconcile_inbound_functional_ack_use_case import (
    InboundFunctionalAckReconciler,
)
from edi.bootstrap.container import (
    create_edi_dp_filtered_outbox_drain_repo,
    create_edi_tenant_uow_provider,
)
from edi.bootstrap.publisher_factory import (
    EDI_ORCHESTRATOR_EVENT_TYPES,
    create_edi_pipeline_publisher,
)
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.enums import PipelineEventType
from edi.ports.outbound.functional_ack_generator_port import FunctionalAckGeneratorPort
from edi.ports.outbound.transformer_port import TransformerPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from pubsub.domain.enums import is_database_queue_uri
from pubsub.exceptions import ConsumerTerminalError
from pubsub.ports.consumer_manager_port import ConsumerManagerPort
from pubsub.provider import PubSubProvider
from seedwork.infra.worker import LaunchableWorker, run_worker_app, run_worker_app_async
from sharding.domain.exceptions import TenantNotFoundError

from worker.adapters.inbound.workers.edi_data_plane_event_dispatcher import (
    EdiDataPlaneEventDispatcher,
    EdiDataPlaneEventMessage,
)
from worker.domain.edi_data_plane_route_registry import EdiDataPlaneRouteRegistry
from worker.settings import WorkerSettings, get_settings

UowFactory = Callable[[], AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]]

load_dotenv()
logger = structlog.get_logger(__name__)


async def _maybe_issue_functional_ack(
    e: EdiDataPlaneEventMessage,
    uow_fact: UowFactory,
    *,
    ack_generator: FunctionalAckGeneratorPort | None,
    publisher: OutboxPublisherPort | None,
    transform_succeeded: bool,
) -> None:
    ack_cmd = functional_ack_command_from_transform_event(
        tenant_id=e.tenant_id,
        trace_id=e.trace_id,
        payload=e.payload,
        transform_succeeded=transform_succeeded,
    )
    if ack_cmd is not None:
        await IssueFunctionalAckUseCase(
            uow_fact, ack_generator=ack_generator, publisher=publisher
        ).execute(ack_cmd)


def _build_orchestrator_route_registry(
    transformer: TransformerPort,
    settings: WorkerSettings,
    publisher: OutboxPublisherPort | None,
    ack_generator: FunctionalAckGeneratorPort | None = None,
) -> EdiDataPlaneRouteRegistry:
    ack_reconciler = InboundFunctionalAckReconciler()

    def router_factory(uow_fact: UowFactory) -> DeliveryRouterUseCase:
        return DeliveryRouterUseCase(
            uow_factory=uow_fact,
            publisher=publisher,
            ack_reconciler=ack_reconciler,
        )

    registry = EdiDataPlaneRouteRegistry()

    async def run_inbound(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        await DispatchInboundTransformUseCase(
            uow_fact, transformer, settings, publisher=publisher
        ).execute(e.trace_id, idempotency_key=e.idempotency_key)

    async def run_outbound(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        raw_fmt = e.payload.get("source_format")
        source_format = str(raw_fmt) if isinstance(raw_fmt, str) and raw_fmt.strip() else None
        await DispatchOutboundTransformUseCase(
            uow_fact, transformer, settings, publisher=publisher
        ).execute(e.trace_id, idempotency_key=e.idempotency_key, source_format=source_format)

    async def run_transform_successful(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        await PipelineLifecycleUseCase(uow_fact, publisher=publisher).handle_transform_successful(
            e.tenant_id, e.idempotency_key, e.payload
        )
        await _maybe_issue_functional_ack(
            e,
            uow_fact,
            ack_generator=ack_generator,
            publisher=publisher,
            transform_succeeded=True,
        )

    async def run_transform_failed(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        await PipelineLifecycleUseCase(uow_fact, publisher=publisher).handle_transform_failed(
            e.tenant_id, e.idempotency_key, e.payload
        )
        await _maybe_issue_functional_ack(
            e,
            uow_fact,
            ack_generator=ack_generator,
            publisher=publisher,
            transform_succeeded=False,
        )

    async def run_delivery_successful(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        await PipelineLifecycleUseCase(uow_fact, publisher=publisher).handle_delivery_successful(
            e.tenant_id, e.idempotency_key, e.payload
        )

    async def run_delivery_failed(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        await PipelineLifecycleUseCase(uow_fact, publisher=publisher).handle_delivery_failed(
            e.tenant_id, e.idempotency_key, e.payload
        )

    async def run_deliver(e: EdiDataPlaneEventMessage, uow_fact: UowFactory) -> None:
        await DeliveryUseCase(router_factory=lambda: router_factory(uow_fact)).execute(
            trace_id=e.trace_id, idempotency_key=e.idempotency_key
        )

    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_REQUESTED.value,
        direction=EdiDirection.INBOUND.value,
        factory=run_inbound,
    )
    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_REQUESTED.value,
        direction=EdiDirection.OUTBOUND.value,
        factory=run_outbound,
    )
    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_SUCCESSFUL.value,
        direction=None,
        factory=run_transform_successful,
    )
    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_FAILED.value,
        direction=None,
        factory=run_transform_failed,
    )
    registry.register(
        event_type=PipelineEventType.DELIVERY_REQUESTED.value,
        direction=None,
        factory=run_deliver,
    )
    registry.register(
        event_type=PipelineEventType.DELIVERY_SUCCESSFUL.value,
        direction=None,
        factory=run_delivery_successful,
    )
    registry.register(
        event_type=PipelineEventType.DELIVERY_FAILED.value,
        direction=None,
        factory=run_delivery_failed,
    )
    return registry


def _setup_registry(
    transformer: TransformerPort,
    settings: WorkerSettings,
    uow_provider: SqlAlchemyTenantUoWProvider,
    db_router: DatabaseRouter | None = None,
    ack_generator: FunctionalAckGeneratorPort | None = None,
) -> EdiDataPlaneEventDispatcher:
    orch_uri = settings.sqs.orchestrator_queue_url or "db://edi-orchestrator"
    publisher: OutboxPublisherPort | None = (
        None
        if is_database_queue_uri(orch_uri)
        else create_edi_pipeline_publisher(
            compute_queue_url=settings.sqs.compute_queue_url,
            orchestrator_queue_url=settings.sqs.orchestrator_queue_url,
            deliver_queue_url=settings.sqs.deliver_queue_url,
            region_name=settings.aws.resolved_region,
            endpoint_url=settings.aws.endpoint_url,
            session_factory=db_router.global_session_scope if db_router is not None else None,
            database_url=settings.database.global_url,
        )
    )
    registry = _build_orchestrator_route_registry(
        transformer, settings, publisher, ack_generator=ack_generator
    )

    async def route_event(event: EdiDataPlaneEventMessage) -> None:
        try:
            uow_factory = await uow_provider.get_uow_factory(event.tenant_id)
        except TenantNotFoundError as exc:
            logger.error(
                "edi_orchestrator_worker.tenant_not_found_terminal_error",
                tenant_id=event.tenant_id,
                trace_id=event.trace_id,
                error=str(exc),
            )
            raise ConsumerTerminalError(f"Tenant {event.tenant_id} not found in Global DB") from exc
        await registry.route(event, uow_factory)

    return EdiDataPlaneEventDispatcher(callback=route_event)


class EdiOrchestratorWorkerModule(LaunchableWorker):
    def __init__(self) -> None:
        self.db_router: DatabaseRouter | None = None
        self.orchestrator_manager: ConsumerManagerPort | None = None

    async def start(self) -> None:
        logger.info("orchestrator_worker_starting")
        settings = get_settings()
        aws_endpoint = settings.aws.endpoint_url

        self.db_router = DatabaseRouter(
            global_db_url=settings.database.global_url,
            shard_overrides=settings.database.shard_overrides,
        )
        resolver = SqlAlchemyTenantResolver(self.db_router)

        transformer = BotsTransformerAdapter()
        ack_generator = X12FunctionalAckAdapter()

        uow_provider = create_edi_tenant_uow_provider(
            resolver=resolver,
            db_router=self.db_router,
            storage_settings=settings.storage,
            aws_settings=settings.aws,
        )

        consumer = _setup_registry(
            transformer,
            settings,
            uow_provider,
            db_router=self.db_router,
            ack_generator=ack_generator,
        )
        orch_uri = settings.sqs.orchestrator_queue_url or "db://edi-orchestrator"
        orch_shard_repo = (
            create_edi_dp_filtered_outbox_drain_repo(
                db_router=self.db_router,
                event_types=EDI_ORCHESTRATOR_EVENT_TYPES,
            )
            if is_database_queue_uri(orch_uri)
            else None
        )

        self.orchestrator_manager = PubSubProvider.create_consumer_manager(
            source_uri=orch_uri,
            handler=consumer.handle,
            region_name=settings.aws.resolved_region,
            endpoint_url=settings.effective_aws_endpoint_url(aws_endpoint),
            transport=settings.pubsub_transport,
            shard_drain_repo=orch_shard_repo,
        )
        self.orchestrator_manager.start()

    def get_background_tasks(self) -> list[asyncio.Task[object]]:
        if self.orchestrator_manager and self.orchestrator_manager.task:
            return [self.orchestrator_manager.task]
        return []

    async def stop(self) -> None:
        logger.info("data_worker.shutting_down_gracefully")
        if self.orchestrator_manager:
            results = await asyncio.gather(
                self.orchestrator_manager.stop(),
                return_exceptions=True,
            )
            for res in results:
                if isinstance(res, Exception):
                    logger.error("manager_stop_failed", exc_info=res)

        if self.db_router:
            await self.db_router.close_all()


async def main(stop_event: asyncio.Event | None = None) -> None:
    module = EdiOrchestratorWorkerModule()
    await run_worker_app_async(module, stop_event=stop_event)


if __name__ == "__main__":
    run_worker_app(main)
