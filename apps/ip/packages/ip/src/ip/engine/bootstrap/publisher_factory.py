"""Two-Lane Outbox Publisher Router factories for IP Control Plane and Data Plane."""

from __future__ import annotations

import structlog
from notification.domain.constants import NotificationEventType
from outbox.adapters.outbound.event_type_router import EventTypeOutboxRouter, RouteKey
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from pubsub.adapters.database.sqlalchemy_database_queue_repository import SessionScopeFactory
from pubsub.provider import PubSubProvider
from seedwork.events import EventEnvelope, EventProcessingLane

from ip.engine.domain.enums import IpEventType
from ip.engine.settings import IpEngineSettings

logger = structlog.get_logger(__name__)

NOTIFICATION_TRIGGERED_EVENT_TYPE = NotificationEventType.NOTIFICATION_TRIGGERED.value

IP_ORCHESTRATOR_DP_EVENT_TYPES: tuple[str, ...] = (
    IpEventType.INBOUND_RECORD_CREATED.value,
    IpEventType.REPLICA_RECORD_CHANGED.value,
    IpEventType.NORMALIZED_RECORD_CREATED.value,
    IpEventType.CANONICAL_RECORD_CHANGED.value,
    IpEventType.INTERVAL_BATCH_INGESTED.value,
    IpEventType.INTERVAL_BATCH_PROCESSED.value,
    IpEventType.FEEDER_OUTAGE_DETECTED.value,
    IpEventType.GEM_MAPPING_RESOLVED.value,
    IpEventType.STREAM_BACKFILL_REQUESTED.value,
    IpEventType.GENERATION_COMPLETED.value,
)

IP_DELIVERY_DP_EVENT_TYPES: tuple[str, ...] = (
    IpEventType.OUTBOUND_RECORD_CREATED.value,
    IpEventType.FETCH_RECORD_REQUESTED.value,
    IpEventType.SYNC_RUN_REQUESTED.value,
)


class _UnconfiguredOutboxPublisher(OutboxPublisherPort):
    """Fallback publisher used when a queue URL or topic ARN is not configured in settings."""

    def __init__(self, target_name: str = "unconfigured") -> None:
        self._target_name = target_name

    async def publish(self, event: EventEnvelope) -> None:
        logger.error(
            "ip_outbox_unconfigured_publisher_event_failed",
            target=self._target_name,
            event_id=event.id,
            event_type=event.event_type,
            lane=event.lane,
            tenant_id=event.tenant_id,
        )
        raise RuntimeError(
            f"Cannot publish event {event.id} ({event.event_type}): publisher target {self._target_name!r} is unconfigured."
        )

    async def publish_batch(self, events: list[EventEnvelope]) -> list[str]:
        if not events:
            return []
        logger.error(
            "ip_outbox_unconfigured_publisher_batch_failed",
            target=self._target_name,
            batch_size=len(events),
            event_types=sorted({e.event_type for e in events}),
        )
        raise RuntimeError(
            f"Cannot publish batch of {len(events)} events: publisher target {self._target_name!r} is unconfigured."
        )


def _queue_or_noop(
    queue_url: str,
    settings: IpEngineSettings,
    target_name: str = "sqs_queue",
    session_factory: SessionScopeFactory | None = None,
) -> OutboxPublisherPort:
    if not queue_url:
        return _UnconfiguredOutboxPublisher(target_name=target_name)
    return PubSubProvider.create_outbox_publisher(
        destination_uri=queue_url,
        region_name=settings.aws_region,
        endpoint_url=settings.aws_endpoint_url,
        transport=settings.pubsub_transport,
        session_factory=session_factory,
        database_url=settings.global_database_url,
    )


