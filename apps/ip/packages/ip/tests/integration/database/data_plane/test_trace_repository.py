"""Narrow Integration Tests for SqlAlchemyTraceRepository and GetIpTraceUseCase against real PostgreSQL."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from database.types import TenantSession
from ip.engine.application.use_cases.records.payload_hydrator import WirePayloadHydrator
from ip.engine.application.use_cases.trace.get_ip_trace_use_case import (
    GetIpTraceUseCase,
)
from ip.engine.bootstrap.container import create_ip_data_plane_uow
from ip.engine.domain.constants import REDACTED_SECRET_VALUE
from ip.engine.domain.dispatch.enums import HttpWriteOperation
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.exceptions import PayloadNotFoundError, Result
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.domain.normalization.registries import CanonicalReaderRegistry
from ip.engine.domain.replication.enums import IngestionMode
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.domain.trace.enums import IpTraceStatus
from ip.engine.ports.outbound.canonical_reader_port import CanonicalReaderPort
from ip.engine.ports.outbound.tiered_storage_port import (
    TieredStoragePort,
    TieredStorageResultDTO,
)
from seedwork.domain.types import JsonValue
from sqlalchemy import text

pytestmark = pytest.mark.integration


class _TraceStubCanonicalReader(CanonicalReaderPort):
    def __init__(self, canonical_type: str, records: list[NormalizedRecord]) -> None:
        self._canonical_type = canonical_type
        self._records = records

    @property
    def canonical_type(self) -> str:
        return self._canonical_type

    async def get_by_id(
        self, session: object, *, tenant_id: str, record_id: str
    ) -> NormalizedRecord | None:
        _ = session
        return next(
            (r for r in self._records if r.tenant_id == tenant_id and r.id == record_id),
            None,
        )

    async def get_by_ids(
        self,
        session: object,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        wanted = set(record_ids)
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and r.id in wanted
            and (connection_id is None or r.connection_id == connection_id)
        ]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> list[NormalizedRecord]:
        _ = session
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and r.source_id == source_id
            and (connection_id is None or r.connection_id == connection_id)
        ]

    async def list_latest_by_connection_chunk(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> list[NormalizedRecord]:
        _ = (session, after_source_id)
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id and r.connection_id == connection_id
        ][:limit]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        _ = (session, tenant_id, connection_id, natural_key_field, natural_keys)
        return {}

    async def list_records(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NormalizedRecord]:
        _ = session
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and (connection_id is None or r.connection_id == connection_id)
        ][offset : offset + limit]

    async def get_by_trace_id(
        self,
        session: object,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> list[NormalizedRecord]:
        _ = session
        items = [r for r in self._records if r.tenant_id == tenant_id and r.trace_id == trace_id]
        return items[:limit] if limit is not None else items


class InMemoryTieredStorageAdapter(TieredStoragePort):
    def __init__(self, blobs: dict[str, bytes]) -> None:
        self._blobs = blobs

    async def store(
        self,
        tenant_id: str,
        trace_id: str,
        payload_bytes: bytes,
        parsed_payload: JsonValue | None = None,
    ) -> TieredStorageResultDTO:
        _ = (tenant_id, trace_id, payload_bytes, parsed_payload)
        raise AssertionError("store not expected during trace read test")

    async def retrieve(self, result: TieredStorageResultDTO) -> Result[bytes, PayloadNotFoundError]:
        if result.s3_key and result.s3_key in self._blobs:
            return Result.ok(self._blobs[result.s3_key])
        return Result.err(PayloadNotFoundError(s3_key=result.s3_key, message="Missing S3 blob"))


@pytest.mark.asyncio
async def test_trace_repository_hydrates_upstream_waterfall_with_ordered_lineage(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_trace_01"
    await tenant_session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )
    root_trace_id = "ip_trc_int_root_01"
    child_trace_id = "ip_trc_int_child_01"

    storage = InMemoryTieredStorageAdapter(
        {
            "s3://ip-payloads/ten_dp_trace_01/inb_01.json": b'{"record_id":"REC-500","quantity":88.2}',
        }
    )
    canonical_store: list[NormalizedRecord] = []
    reader_registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    reader_registry.register(_TraceStubCanonicalReader("canonical.record_alpha", canonical_store))
    uow = create_ip_data_plane_uow(
        tenant_session,
        storage=storage,
        reader_registry=reader_registry,
    )

    # 1. Seed full 5-layer root trace (which fails at L5)
    inb = InboundRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_src_01",
        app_id="acme_source",
        stream_name="records_alpha",
        payload_bytes=b'{"record_id":"REC-500","quantity":88.2}',
        is_inlined=False,
        request_s3_key="s3://ip-payloads/ten_dp_trace_01/inb_01.json",
        trace_id=root_trace_id,
        correlation_id="REC-500",
        ingestion_mode=IngestionMode.PUSH_FULL,
        request_headers={"Authorization": "Bearer top-secret"},
        request_body=None,
    )
    await uow.inbound_records.save(inb)

    rep = ReplicaRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_src_01",
        stream="records_alpha",
        primary_key_values=("REC-500",),
        data={"record_id": "REC-500", "quantity": 88.2},
        source_inbound_record_id=inb.id,
        trace_id=root_trace_id,
        correlation_id="REC-500",
    )
    await uow.replica_records.save(rep)

    nrm = NormalizedRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_src_01",
        canonical_type="canonical.record_alpha",
        source_id="REC-500",
        canonical_data={"record_id": "REC-500", "metric_value": 88.2},
        trace_id=root_trace_id,
        correlation_id="REC-500",
    )
    canonical_store.append(nrm)
    await uow.normalized_records.save(nrm)
    await uow.normalization_ledger.record_entry(
        NormalizationLedgerEntry.create(
            tenant_id=tenant_id,
            replica_record_id=rep.id,
            replica_version=1,
            normalizer_id="norm.record_alpha",
            produced_canonical_refs=(
                ProducedCanonicalRef(
                    canonical_type=nrm.canonical_type,
                    record_id=nrm.id,
                    source_id=nrm.source_id,
                ),
            ),
            outcome=NormalizationOutcome.NORMALIZED,
            trace_id=root_trace_id,
            correlation_id="REC-500",
        )
    )

    gem = GlobalEntityMap.create(
        tenant_id=tenant_id,
        entity_domain="canonical.record_alpha",
        canonical_id=nrm.id,
        source_connection_id="ip_conn_src_01",
        source_entity_id="REC-500",
        dest_connection_id="ip_conn_dest_01",
        dest_entity_id="NS-INV-500",
        trace_id=root_trace_id,
        correlation_id="REC-500",
    )
    await uow.entity_maps.save(gem)

    out_root = OutboundRecord.create_pending(
        tenant_id=tenant_id,
        connection_id="ip_conn_dest_01",
        app_id="netsuite_erp",
        stream_name="invoices",
        target_url="https://api.netsuite.example.com/v1/invoices",
        http_method="POST",
        payload_bytes=b'{"record_id":"REC-500"}',
        is_inlined=True,
        trace_id=root_trace_id,
        operation=HttpWriteOperation.CREATE.value,
        correlation_id="REC-500",
        request_headers={"X-API-Key": "secret-key"},
        request_body={"record_id": "REC-500"},
    )
    out_root.mark_failed(error_message="HTTP 503 Unavailable", response_status_code=503)
    await uow.outbound_records.save(out_root)

    # 2. Seed an L5 delivery replay child trace (which only writes OutboundRecord)
    out_child = out_root.clone_for_delivery_retry(
        new_trace_id=child_trace_id,
        parent_trace_id=root_trace_id,
        original_trace_id=root_trace_id,
        replay_count=1,
        actor="ops@soopa.io",
    )
    out_child.mark_delivered(
        response_status_code=201,
        response_headers={"Content-Type": "application/json"},
        response_body={"id": "NS-INV-500"},
        duration_ms=85,
    )
    await uow.outbound_records.save(out_child)

    # 3. Verify GetIpTraceUseCase.assemble_in_uow + WirePayloadHydrator hydrate upstream L1, L2, L3 from root_trace_id + S3 payload
    child_waterfall = await GetIpTraceUseCase.assemble_in_uow(
        uow,
        tenant_id=tenant_id,
        trace_id=child_trace_id,
    )
    assert child_waterfall is not None
    await WirePayloadHydrator(storage).hydrate_trace(child_waterfall)
    assert child_waterfall.trace_id == child_trace_id
    assert child_waterfall.parent_trace_id == root_trace_id
    assert child_waterfall.original_trace_id == root_trace_id
    assert child_waterfall.replay_count == 1
    assert child_waterfall.status == IpTraceStatus.DELIVERED
    assert child_waterfall.inbound_record is not None
    assert child_waterfall.inbound_record.id == inb.id
    assert child_waterfall.inbound_record.request_headers["Authorization"] == REDACTED_SECRET_VALUE
    assert child_waterfall.inbound_record.request_body == {"record_id": "REC-500", "quantity": 88.2}
    assert len(child_waterfall.replica_records) == 1
    assert len(child_waterfall.canonical_refs) == 1
    assert len(child_waterfall.outbound_records) == 1
    assert child_waterfall.outbound_records[0].id == out_child.id

    # 4. Verify uow.traces.get_trace_lineage returns both root and child attempts in order
    lineage = await uow.traces.get_trace_lineage(tenant_id, child_trace_id)
    assert len(lineage) == 2
    assert lineage[0].trace_id == root_trace_id
    assert lineage[0].status == IpTraceStatus.FAILED
    assert lineage[0].replay_count == 0
    assert lineage[1].trace_id == child_trace_id
    assert lineage[1].status == IpTraceStatus.DELIVERED
    assert lineage[1].replay_count == 1
    assert lineage[1].primary_layer == PipelineStage.DELIVER.value

    # 5. Verify uow.traces.find_traces_by_correlation_id
    corr_results = await uow.traces.find_traces_by_correlation_id(tenant_id, "REC-500")
    assert len(corr_results) == 2
