"""LaunchableWorker Composition Root for `ip-dp-jobs-worker` (IP Data Plane Outbox Drain Relay, Sweeper, & Retention)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import structlog
from database.router import DatabaseRouter, DatabaseRouterPort
from outbox.application.outbox_cleaner_use_case import OutboxCleanerUseCase
from outbox.application.outbox_sweeper_use_case import (
    LeaseOnlyOutboxSweeperUseCase,
    OutboxSweeperPort,
    OutboxSweeperUseCase,
)
from outbox.ports.outbox_cleanup_repository_port import OutboxCleanupRepositoryPort
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from outbox.ports.outbox_relay_port import OutboxRelayPort
from outbox.ports.outbox_repository_port import OutboxRepositoryPort
from outbox.ports.shard_outbox_drain_port import ShardOutboxDrainPort
from pubsub.dispatcher import DispatchKey, MessageDispatcher
from pubsub.domain.enums import is_database_queue_uri
from pubsub.ports.consumer_manager_port import ConsumerManagerPort
from pubsub.ports.message_consumer_port import MessageConsumerPort
from pubsub.provider import PubSubProvider
from seedwork.domain.types import JsonDict
from seedwork.infra.worker import LaunchableWorker
from strace.application.clean_trace_retention_use_case import (
    CleanTraceRetentionCommand,
    CleanTraceRetentionUseCase,
)
from strace.ports.retention_repository_port import TraceRetentionRepositoryPort

from ip.engine.adapters.inbound.workers.ip_scheduled_sync_loop import (
    IpScheduledSyncLoop,
)
from ip.engine.adapters.outbound.database.data_plane.stitch_routing_decision_repository import (
    SqlAlchemyStitchRoutingDecisionRepository,
)
from ip.engine.application.use_cases.ingestion.dispatch_due_scheduled_syncs_use_case import (
    DispatchDueScheduledSyncsUseCase,
)
from ip.engine.bootstrap.container import (
    create_ip_control_plane_uow,
    create_ip_dp_filtered_outbox_drain_repo,
    create_ip_dp_outbox_components,
    create_ip_dp_outbox_relay,
    create_ip_tenant_resolver,
    create_ip_tenant_uow_provider,
)
from ip.engine.bootstrap.publisher_factory import (
    IP_DELIVERY_DP_EVENT_TYPES,
    IP_ORCHESTRATOR_DP_EVENT_TYPES,
)
from ip.engine.domain.enums import IpJobName
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort
from ip.engine.settings import IpEngineSettings, get_ip_engine_settings

logger = structlog.get_logger(__name__)


class IpDpJobsWorkerModule(LaunchableWorker):
    """Physical worker bulkhead for IP Data Plane (`public.ip_outbox`) multi-shard drain relay, sweeper, and retention."""

    def __init__(
        self,
        settings: IpEngineSettings | None = None,
        *,
        db_router: DatabaseRouterPort | None = None,
        publisher: OutboxPublisherPort | None = None,
        jobs_consumer: MessageConsumerPort | None = None,
    ) -> None:
        self._initial_settings = settings
        self.settings: IpEngineSettings | None = settings
        self.db_router: DatabaseRouterPort | None = db_router
        self._owns_db_router: bool = db_router is None
        self._injected_publisher = publisher
        self._jobs_consumer = jobs_consumer

        self.dp_drain_repo: ShardOutboxDrainPort | None = None
        self.dp_outbox_repo: OutboxRepositoryPort | None = None
        self.dp_cleanup_repo: OutboxCleanupRepositoryPort | None = None
        self.trace_retention_repo: TraceRetentionRepositoryPort | None = None
        self.dp_publisher: OutboxPublisherPort | None = publisher
        self.dp_outbox_relay: OutboxRelayPort | None = None
        self.dp_sweeper: OutboxSweeperPort | None = None
        self.dp_cleaner: OutboxCleanerUseCase | None = None
        self.trace_retention_use_case: CleanTraceRetentionUseCase | None = None
        self.job_dispatcher: MessageDispatcher | None = None
        self.dp_jobs_manager: ConsumerManagerPort | None = None
        self.scheduled_sync_loop: IpScheduledSyncLoop | None = None

    async def start(self) -> None:
        logger.info("ip_dp_jobs_worker_starting")
        self.settings = self._initial_settings or get_ip_engine_settings()

        if self.db_router is None:
            self.db_router = DatabaseRouter(
                global_db_url=self.settings.global_database_url,
                pool_size=self.settings.db_pool_size,
                max_overflow=self.settings.db_max_overflow,
            )
            self._owns_db_router = True

        (
            self.dp_drain_repo,
            self.dp_outbox_repo,
            self.dp_cleanup_repo,
            self.trace_retention_repo,
            self.dp_publisher,
        ) = create_ip_dp_outbox_components(
            db_router=self.db_router,
            settings=self.settings,
            publisher=self._injected_publisher,
        )

        excluded_dp_types: list[str] = []
        if is_database_queue_uri(self.settings.ip_orchestrator_realtime_queue_url) and (
            is_database_queue_uri(self.settings.ip_orchestrator_bulk_queue_url)
        ):
            excluded_dp_types.extend(IP_ORCHESTRATOR_DP_EVENT_TYPES)
        if is_database_queue_uri(self.settings.ip_delivery_realtime_queue_url) and (
            is_database_queue_uri(self.settings.ip_delivery_bulk_queue_url)
        ):
            excluded_dp_types.extend(IP_DELIVERY_DP_EVENT_TYPES)

        if excluded_dp_types:
            # Internal DP pipeline events are drained directly by orchestrator & delivery workers.
            # Bridge only cross-boundary shard events (e.g. `notification.triggered`, `ip-events-topic`).
            relay_repo = create_ip_dp_filtered_outbox_drain_repo(
                db_router=self.db_router,
                exclude_event_types=tuple(excluded_dp_types),
            )
            self.dp_sweeper = LeaseOnlyOutboxSweeperUseCase(
                repository=self.dp_outbox_repo,
                lock_lease_ms=self.settings.outbox_lock_lease_ms,
            )
            logger.info("ip_dp_outbox_relay_cross_boundary_bridge_mode")
        else:
            relay_repo = self.dp_drain_repo
            self.dp_sweeper = OutboxSweeperUseCase(
                repository=self.dp_outbox_repo,
                publisher=self.dp_publisher,
                lock_lease_ms=self.settings.outbox_lock_lease_ms,
                max_concurrent_events=self.settings.outbox_batch_size,
            )

        self.dp_outbox_relay = create_ip_dp_outbox_relay(
            repository=relay_repo,
            publisher=self.dp_publisher,
            batch_size=self.settings.outbox_batch_size,
            lock_lease_ms=self.settings.outbox_lock_lease_ms,
        )
        retention_days = max(1, self.settings.outbox_retention_hours // 24)
        self.dp_cleaner = OutboxCleanerUseCase(
            repository=self.dp_cleanup_repo,
            retention_days=retention_days,
        )
        self.trace_retention_use_case = CleanTraceRetentionUseCase(
            repository=self.trace_retention_repo,
        )

        self.dp_outbox_relay.start()
        self._wire_jobs_consumer(self.settings, retention_days=retention_days)
        self._start_scheduled_sync_loop(self.settings)
        logger.info("ip_dp_jobs_worker_started")

    def _start_scheduled_sync_loop(self, settings: IpEngineSettings) -> None:
        if self.db_router is None:
            return
        db_router = self.db_router
        resolver = create_ip_tenant_resolver(db_router)
        dp_uow_provider = create_ip_tenant_uow_provider(
            resolver=resolver,
            db_router=db_router,
        )

        @contextlib.asynccontextmanager
        async def _cp_uow_scope() -> AsyncIterator[IpControlPlaneUnitOfWorkPort]:
            async with db_router.global_session_scope() as global_session:
                yield create_ip_control_plane_uow(global_session)

        use_case = DispatchDueScheduledSyncsUseCase(
            control_plane_uow_factory=_cp_uow_scope,
            data_plane_uow_provider=dp_uow_provider,
            all_tenant_ids_provider=resolver.get_all_tenant_ids,
        )
        self.scheduled_sync_loop = IpScheduledSyncLoop(
            use_case=use_case,
            poll_interval_seconds=settings.scheduled_sync_poll_interval_sec,
            pending_timeout_seconds=settings.sync_run_pending_timeout_sec,
            running_timeout_seconds=settings.sync_run_stale_timeout_sec,
        )
        self.scheduled_sync_loop.start()

    async def _cleanup_routing_decisions_chunked(
        self,
        *,
        retention_days: int,
        batch_size: int = 500,
    ) -> int:
        """RLS-safe tenant-scoped chunked retention purge for `ip_stitch_routing_decisions`."""
        if self.db_router is None:
            return 0
        cutoff = datetime.now(UTC) - timedelta(days=max(1, retention_days))
        total_deleted = 0
        resolver = create_ip_tenant_resolver(self.db_router)
        tenant_ids = await resolver.get_all_tenant_ids()
        for tenant_id in tenant_ids:
            shard_res = await resolver.resolve_tenant_shard(tenant_id)
            if shard_res.is_err:
                continue
            shard_id, shard_dsn = shard_res.unwrap()
            while True:
                deleted = 0
                async with contextlib.aclosing(
                    self.db_router.get_tenant_session(tenant_id, shard_id, shard_dsn)
                ) as tenant_gen:
                    async for session in tenant_gen:
                        repo = SqlAlchemyStitchRoutingDecisionRepository(session)
                        deleted = await repo.delete_older_than_batch(
                            tenant_id=tenant_id,
                            cutoff=cutoff,
                            limit=batch_size,
                        )
                        await session.commit()
                total_deleted += deleted
                if deleted < batch_size:
                    break
                await asyncio.sleep(0.1)
        if total_deleted > 0:
            logger.info(
                "ip_stitch_routing_decisions_purged",
                deleted_count=total_deleted,
                cutoff=cutoff.isoformat(),
            )
        return total_deleted

    def _wire_jobs_consumer(
        self,
        settings: IpEngineSettings,
        *,
        retention_days: int,
    ) -> None:
        dispatcher = MessageDispatcher(dispatch_key=DispatchKey.JOB_NAME.value)

        async def _handle_sweeper(_msg: JsonDict) -> None:
            if self.dp_sweeper is not None:
                await self.dp_sweeper.execute()

        async def _handle_outbox_cleanup(_msg: JsonDict) -> None:
            if self.dp_cleaner is not None:
                await self.dp_cleaner.execute()

        async def _handle_trace_retention(_msg: JsonDict) -> None:
            if self.trace_retention_use_case is not None:
                await self.trace_retention_use_case.execute(
                    CleanTraceRetentionCommand(
                        trace_retention_days=settings.trace_retention_days,
                        processed_event_retention_days=retention_days,
                    )
                )
            await self._cleanup_routing_decisions_chunked(
                retention_days=settings.trace_retention_days,
            )

        dispatcher.subscribe(IpJobName.IP_DATA_PLANE_OUTBOX_SWEEPER.value, _handle_sweeper)
        dispatcher.subscribe(IpJobName.IP_DATA_PLANE_OUTBOX_CLEANUP.value, _handle_outbox_cleanup)
        dispatcher.subscribe(IpJobName.IP_DATA_RETENTION_CLEANUP.value, _handle_trace_retention)
        self.job_dispatcher = dispatcher

        if self._jobs_consumer is not None:
            self.dp_jobs_manager = PubSubProvider.create_consumer_manager_for_consumer(
                consumer=self._jobs_consumer,
                handler=dispatcher.dispatch,
                queue_name="ip-dp-jobs",
            )
            self.dp_jobs_manager.start()
        elif settings.ip_data_plane_jobs_queue_url:
            self.dp_jobs_manager = PubSubProvider.create_consumer_manager(
                source_uri=settings.ip_data_plane_jobs_queue_url,
                handler=dispatcher.dispatch,
                region_name=settings.aws_region,
                endpoint_url=settings.aws_endpoint_url,
                transport=settings.pubsub_transport,
                session_factory=(
                    self.db_router.global_session_scope if self.db_router is not None else None
                ),
                database_url=settings.global_database_url,
            )
            self.dp_jobs_manager.start()

    def get_background_tasks(self) -> list[asyncio.Task[object]]:
        tasks: list[asyncio.Task[object]] = []
        if self.dp_outbox_relay is not None:
            tasks.extend(self.dp_outbox_relay.background_tasks())
        if self.dp_jobs_manager is not None:
            tasks.extend(self.dp_jobs_manager.background_tasks())
        if self.scheduled_sync_loop is not None:
            tasks.extend(self.scheduled_sync_loop.background_tasks())
        return tasks

    async def stop(self) -> None:
        logger.info("ip_dp_jobs_worker_stopping")
        if self.scheduled_sync_loop is not None:
            await self.scheduled_sync_loop.stop()
        if self.dp_jobs_manager is not None:
            await self.dp_jobs_manager.stop()
        if self.dp_outbox_relay is not None:
            await self.dp_outbox_relay.stop()
        if self.db_router is not None and self._owns_db_router:
            await self.db_router.close_all()
        logger.info("ip_dp_jobs_worker_stopped")


__all__ = ["IpDpJobsWorkerModule"]
