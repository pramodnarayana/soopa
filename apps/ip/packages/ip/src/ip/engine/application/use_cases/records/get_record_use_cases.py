"""Application use cases for retrieving individual Integration Platform Data Plane records by ID."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from ip.engine.application.use_cases.records.payload_hydrator import WirePayloadHydrator
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.exceptions import IpError, RecordNotFoundError, Result
from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class GetNormalizedRecordQuery:
    tenant_id: str
    record_id: str
    canonical_type: str | None = None


class GetNormalizedRecordUseCase:
    """Use case to retrieve a single Layer 3 Normalized canonical record by ID."""

    def __init__(self, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._uow_provider = uow_provider

    async def execute(self, query: GetNormalizedRecordQuery) -> Result[NormalizedRecord, IpError]:
        bound = logger.bind(
            tenant_id=query.tenant_id,
            record_id=query.record_id,
            canonical_type=query.canonical_type,
        )
        shard_res = await self._uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error(
                "ip_get_normalized_record.shard_resolution_failed", error_code=str(err.code)
            )
            return Result.err(err)

        shard_id, shard_dsn = shard_res.unwrap()
        async with self._uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as uow:
            record = await uow.normalized_records.get_by_id(
                query.record_id,
                query.tenant_id,
                canonical_type=query.canonical_type,
            )
        if record is None:
            return Result.err(
                RecordNotFoundError.for_id(query.record_id, layer="normalized record")
            )
        return Result.ok(record)


@dataclass(frozen=True, kw_only=True)
class GetReplicaRecordQuery:
    tenant_id: str
    record_id: str


class GetReplicaRecordUseCase:
    """Use case to retrieve a single Layer 2 Replica record by ID."""

    def __init__(self, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._uow_provider = uow_provider

    async def execute(self, query: GetReplicaRecordQuery) -> Result[ReplicaRecord, IpError]:
        bound = logger.bind(tenant_id=query.tenant_id, record_id=query.record_id)
        shard_res = await self._uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("ip_get_replica_record.shard_resolution_failed", error_code=str(err.code))
            return Result.err(err)

        shard_id, shard_dsn = shard_res.unwrap()
        async with self._uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as uow:
            record = await uow.replica_records.get_by_id(
                tenant_id=query.tenant_id,
                record_id=query.record_id,
            )
        if record is None:
            return Result.err(RecordNotFoundError.for_id(query.record_id, layer="replica record"))
        return Result.ok(record)


@dataclass(frozen=True, kw_only=True)
class GetInboundRecordQuery:
    tenant_id: str
    record_id: str
    hydrate_payloads: bool = False


class GetInboundRecordUseCase:
    """Use case to retrieve a single Layer 1 Inbound wire record by ID."""

    def __init__(
        self,
        uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        *,
        tiered_storage: TieredStoragePort | None = None,
    ) -> None:
        self._uow_provider = uow_provider
        self._tiered_storage = tiered_storage

    async def execute(self, query: GetInboundRecordQuery) -> Result[InboundRecord, IpError]:
        bound = logger.bind(tenant_id=query.tenant_id, record_id=query.record_id)
        shard_res = await self._uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("ip_get_inbound_record.shard_resolution_failed", error_code=str(err.code))
            return Result.err(err)

        shard_id, shard_dsn = shard_res.unwrap()
        async with self._uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as uow:
            record = await uow.inbound_records.get_by_id(
                query.record_id,
                query.tenant_id,
            )
        if record is None:
            return Result.err(RecordNotFoundError.for_id(query.record_id, layer="inbound record"))
        if query.hydrate_payloads and self._tiered_storage is not None:
            await WirePayloadHydrator(self._tiered_storage).hydrate_inbound_records((record,))
        return Result.ok(record)


@dataclass(frozen=True, kw_only=True)
class GetOutboundRecordQuery:
    tenant_id: str
    record_id: str
    hydrate_payloads: bool = False


class GetOutboundRecordUseCase:
    """Use case to retrieve a single Layer 5 Outbound delivery record by ID."""

    def __init__(
        self,
        uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        *,
        tiered_storage: TieredStoragePort | None = None,
    ) -> None:
        self._uow_provider = uow_provider
        self._tiered_storage = tiered_storage

    async def execute(self, query: GetOutboundRecordQuery) -> Result[OutboundRecord, IpError]:
        bound = logger.bind(tenant_id=query.tenant_id, record_id=query.record_id)
        shard_res = await self._uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("ip_get_outbound_record.shard_resolution_failed", error_code=str(err.code))
            return Result.err(err)

        shard_id, shard_dsn = shard_res.unwrap()
        async with self._uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as uow:
            record = await uow.outbound_records.get_by_id(
                query.record_id,
                query.tenant_id,
            )
        if record is None:
            return Result.err(RecordNotFoundError.for_id(query.record_id, layer="outbound record"))
        if query.hydrate_payloads and self._tiered_storage is not None:
            await WirePayloadHydrator(self._tiered_storage).hydrate_outbound_records((record,))
        return Result.ok(record)


__all__ = [
    "GetInboundRecordQuery",
    "GetInboundRecordUseCase",
    "GetNormalizedRecordQuery",
    "GetNormalizedRecordUseCase",
    "GetOutboundRecordQuery",
    "GetOutboundRecordUseCase",
    "GetReplicaRecordQuery",
    "GetReplicaRecordUseCase",
]
