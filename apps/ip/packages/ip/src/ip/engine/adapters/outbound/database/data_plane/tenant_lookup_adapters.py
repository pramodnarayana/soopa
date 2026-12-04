"""Tenant-aware adapters for ReplicaLookup and NotificationOutbox."""

from __future__ import annotations

import structlog
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.ports.outbound.notification_outbox_port import NotificationOutboxPort
from ip.engine.ports.outbound.replica_lookup_port import ReplicaLookupPort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort
from seedwork.domain.types import JsonDict
from seedwork.events import EventEnvelope

logger = structlog.get_logger(__name__)


class TenantAwareReplicaLookupAdapter(ReplicaLookupPort):
    """Adapter fulfilling ReplicaLookupPort by querying and persisting snapshots on the tenant shard."""

    def __init__(self, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._provider = uow_provider

    async def get_by_key(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
        record_key: str,
    ) -> ReplicaRecord | None:
        shard_info_res = await self._provider.resolve_shard_info(tenant_id)
        if shard_info_res.is_err:
            err_msg = shard_info_res.unwrap_err().message
            logger.error(
                "tenant_aware_replica_lookup.shard_resolution_failed",
                tenant_id=tenant_id,
                error=err_msg,
            )
            raise RuntimeError(f"Cannot resolve physical shard for tenant '{tenant_id}': {err_msg}")
        shard_id, shard_dsn = shard_info_res.unwrap()
        async with self._provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            return await uow.replica_records.get_by_key(
                tenant_id=tenant_id,
                connection_id=connection_id,
                stream=stream,
                record_key=record_key,
            )

    async def get_latest_by_stream_key(
        self,
        tenant_id: str,
        stream: str,
        record_key: str,
    ) -> ReplicaRecord | None:
        shard_info_res = await self._provider.resolve_shard_info(tenant_id)
        if shard_info_res.is_err:
            err_msg = shard_info_res.unwrap_err().message
            logger.error(
                "tenant_aware_replica_lookup.shard_resolution_failed",
                tenant_id=tenant_id,
                error=err_msg,
            )
            raise RuntimeError(f"Cannot resolve physical shard for tenant '{tenant_id}': {err_msg}")
        shard_id, shard_dsn = shard_info_res.unwrap()
        async with self._provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            return await uow.replica_records.get_latest_by_stream_key(
                tenant_id=tenant_id,
                stream=stream,
                record_key=record_key,
            )

    async def upsert_snapshot(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        record_key: str,
        data: JsonDict,
        trace_id: str,
        correlation_id: str | None = None,
    ) -> ReplicaRecord:
        shard_info_res = await self._provider.resolve_shard_info(tenant_id)
        if shard_info_res.is_err:
            err_msg = shard_info_res.unwrap_err().message
            logger.error(
                "tenant_aware_replica_lookup.shard_resolution_failed",
                tenant_id=tenant_id,
                error=err_msg,
            )
            raise RuntimeError(f"Cannot resolve physical shard for tenant '{tenant_id}': {err_msg}")
        shard_id, shard_dsn = shard_info_res.unwrap()
        async with self._provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            existing = (
                await uow.replica_records.get_by_key(
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    stream=stream,
                    record_key=record_key,
                )
                if connection_id
                else await uow.replica_records.get_latest_by_stream_key(
                    tenant_id=tenant_id,
                    stream=stream,
                    record_key=record_key,
                )
            )
            if existing is not None:
                merged = {**existing.data, **data}
                existing.update_snapshot(
                    new_data=merged,
                    trace_id=trace_id,
                    correlation_id=correlation_id,
                )
                # Suppress recursive REPLICA_RECORD_CHANGED emission for state-projection updates.
                existing.clear_domain_events()
                await uow.replica_records.save(existing)
                await uow.commit()
                return existing

            created = ReplicaRecord.create(
                tenant_id=tenant_id,
                connection_id=connection_id or "state",
                stream=stream,
                record_key=record_key,
                primary_key_values=(record_key,),
                data=dict(data),
                trace_id=trace_id,
                correlation_id=correlation_id,
            )
            created.clear_domain_events()
            await uow.replica_records.save(created)
            await uow.commit()
            return created


class TenantAwareNotificationOutboxAdapter(NotificationOutboxPort):
    """Adapter fulfilling NotificationOutboxPort by staging Stage-1 notification envelopes to the tenant shard outbox."""

    def __init__(self, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._provider = uow_provider

    async def publish_envelope(self, envelope: EventEnvelope) -> None:
        tenant_id = envelope.tenant_id
        if not tenant_id:
            raise ValueError("Cannot stage notification envelope without tenant_id.")
        shard_info_res = await self._provider.resolve_shard_info(tenant_id)
        if shard_info_res.is_err:
            err_msg = shard_info_res.unwrap_err().message
            logger.error(
                "tenant_aware_notification_outbox.shard_resolution_failed",
                tenant_id=tenant_id,
                error=err_msg,
            )
            raise RuntimeError(f"Cannot resolve physical shard for tenant '{tenant_id}': {err_msg}")
        shard_id, shard_dsn = shard_info_res.unwrap()
        async with self._provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            await uow.stage_outbox_envelope(envelope)
            await uow.commit()


__all__ = [
    "TenantAwareNotificationOutboxAdapter",
    "TenantAwareReplicaLookupAdapter",
]