def _topic_or_noop(
    topic_arn: str,
    settings: IpEngineSettings,
    target_name: str = "sns_topic",
    session_factory: SessionScopeFactory | None = None,
) -> OutboxPublisherPort:
    if not topic_arn:
        return _UnconfiguredOutboxPublisher(target_name=target_name)
    return PubSubProvider.create_outbox_publisher(
        destination_uri=topic_arn,
        region_name=settings.aws_region,
        endpoint_url=settings.aws_endpoint_url,
        transport=settings.pubsub_transport,
        session_factory=session_factory,
        database_url=settings.global_database_url,
    )


def build_ip_cp_outbox_router(
    *,
    orchestrator_realtime_publisher: OutboxPublisherPort,
    orchestrator_bulk_publisher: OutboxPublisherPort,
    delivery_realtime_publisher: OutboxPublisherPort,
    delivery_bulk_publisher: OutboxPublisherPort,
    notification_publisher: OutboxPublisherPort,
    events_topic_publisher: OutboxPublisherPort,
) -> EventTypeOutboxRouter:
    """Assembles the EventTypeOutboxRouter for IP Control Plane (`ip.outbox`).

    Data Plane execution events (`GENERATION_COMPLETED`, `SYNC_RUN_REQUESTED`) are exclusively
    emitted and routed in Tenant Data Plane (`public.ip_outbox`), never from Control Plane.
    """
    _ = (
        orchestrator_realtime_publisher,
        orchestrator_bulk_publisher,
        delivery_realtime_publisher,
        delivery_bulk_publisher,
    )
    routes: dict[RouteKey, OutboxPublisherPort] = {
        NOTIFICATION_TRIGGERED_EVENT_TYPE: notification_publisher,
    }
    return EventTypeOutboxRouter(
        routes=routes,
        default_publisher=events_topic_publisher,
    )


