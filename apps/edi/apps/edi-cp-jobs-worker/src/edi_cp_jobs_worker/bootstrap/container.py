from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from database.router import DatabaseRouter
from edi.adapters.outbound.database.models.control_plane import ControlPlaneOutbox
from edi.adapters.outbound.database.tenant_slug_resolver import SqlAlchemyTenantSlugResolver
from edi.adapters.outbound.security.certificates import (
    CryptographyCertificateGeneratorAdapter,
    CryptographyCertificateInspectorAdapter,
)
from edi.application.use_cases.local_as2_profiles.handle_edi_app_subscribed_use_case import (
    HandleEdiAppSubscribedUseCase,
    PlatformSubscriptionEventType,
)
from edi.bootstrap.container import create_edi_control_plane_uow
from edi.domain.enums import EDI_CONFIG_APP_ID, EdiJobName, EdiOutboxSource
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort
from outbox.adapters.inbound.outbox_drain_relay import OutboxDrainRelay
from outbox.adapters.outbound.sqlalchemy_global_outbox_repository import (
    SqlAlchemyGlobalOutboxRepository,
)
from outbox.application.outbox_cleaner_use_case import OutboxCleanerUseCase
from outbox.application.outbox_processor_use_case import OutboxProcessorUseCase
from outbox.application.outbox_sweeper_use_case import OutboxSweeperUseCase
from outbox.ports.outbox_cleanup_repository_port import OutboxCleanupRepositoryPort
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from outbox.ports.outbox_relay_port import OutboxRelayPort
from outbox.ports.outbox_repository_port import OutboxRepositoryPort
from pubsub.dispatcher import DispatchKey, MessageDispatcher
from pubsub.domain.dtos import TopicSubscriptionSpec
from pubsub.domain.enums import PlatformTopicName
from pubsub.ports.consumer_manager_port import ConsumerManagerPort
from pubsub.provider import PubSubProvider
from secret_store.provider import SecretStoreProvider
from seedwork.domain.types import JsonDict

from edi_cp_jobs_worker.adapters.inbound.events.platform_subscription_event_handler import (
    EdiPlatformSubscriptionEventHandler,
)
from edi_cp_jobs_worker.adapters.inbound.jobs.edi_control_plane_outbox_cleanup_job import (
    EdiControlPlaneOutboxCleanupJobHandler,
)
from edi_cp_jobs_worker.adapters.inbound.jobs.edi_control_plane_outbox_sweeper_job import (
    EdiControlPlaneOutboxSweeperJobHandler,
)
from edi_cp_jobs_worker.settings import get_settings

logger = structlog.get_logger(__name__)


