"""Unit tests for WirePayloadHydrator and GetReplicaRecordUseCase."""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from helpers.trace_fakes import InMemoryDataPlaneUoW, InMemoryDataPlaneUoWProvider
from ip.engine.application.use_cases.records.get_record_use_cases import (
    GetReplicaRecordQuery,
    GetReplicaRecordUseCase,
)
from ip.engine.application.use_cases.records.payload_hydrator import (
    MAX_INBOUND_AGGREGATE_BYTES,
    WirePayloadHydrator,
)
from ip.engine.domain.exceptions import PayloadNotFoundError, Result
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.ports.outbound.tiered_storage_port import (
    TieredStoragePort,
    TieredStorageResultDTO,
)
from seedwork.domain.types import JsonValue


class _StubTieredStorage(TieredStoragePort):
    def __init__(self, blobs: Mapping[str, bytes]) -> None:
        self._blobs = dict(blobs)

    async def store(
        self,
        tenant_id: str,
        trace_id: str,
        payload_bytes: bytes,
        parsed_payload: JsonValue | None = None,
    ) -> TieredStorageResultDTO:
        _ = (tenant_id, trace_id, payload_bytes, parsed_payload)
        raise AssertionError("store not expected")

    async def retrieve(self, result: TieredStorageResultDTO) -> Result[bytes, PayloadNotFoundError]:
        if result.s3_key and result.s3_key in self._blobs:
            return Result.ok(self._blobs[result.s3_key])
        return Result.err(PayloadNotFoundError(s3_key=result.s3_key, message="missing"))


def _make_offloaded_inbound(record_id: str, s3_key: str, *, size_bytes: int) -> InboundRecord:
    rec = InboundRecord.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        app_id="acme_source",
        stream_name="orders",
        payload_bytes=b"{}",
        is_inlined=False,
        request_s3_key=s3_key,
        request_body=None,
        trace_id="trc_hyd_01",
    )
    rec.id = record_id
    rec.request_size_bytes = size_bytes
    return rec


@pytest.mark.asyncio
async def test_wire_payload_hydrator_enforces_inbound_aggregate_byte_cap() -> None:
    storage = _StubTieredStorage(
        {
            "s3://bucket/1.json": b'{"ok": 1}',
            "s3://bucket/2.json": b'{"ok": 2}',
        }
    )
    rec1 = _make_offloaded_inbound(
        "inb_1", "s3://bucket/1.json", size_bytes=MAX_INBOUND_AGGREGATE_BYTES
    )
    rec2 = _make_offloaded_inbound("inb_2", "s3://bucket/2.json", size_bytes=1)

    await WirePayloadHydrator(storage).hydrate_inbound_records([rec1, rec2])

    assert rec1.request_body == {"ok": 1}
    assert rec2.request_body is None


@pytest.mark.asyncio
async def test_wire_payload_hydrator_wraps_non_dict_json_payloads() -> None:
    storage = _StubTieredStorage({"s3://bucket/list.json": b"[1, 2, 3]"})
    rec = _make_offloaded_inbound("inb_list", "s3://bucket/list.json", size_bytes=9)

    await WirePayloadHydrator(storage).hydrate_inbound_records([rec])

    assert rec.request_body == {"_value": [1, 2, 3]}


@pytest.mark.asyncio
async def test_wire_payload_hydrator_handles_missing_blob_gracefully() -> None:
    storage = _StubTieredStorage({})
    rec = _make_offloaded_inbound("inb_missing", "s3://bucket/absent.json", size_bytes=10)

    await WirePayloadHydrator(storage).hydrate_inbound_records([rec])

    assert rec.request_body is None


@pytest.mark.asyncio
async def test_get_replica_record_use_case_passes_tenant_before_record_id() -> None:
    uow = InMemoryDataPlaneUoW()
    rep = ReplicaRecord.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        stream="orders",
        primary_key_values=("ORD-1",),
        data={"id": "ORD-1"},
        source_inbound_record_id="inb_01",
        trace_id="trc_01",
    )
    await uow.replica_records.save(rep)

    uc = GetReplicaRecordUseCase(uow_provider=InMemoryDataPlaneUoWProvider(uow))
    res = await uc.execute(GetReplicaRecordQuery(tenant_id="ten_01", record_id=rep.id))

    assert res.is_ok
    assert res.unwrap().id == rep.id
    assert res.unwrap().tenant_id == "ten_01"