def build_ip_dp_outbox_router(
    *,
    orchestrator_realtime_publisher: OutboxPublisherPort,
    orchestrator_bulk_publisher: OutboxPublisherPort,
    delivery_realtime_publisher: OutboxPublisherPort,
    delivery_bulk_publisher: OutboxPublisherPort,
    notification_publisher: OutboxPublisherPort,
    events_topic_publisher: OutboxPublisherPort,
) -> EventTypeOutboxRouter:
    """Assembles the Two-Lane EventTypeOutboxRouter for IP Data Plane (`public.ip_outbox`)."""
    routes: dict[RouteKey, OutboxPublisherPort] = {
        (
            IpEventType.INBOUND_RECORD_CREATED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (IpEventType.INBOUND_RECORD_CREATED, EventProcessingLane.BULK): orchestrator_bulk_publisher,
        (
            IpEventType.REPLICA_RECORD_CHANGED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (IpEventType.REPLICA_RECORD_CHANGED, EventProcessingLane.BULK): orchestrator_bulk_publisher,
        (
            IpEventType.NORMALIZED_RECORD_CREATED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.NORMALIZED_RECORD_CREATED,
            EventProcessingLane.BULK,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.CANONICAL_RECORD_CHANGED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.CANONICAL_RECORD_CHANGED,
            EventProcessingLane.BULK,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.OUTBOUND_RECORD_CREATED,
            EventProcessingLane.REALTIME,
        ): delivery_realtime_publisher,
        (IpEventType.OUTBOUND_RECORD_CREATED, EventProcessingLane.BULK): delivery_bulk_publisher,
        (
            IpEventType.FETCH_RECORD_REQUESTED,
            EventProcessingLane.REALTIME,
        ): delivery_realtime_publisher,
        (IpEventType.FETCH_RECORD_REQUESTED, EventProcessingLane.BULK): delivery_bulk_publisher,
        (
            IpEventType.INTERVAL_BATCH_INGESTED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.INTERVAL_BATCH_INGESTED,
            EventProcessingLane.BULK,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.INTERVAL_BATCH_PROCESSED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.INTERVAL_BATCH_PROCESSED,
            EventProcessingLane.BULK,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.FEEDER_OUTAGE_DETECTED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.FEEDER_OUTAGE_DETECTED,
            EventProcessingLane.BULK,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.GEM_MAPPING_RESOLVED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.GEM_MAPPING_RESOLVED,
            EventProcessingLane.BULK,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.STREAM_BACKFILL_REQUESTED,
            EventProcessingLane.REALTIME,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.STREAM_BACKFILL_REQUESTED,
            EventProcessingLane.BULK,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.GENERATION_COMPLETED,
            EventProcessingLane.REALTIME,
        ): orchestrator_realtime_publisher,
        (
            IpEventType.GENERATION_COMPLETED,
            EventProcessingLane.BULK,
        ): orchestrator_bulk_publisher,
        (
            IpEventType.SYNC_RUN_REQUESTED,
            EventProcessingLane.REALTIME,
        ): delivery_realtime_publisher,
        (
            IpEventType.SYNC_RUN_REQUESTED,
            EventProcessingLane.BULK,
        ): delivery_bulk_publisher,
        NOTIFICATION_TRIGGERED_EVENT_TYPE: notification_publisher,
    }
    return EventTypeOutboxRouter(
        routes=routes,
        default_publisher=events_topic_publisher,
    )


def create_ip_cp_outbox_publisher(
    settings: IpEngineSettings,
    *,
    session_factory: SessionScopeFactory | None = None,
) -> EventTypeOutboxRouter:
    """Creates the production IP Control Plane outbox publisher router from IpEngineSettings."""
    return build_ip_cp_outbox_router(
        orchestrator_realtime_publisher=_queue_or_noop(
            settings.ip_orchestrator_realtime_queue_url,
            settings,
            session_factory=session_factory,
        ),
        orchestrator_bulk_publisher=_queue_or_noop(
            settings.ip_orchestrator_bulk_queue_url,
            settings,
            session_factory=session_factory,
        ),
        delivery_realtime_publisher=_queue_or_noop(
            settings.ip_delivery_realtime_queue_url,
            settings,
            session_factory=session_factory,
        ),
        delivery_bulk_publisher=_queue_or_noop(
            settings.ip_delivery_bulk_queue_url,
            settings,
            session_factory=session_factory,
        ),
        notification_publisher=_queue_or_noop(
            settings.notification_queue_url,
            settings,
            session_factory=session_factory,
        ),
        events_topic_publisher=_topic_or_noop(
            settings.ip_events_topic_arn,
            settings,
            session_factory=session_factory,
        ),
    )


def create_ip_dp_outbox_publisher(
    settings: IpEngineSettings,
    *,
    session_factory: SessionScopeFactory | None = None,
) -> EventTypeOutboxRouter:
    """Creates the production IP Data Plane outbox publisher router from IpEngineSettings."""
    return build_ip_dp_outbox_router(
        orchestrator_realtime_publisher=_queue_or_noop(
            settings.ip_orchestrator_realtime_queue_url,
            settings,
            session_factory=session_factory,
        ),
        orchestrator_bulk_publisher=_queue_or_noop(
            settings.ip_orchestrator_bulk_queue_url,
            settings,
            session_factory=session_factory,
        ),
        delivery_realtime_publisher=_queue_or_noop(
            settings.ip_delivery_realtime_queue_url,
            settings,
            session_factory=session_factory,
        ),
        delivery_bulk_publisher=_queue_or_noop(
            settings.ip_delivery_bulk_queue_url,
            settings,
            session_factory=session_factory,
        ),
        notification_publisher=_queue_or_noop(
            settings.notification_queue_url,
            settings,
            session_factory=session_factory,
        ),
        events_topic_publisher=_topic_or_noop(
            settings.ip_events_topic_arn,
            settings,
            session_factory=session_factory,
        ),
    )


__all__ = [
    "IP_DELIVERY_DP_EVENT_TYPES",
    "IP_ORCHESTRATOR_DP_EVENT_TYPES",
    "NOTIFICATION_TRIGGERED_EVENT_TYPE",
    "build_ip_cp_outbox_router",
    "build_ip_dp_outbox_router",
    "create_ip_cp_outbox_publisher",
    "create_ip_dp_outbox_publisher",
]