class WorkerContainer:
    """Dependency Injection container for the EDI Control Plane Worker."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.db_router = DatabaseRouter(
            global_db_url=self.settings.database.global_url,
            shard_overrides=self.settings.database.shard_overrides,
        )

        self.cp_outbox_relay: OutboxRelayPort | None = None
        self.cp_manager: ConsumerManagerPort | None = None
        self.platform_events_manager: ConsumerManagerPort | None = None
        self.cp_sweeper_job_handler: EdiControlPlaneOutboxSweeperJobHandler | None = None
        self.cp_cleanup_job_handler: EdiControlPlaneOutboxCleanupJobHandler | None = None
        self.cp_outbox_publisher: OutboxPublisherPort | None = None

    def wire(self) -> None:
        cp_outbox_repo = SqlAlchemyGlobalOutboxRepository(
            session_factory=self.db_router.global_session_scope,
            model_cls=ControlPlaneOutbox,
            source=EdiOutboxSource.EDI_CONTROL_PLANE.value,
        )

        self.cp_outbox_publisher = PubSubProvider.create_outbox_publisher(
            destination_uri=self.settings.aws.sns_topic_arn,
            region_name=self.settings.aws.resolved_region,
            endpoint_url=self.settings.effective_aws_endpoint_url(self.settings.aws.endpoint_url),
            transport=self.settings.pubsub_transport,
            session_factory=self.db_router.global_session_scope,
            database_url=self.settings.database.global_url,
        )

        self._wire_scheduled_jobs(cp_outbox_repo, cp_outbox_repo, self.cp_outbox_publisher)
        self._wire_outbox_relay(cp_outbox_repo, self.cp_outbox_publisher)
        self._wire_jobs_consumers()
        self._wire_platform_events_consumer()

    def _wire_scheduled_jobs(
        self,
        cp_repo: OutboxRepositoryPort,
        cp_cleanup_repo: OutboxCleanupRepositoryPort,
        cp_pub: OutboxPublisherPort,
    ) -> None:
        cp_sweeper_use_case = OutboxSweeperUseCase(cp_repo, cp_pub)
        self.cp_sweeper_job_handler = EdiControlPlaneOutboxSweeperJobHandler(cp_sweeper_use_case)

        self.cp_cleanup_job_handler = EdiControlPlaneOutboxCleanupJobHandler(
            OutboxCleanerUseCase(cp_cleanup_repo)
        )

    def _wire_outbox_relay(
        self, cp_repo: OutboxRepositoryPort, cp_pub: OutboxPublisherPort
    ) -> None:
        outbox_processor = OutboxProcessorUseCase(
            repository=cp_repo,
            publisher=cp_pub,
        )
        self.cp_outbox_relay = OutboxDrainRelay(
            processor=outbox_processor,
            relay_name=EdiOutboxSource.EDI_CONTROL_PLANE.value,
        )

    def _wire_jobs_consumers(self) -> None:
        cp_dispatcher = MessageDispatcher(dispatch_key=DispatchKey.JOB_NAME.value)

        async def cp_sweeper_handler(msg: JsonDict) -> None:
            if self.cp_sweeper_job_handler:
                await self.cp_sweeper_job_handler.execute()

        async def cp_cleanup_handler(msg: JsonDict) -> None:
            if self.cp_cleanup_job_handler:
                await self.cp_cleanup_job_handler.execute()

        cp_dispatcher.subscribe(
            EdiJobName.EDI_CONTROL_PLANE_OUTBOX_SWEEPER.value, cp_sweeper_handler
        )
        cp_dispatcher.subscribe(
            EdiJobName.EDI_CONTROL_PLANE_OUTBOX_CLEANUP.value, cp_cleanup_handler
        )

        self.cp_manager = PubSubProvider.create_consumer_manager(
            source_uri=self.settings.sqs.control_plane_jobs_queue_url,
            handler=cp_dispatcher.dispatch,
            region_name=self.settings.aws.resolved_region,
            endpoint_url=self.settings.effective_aws_endpoint_url(self.settings.aws.endpoint_url),
            transport=self.settings.pubsub_transport,
            session_factory=self.db_router.global_session_scope,
            database_url=self.settings.database.global_url,
        )

    def _wire_platform_events_consumer(self) -> None:
        @asynccontextmanager
        async def _cp_uow_factory() -> AsyncIterator[ControlPlaneUnitOfWorkPort]:
            async with self.db_router.global_session_scope() as session:
                yield create_edi_control_plane_uow(session)

        secret_store = SecretStoreProvider.from_settings(
            self.settings.secrets,
            namespace=EDI_CONFIG_APP_ID,
            aws_settings=self.settings.aws,
        )
        subscription_use_case = HandleEdiAppSubscribedUseCase(
            uow_factory=_cp_uow_factory,
            certificate_generator=CryptographyCertificateGeneratorAdapter(),
            certificate_inspector=CryptographyCertificateInspectorAdapter(),
            secret_store=secret_store,
            tenant_slug_resolver=SqlAlchemyTenantSlugResolver(self.db_router),
        )
        event_handler = EdiPlatformSubscriptionEventHandler(subscription_use_case)

        self.platform_events_manager = PubSubProvider.create_consumer_manager(
            source_uri=self.settings.sqs.platform_events_queue_url,
            handler=event_handler.handle,
            region_name=self.settings.aws.resolved_region,
            endpoint_url=self.settings.effective_aws_endpoint_url(self.settings.aws.endpoint_url),
            transport=self.settings.pubsub_transport,
            session_factory=self.db_router.global_session_scope,
            database_url=self.settings.database.global_url,
            subscribe_topics=(
                TopicSubscriptionSpec(
                    topic_name=PlatformTopicName.PLATFORM_EVENTS.value,
                    event_types=(
                        PlatformSubscriptionEventType.APP_SUBSCRIBED.value,
                        PlatformSubscriptionEventType.TENANT_PROVISIONED.value,
                    ),
                ),
            ),
        )

    async def start(self) -> None:
        if self.cp_manager:
            self.cp_manager.start()
        if self.platform_events_manager:
            self.platform_events_manager.start()
        if self.cp_outbox_relay:
            self.cp_outbox_relay.start()

    async def dispose(self) -> None:
        if self.cp_manager:
            await self.cp_manager.stop()
        if self.platform_events_manager:
            await self.platform_events_manager.stop()
        if self.cp_outbox_relay:
            await self.cp_outbox_relay.stop()
        if self.db_router:
            await self.db_router.close_all()
