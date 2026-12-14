"""Application use-case unit tests for EDI Trace Waterfall, Lineage, Stage Listings, Explorer, and Stage Replay."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from database.outbox_serializer import serialize_domain_event
from seedwork.domain.types import JsonValue
from seedwork.events import EventEnvelope
from seedwork.utils import generate_id
from strace.domain import TraceEvent
from strace.testing import InMemoryTraceRepository

from edi.application.use_cases.replay.bulk_replay_stage_use_case import (
    BulkReplayStageCommand,
    BulkReplayStageUseCase,
)
from edi.application.use_cases.replay.modify_and_replay_use_case import (
    ModifyAndReplayCommand,
    ModifyAndReplayUseCase,
)
from edi.application.use_cases.replay.replay_stage_use_case import (
    ReplayStageCommand,
    ReplayStageUseCase,
)
from edi.application.use_cases.replay.stage_replay_processor import (
    build_default_edi_stage_replay_processors,
)
from edi.application.use_cases.trace.get_edi_trace_lineage_use_case import (
    GetEdiTraceLineageQuery,
    GetEdiTraceLineageUseCase,
)
from edi.application.use_cases.trace.get_edi_trace_use_case import (
    GetEdiTraceQuery,
    GetEdiTraceUseCase,
)
from edi.application.use_cases.trace.list_transactions_use_case import (
    ListTransactionsQuery,
    ListTransactionsUseCase,
)
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiTraceEventType
from edi.domain.exceptions import EdiErrorCode
from edi.domain.routing.enums import Direction, EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import (
    EditReplayPayloadFormat,
    MessageStatus,
    OutboundPayloadFormat,
    RecordStatus,
    ReplayCheckpoint,
    ReplayMode,
)
from edi.domain.transaction.gateway_receipt import ApiGatewayReceipt
from edi.domain.transaction.summary import (
    TransactionOverallStatus,
    TransactionStageState,
    TransactionSummary,
)
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import (
    FakeAckReceiptRepository,
    FakeTransactionQueryRepository,
)


async def _drain_events(
    model: EdiMessage | EdiJson | BusinessJson,
    outbox_events: list[dict[str, object]],
    trace_repo: InMemoryTraceRepository,
) -> list[EventEnvelope]:
    envelopes: list[EventEnvelope] = []
    for e in model.domain_events:
        event_type = e.event_name
        payload = serialize_domain_event(e)
        key = e.idempotency_key
        env = EventEnvelope(
            id=str(uuid.uuid4()),
            source="test",
            tenant_id=model.tenant_id,
            event_type=event_type,
            payload=payload,
            idempotency_key=key,
        )
        envelopes.append(env)
        outbox_events.append(
            {
                "tenant_id": model.tenant_id,
                "event_type": event_type,
                "payload": payload,
                "key": key,
            }
        )
    for t_event in model.trace_events:
        await trace_repo.save_trace_event(t_event)
    model.clear_domain_events()
    model.clear_trace_events()
    return envelopes


class FakeEdiMessageRepository:
    def __init__(
        self,
        outbox_events: list[dict[str, object]],
        trace_repo: InMemoryTraceRepository,
    ) -> None:
        self._models: dict[str, EdiMessage] = {}
        self._ordered_list: list[EdiMessage] = []
        self._storage_blobs: dict[str, str] = {}
        self.list_by_original_trace_id_calls = 0
        self.outbox_events = outbox_events
        self._trace_repo = trace_repo

    def seed(self, model: EdiMessage) -> None:
        self._models[model.id] = model
        self._ordered_list.append(model)

    def seed_storage_blob(self, storage_uri: str, content: str) -> None:
        self._storage_blobs[storage_uri] = content

    async def get_edi_message(
        self, trace_id: str, tenant_id: str | None = None
    ) -> EdiMessage | None:
        for model in self._models.values():
            if model.trace_id == trace_id and (tenant_id is None or model.tenant_id == tenant_id):
                if model.storage_uri and model.storage_uri in self._storage_blobs:
                    return replace(model, edi_data=self._storage_blobs[model.storage_uri])
                return model
        return None

    async def get_edi_messages_by_traces(
        self, tenant_id: str, trace_ids: Sequence[str]
    ) -> Sequence[EdiMessage]:
        return [
            m for m in self._models.values() if m.tenant_id == tenant_id and m.trace_id in trace_ids
        ]

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[EdiMessage]:
        self.list_by_original_trace_id_calls += 1
        results = [
            m
            for m in self._models.values()
            if m.tenant_id == tenant_id
            and (m.original_trace_id == original_trace_id or m.trace_id == original_trace_id)
            and m.direction == direction
        ]
        return results[:limit]

    async def save(self, aggregate: EdiMessage) -> Sequence[EventEnvelope]:
        self._models[aggregate.id] = aggregate
        return await _drain_events(aggregate, self.outbox_events, self._trace_repo)

    async def flush_events(self, aggregate: EdiMessage) -> Sequence[EventEnvelope]:
        return await _drain_events(aggregate, self.outbox_events, self._trace_repo)

    async def save_all(self, aggregates: Sequence[EdiMessage]) -> Sequence[EventEnvelope]:
        envelopes: list[EventEnvelope] = []
        for agg in aggregates:
            envelopes.extend(await self.save(agg))
        return envelopes

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        for model in self._models.values():
            if model.tenant_id == tenant_id and model.trace_id in trace_ids:
                model.replay_count += 1


class FakeEdiJsonRepository:
    def __init__(
        self,
        outbox_events: list[dict[str, object]],
        trace_repo: InMemoryTraceRepository,
    ) -> None:
        self._models: dict[str, EdiJson] = {}
        self._storage_blobs: dict[str, JsonValue] = {}
        self.list_by_original_trace_id_calls = 0
        self.outbox_events = outbox_events
        self._trace_repo = trace_repo

    def seed(self, model: EdiJson) -> None:
        self._models[model.id] = model

    def seed_storage_blob(self, storage_uri: str, payload: JsonValue) -> None:
        self._storage_blobs[storage_uri] = payload

    def _hydrate(self, model: EdiJson) -> EdiJson:
        if model.storage_uri and model.storage_uri in self._storage_blobs:
            return replace(model, payload=self._storage_blobs[model.storage_uri])
        return model

    async def get_edi_json(self, trace_id: str, tenant_id: str | None = None) -> EdiJson | None:
        for model in self._models.values():
            if model.trace_id == trace_id and (tenant_id is None or model.tenant_id == tenant_id):
                return self._hydrate(model)
        return None

    async def get_edi_jsons_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[EdiJson]:
        return [
            self._hydrate(model)
            for model in self._models.values()
            if model.trace_id == trace_id and (tenant_id is None or model.tenant_id == tenant_id)
        ]

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[EdiJson]:
        self.list_by_original_trace_id_calls += 1
        results = [
            j
            for j in self._models.values()
            if j.tenant_id == tenant_id
            and (j.original_trace_id == original_trace_id or j.trace_id == original_trace_id)
            and j.direction == direction
        ]
        return results[:limit]

    async def save(self, aggregate: EdiJson) -> Sequence[EventEnvelope]:
        self._models[aggregate.id] = aggregate
        return await _drain_events(aggregate, self.outbox_events, self._trace_repo)

    async def flush_events(self, aggregate: EdiJson) -> Sequence[EventEnvelope]:
        return await _drain_events(aggregate, self.outbox_events, self._trace_repo)

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        for model in self._models.values():
            if model.tenant_id == tenant_id and model.trace_id in trace_ids:
                model.replay_count += 1


class FakeBusinessJsonRepository:
    def __init__(
        self,
        outbox_events: list[dict[str, object]],
        trace_repo: InMemoryTraceRepository,
    ) -> None:
        self._models: dict[str, BusinessJson] = {}
        self._storage_blobs: dict[str, JsonValue] = {}
        self.outbox_events = outbox_events
        self._trace_repo = trace_repo

    def seed(self, model: BusinessJson) -> None:
        self._models[model.id] = model

    def seed_storage_blob(self, storage_uri: str, payload: JsonValue) -> None:
        self._storage_blobs[storage_uri] = payload

    def _hydrate(self, model: BusinessJson) -> BusinessJson:
        if model.storage_uri and model.storage_uri in self._storage_blobs:
            raw = self._storage_blobs[model.storage_uri]
            if isinstance(raw, dict):
                return replace(model, payload=raw)
        return model

    async def get_by_id(self, tenant_id: str, business_json_id: str) -> BusinessJson | None:
        model = self._models.get(business_json_id)
        if model is not None and model.tenant_id == tenant_id:
            return self._hydrate(model)
        return None

    async def get_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[BusinessJson]:
        items = [
            self._hydrate(model)
            for model in self._models.values()
            if model.trace_id == trace_id and (tenant_id is None or model.tenant_id == tenant_id)
        ]
        return sorted(items, key=lambda b: (b.doc_index, b.created_at))

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[BusinessJson]:
        results = [
            b
            for b in self._models.values()
            if b.tenant_id == tenant_id
            and (b.original_trace_id == original_trace_id or b.trace_id == original_trace_id)
            and b.direction == direction
        ]
        return results[:limit]

    async def save(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]:
        self._models[aggregate.id] = aggregate
        return await _drain_events(aggregate, self.outbox_events, self._trace_repo)

    async def flush_events(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]:
        return await _drain_events(aggregate, self.outbox_events, self._trace_repo)

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        for model in self._models.values():
            if model.tenant_id == tenant_id and model.trace_id in trace_ids:
                model.replay_count += 1


class FakeApiGatewayRepository:
    def __init__(self) -> None:
        self._receipts: dict[str, list[ApiGatewayReceipt]] = {}

    def seed(self, receipt: ApiGatewayReceipt) -> None:
        key = f"{receipt.tenant_id}:{receipt.trace_id}"
        self._receipts.setdefault(key, []).append(receipt)

    async def get_api_gateways_by_trace_id(
        self, tenant_id: str, trace_id: str
    ) -> list[ApiGatewayReceipt]:
        return list(self._receipts.get(f"{tenant_id}:{trace_id}", []))

    async def get_api_gateways_by_trace_ids(
        self, tenant_id: str, trace_ids: Sequence[str]
    ) -> dict[str, list[ApiGatewayReceipt]]:
        grouped: dict[str, list[ApiGatewayReceipt]] = {}
        for tid in trace_ids:
            items = self._receipts.get(f"{tenant_id}:{tid}", [])
            if items:
                grouped[tid] = list(items)
        return grouped


class FakeDataPlaneUnitOfWork:
    def __init__(self, trace_repo: InMemoryTraceRepository) -> None:
        self.outbox_events: list[dict[str, object]] = []
        self.traces = trace_repo
        self.edi_messages = FakeEdiMessageRepository(self.outbox_events, trace_repo)
        self.edi_jsons = FakeEdiJsonRepository(self.outbox_events, trace_repo)
        self.business_jsons = FakeBusinessJsonRepository(self.outbox_events, trace_repo)
        self.api_gateway_receipts = FakeApiGatewayRepository()
        self.ack_receipts = FakeAckReceiptRepository()
        self.transactions = FakeTransactionQueryRepository()
        self.committed = False

    async def __aenter__(self) -> FakeDataPlaneUnitOfWork:
        return self

    async def __aexit__(self, *args: object) -> None:
        _ = args

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass


class TestGetEdiTraceUseCase:
    def setup_method(self) -> None:
        self.trace_repo = InMemoryTraceRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.trace_repo)
        self.use_case = GetEdiTraceUseCase(uow=cast(DataPlaneUnitOfWorkPort, self.uow))
        self.tenant_id = generate_id(DomainIdPrefix.TENANT)

    @pytest.mark.asyncio
    async def test_returns_not_found_when_trace_missing(self) -> None:
        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="missing-trace")
        )
        assert res.is_err
        assert res.unwrap_err().code == EdiErrorCode.TRACE_NOT_FOUND

    @pytest.mark.asyncio
    async def test_returns_trace_result(self) -> None:
        now = datetime.now(UTC)
        msg = EdiMessage(
            id="msg-1",
            tenant_id=self.tenant_id,
            trace_id="trace-ok",
            connection_type="AS2",
            direction=Direction.INBOUND,
            status=RecordStatus.SUCCESS,
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_messages.seed(msg)
        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-ok")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.edi_message is not None
        assert result.edi_message.trace_id == msg.trace_id
        assert result.edi_message.direction == "INBOUND"

    @pytest.mark.asyncio
    async def test_hydrates_missing_edi_message_from_parent_trace_on_inbound_delivery_retry(
        self,
    ) -> None:
        now = datetime.now(UTC)
        parent_msg = EdiMessage(
            id="msg-parent",
            tenant_id=self.tenant_id,
            trace_id="trace-root",
            connection_type="AS2",
            direction=Direction.INBOUND,
            status=RecordStatus.TRANSFORMED,
            edi_data="ISA*00*...",
            created_at=now,
            updated_at=now,
        )
        child_json = EdiJson(
            id="json-child",
            trace_id="trace-child",
            tenant_id=self.tenant_id,
            direction=Direction.INBOUND,
            status=RecordStatus.DELIVERED,
            parent_trace_id="trace-root",
            original_trace_id="trace-root",
            replay_count=1,
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_messages.seed(parent_msg)
        self.uow.edi_jsons.seed(child_json)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-child")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.edi_message is not None
        assert result.edi_message.id == "msg-parent"
        assert len(result.edi_jsons) == 1
        assert result.edi_jsons[0].id == "json-child"

    @pytest.mark.asyncio
    async def test_hydrates_missing_edi_jsons_from_parent_trace_on_outbound_delivery_retry(
        self,
    ) -> None:
        now = datetime.now(UTC)
        parent_json = EdiJson(
            id="json-parent",
            trace_id="trace-out-root",
            tenant_id=self.tenant_id,
            direction=Direction.OUTBOUND,
            status=RecordStatus.TRANSFORMED,
            payload={"BEG03": "PO-500"},
            created_at=now,
            updated_at=now,
        )
        child_msg = EdiMessage(
            id="msg-out-child",
            tenant_id=self.tenant_id,
            trace_id="trace-out-child",
            direction=Direction.OUTBOUND,
            status=RecordStatus.DELIVERED,
            parent_trace_id="trace-out-root",
            original_trace_id="trace-out-root",
            replay_count=1,
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_jsons.seed(parent_json)
        self.uow.edi_messages.seed(child_msg)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-out-child")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.edi_message is not None
        assert result.edi_message.id == "msg-out-child"
        assert len(result.edi_jsons) == 1
        assert result.edi_jsons[0].id == "json-parent"
        assert result.overall_status == "DELIVERED"
        assert result.ingest_status == "COMPLETED"
        assert result.transform_status == "COMPLETED"
        assert result.delivery_status == "COMPLETED"
        assert result.failed_stage is None

    @pytest.mark.asyncio
    async def test_hydrates_storage_backed_parent_edi_message_on_inbound_replay(
        self,
    ) -> None:
        now = datetime.now(UTC)
        storage_uri = "s3://fake-bucket/edi/raw/msg1.edi"
        self.uow.edi_messages.seed_storage_blob(storage_uri, "ISA*00*HYDRATED_EDI~")
        parent_msg = EdiMessage(
            id="msg-parent-s3",
            tenant_id=self.tenant_id,
            trace_id="trace-s3-root",
            connection_type="AS2",
            direction=Direction.INBOUND,
            status=RecordStatus.TRANSFORMED,
            edi_data=None,
            storage_uri=storage_uri,
            original_trace_id="trace-s3-root",
            created_at=now,
            updated_at=now,
        )
        child_json = EdiJson(
            id="json-child-s3",
            trace_id="trace-s3-child",
            tenant_id=self.tenant_id,
            direction=Direction.INBOUND,
            status=RecordStatus.PENDING_DELIVERY,
            parent_trace_id="trace-s3-root",
            original_trace_id="trace-s3-root",
            replay_count=1,
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_messages.seed(parent_msg)
        self.uow.edi_jsons.seed(child_json)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-s3-child")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.edi_message is not None
        assert result.edi_message.trace_id == "trace-s3-root"
        assert result.edi_message.edi_data == "ISA*00*HYDRATED_EDI~"
        assert self.uow.edi_messages.list_by_original_trace_id_calls == 0

    @pytest.mark.asyncio
    async def test_hydrates_storage_backed_parent_edi_json_on_outbound_replay(
        self,
    ) -> None:
        now = datetime.now(UTC)
        storage_uri = "s3://fake-bucket/edi/json/doc1.json"
        self.uow.edi_jsons.seed_storage_blob(storage_uri, {"BEG": {"BEG03": "PO-9901"}})
        parent_json = EdiJson(
            id="json-parent-s3",
            trace_id="trace-out-s3-root",
            tenant_id=self.tenant_id,
            direction=Direction.OUTBOUND,
            status=RecordStatus.TRANSFORMED,
            payload=None,
            storage_uri=storage_uri,
            original_trace_id="trace-out-s3-root",
            created_at=now,
            updated_at=now,
        )
        child_msg = EdiMessage(
            id="msg-out-child-s3",
            tenant_id=self.tenant_id,
            trace_id="trace-out-s3-child",
            direction=Direction.OUTBOUND,
            status=RecordStatus.DELIVERED,
            parent_trace_id="trace-out-s3-root",
            original_trace_id="trace-out-s3-root",
            replay_count=1,
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_jsons.seed(parent_json)
        self.uow.edi_messages.seed(child_msg)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-out-s3-child")
        )
        assert res.is_ok
        result = res.unwrap()
        assert len(result.edi_jsons) == 1
        assert result.edi_jsons[0].trace_id == "trace-out-s3-root"
        assert result.edi_jsons[0].payload == {"BEG": {"BEG03": "PO-9901"}}
        assert self.uow.edi_jsons.list_by_original_trace_id_calls == 0

    @pytest.mark.asyncio
    async def test_hydrates_storage_backed_multi_hop_ancestor_edi_message(
        self,
    ) -> None:
        now = datetime.now(UTC)
        storage_uri = "s3://fake-bucket/edi/raw/multi_hop.edi"
        self.uow.edi_messages.seed_storage_blob(storage_uri, "ISA*00*AUTHORITATIVE_S3~")
        root_msg = EdiMessage(
            id="msg-multi-root",
            tenant_id=self.tenant_id,
            trace_id="trace-multi-root",
            connection_type="AS2",
            direction=Direction.INBOUND,
            status=RecordStatus.TRANSFORMED,
            edi_data="ISA*00*STALE_PREVIEW~",
            storage_uri=storage_uri,
            original_trace_id="trace-multi-root",
            created_at=now,
            updated_at=now,
        )
        hop1_json = EdiJson(
            id="json-multi-hop1",
            trace_id="trace-multi-hop1",
            tenant_id=self.tenant_id,
            direction=Direction.INBOUND,
            status=RecordStatus.FAILED,
            parent_trace_id="trace-multi-root",
            original_trace_id="trace-multi-root",
            replay_count=1,
            created_at=now + timedelta(seconds=1),
            updated_at=now + timedelta(seconds=1),
        )
        hop2_json = EdiJson(
            id="json-multi-hop2",
            trace_id="trace-multi-hop2",
            tenant_id=self.tenant_id,
            direction=Direction.INBOUND,
            status=RecordStatus.DELIVERED,
            parent_trace_id="trace-multi-hop1",
            original_trace_id="trace-multi-root",
            replay_count=2,
            created_at=now + timedelta(seconds=2),
            updated_at=now + timedelta(seconds=2),
        )
        self.uow.edi_messages.seed(root_msg)
        self.uow.edi_jsons.seed(hop1_json)
        self.uow.edi_jsons.seed(hop2_json)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-multi-hop2")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.edi_message is not None
        assert result.edi_message.trace_id == "trace-multi-root"
        assert result.edi_message.edi_data == "ISA*00*AUTHORITATIVE_S3~"
        assert self.uow.edi_messages.list_by_original_trace_id_calls == 1

    @pytest.mark.asyncio
    async def test_hydrates_storage_backed_multi_hop_ancestor_edi_json(
        self,
    ) -> None:
        now = datetime.now(UTC)
        storage_uri = "s3://fake-bucket/edi/json/multi_hop.json"
        self.uow.edi_jsons.seed_storage_blob(storage_uri, {"BEG": {"BEG03": "PO-MULTI"}})
        root_json = EdiJson(
            id="json-out-multi-root",
            trace_id="trace-out-multi-root",
            tenant_id=self.tenant_id,
            direction=Direction.OUTBOUND,
            status=RecordStatus.TRANSFORMED,
            payload=None,
            storage_uri=storage_uri,
            original_trace_id="trace-out-multi-root",
            created_at=now,
            updated_at=now,
        )
        hop1_msg = EdiMessage(
            id="msg-out-multi-hop1",
            tenant_id=self.tenant_id,
            trace_id="trace-out-multi-hop1",
            direction=Direction.OUTBOUND,
            status=RecordStatus.FAILED,
            parent_trace_id="trace-out-multi-root",
            original_trace_id="trace-out-multi-root",
            replay_count=1,
            created_at=now + timedelta(seconds=1),
            updated_at=now + timedelta(seconds=1),
        )
        hop2_msg = EdiMessage(
            id="msg-out-multi-hop2",
            tenant_id=self.tenant_id,
            trace_id="trace-out-multi-hop2",
            direction=Direction.OUTBOUND,
            status=RecordStatus.DELIVERED,
            parent_trace_id="trace-out-multi-hop1",
            original_trace_id="trace-out-multi-root",
            replay_count=2,
            created_at=now + timedelta(seconds=2),
            updated_at=now + timedelta(seconds=2),
        )
        self.uow.edi_jsons.seed(root_json)
        self.uow.edi_messages.seed(hop1_msg)
        self.uow.edi_messages.seed(hop2_msg)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-out-multi-hop2")
        )
        assert res.is_ok
        result = res.unwrap()
        assert len(result.edi_jsons) == 1
        assert result.edi_jsons[0].trace_id == "trace-out-multi-root"
        assert result.edi_jsons[0].payload == {"BEG": {"BEG03": "PO-MULTI"}}
        assert self.uow.edi_jsons.list_by_original_trace_id_calls == 1

    @pytest.mark.asyncio
    async def test_skips_lineage_batch_scan_for_untransformed_root_trace(self) -> None:
        now = datetime.now(UTC)
        root_msg = EdiMessage(
            id="msg-root-only",
            tenant_id=self.tenant_id,
            trace_id="trace-root-only",
            connection_type="AS2",
            direction=Direction.INBOUND,
            status=RecordStatus.RECEIVED,
            edi_data="ISA*00*PENDING~",
            original_trace_id="trace-root-only",
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_messages.seed(root_msg)

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-root-only")
        )
        assert res.is_ok
        assert self.uow.edi_messages.list_by_original_trace_id_calls == 0
        assert self.uow.edi_jsons.list_by_original_trace_id_calls == 0

    @pytest.mark.asyncio
    async def test_derives_pipeline_state_and_uses_latest_webhook_outcome(self) -> None:
        now = datetime.now(UTC)
        msg = EdiMessage(
            id="msg-in-gw",
            trace_id="trace-in-gw",
            tenant_id=self.tenant_id,
            direction=Direction.INBOUND,
            status=RecordStatus.TRANSFORMED,
            created_at=now,
            updated_at=now,
        )
        json_rec = EdiJson(
            id="json-in-gw",
            trace_id="trace-in-gw",
            tenant_id=self.tenant_id,
            direction=Direction.INBOUND,
            status=RecordStatus.DELIVERED,
            created_at=now,
            updated_at=now,
        )
        self.uow.edi_messages.seed(msg)
        self.uow.edi_jsons.seed(json_rec)
        self.uow.api_gateway_receipts.seed(
            ApiGatewayReceipt(
                id="gw-old-fail",
                tenant_id=self.tenant_id,
                trace_id="trace-in-gw",
                direction=EdiDirection.INBOUND,
                status=RecordStatus.FAILED,
                http_status_code=503,
                error_code="HTTP_503",
                created_at=now,
                updated_at=now,
            )
        )
        self.uow.api_gateway_receipts.seed(
            ApiGatewayReceipt(
                id="gw-latest-ok",
                tenant_id=self.tenant_id,
                trace_id="trace-in-gw",
                direction=EdiDirection.INBOUND,
                status=RecordStatus.SUCCESS,
                http_status_code=200,
                created_at=now + timedelta(seconds=5),
                updated_at=now + timedelta(seconds=5),
            )
        )

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-in-gw")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.overall_status == "DELIVERED"
        assert result.delivery_status == "COMPLETED"
        assert result.failed_stage is None
        assert result.error_code is None
        assert result.status_message is None

    @pytest.mark.asyncio
    async def test_outbound_child_trace_does_not_inherit_parent_edi_message(self) -> None:
        now = datetime.now(UTC)
        self.uow.edi_messages.seed(
            EdiMessage(
                id="msg-out-parent",
                tenant_id=self.tenant_id,
                trace_id="trace-out-parent",
                original_trace_id="trace-out-parent",
                direction=EdiDirection.OUTBOUND,
                status=MessageStatus.DELIVERED,
                edi_data="ISA*PARENT~",
                created_at=now,
                updated_at=now,
            )
        )
        self.uow.business_jsons.seed(
            BusinessJson(
                id="biz-out-child",
                tenant_id=self.tenant_id,
                trace_id="trace-out-child",
                parent_trace_id="trace-out-parent",
                original_trace_id="trace-out-parent",
                direction=Direction.OUTBOUND,
                doc_index=0,
                document_type="load_tender",
                schema_version="1.0",
                status=MessageStatus.RECEIVED,
                payload={"document_type": "load_tender", "shipment_id": "SHP-CHILD"},
                created_at=now,
                updated_at=now,
            )
        )

        res = await self.use_case.execute(
            GetEdiTraceQuery(tenant_id=self.tenant_id, trace_id="trace-out-child")
        )
        assert res.is_ok
        result = res.unwrap()
        assert result.edi_message is None
        assert len(result.business_jsons) == 1
        assert result.overall_status == "IN_PROGRESS"


class TestReplayStageUseCase:
    def setup_method(self) -> None:
        self.trace_repo = InMemoryTraceRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.trace_repo)
        self.use_case = ReplayStageUseCase(
            uow=cast(DataPlaneUnitOfWorkPort, self.uow),
            stage_processors=build_default_edi_stage_replay_processors(),
        )
        self.tenant_id = generate_id(DomainIdPrefix.TENANT)

    @pytest.mark.asyncio
    async def test_returns_not_found_when_stage_records_missing(self) -> None:
        tx_res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="missing-trace",
                checkpoint=ReplayCheckpoint.TRANSFORM,
                actor="USER",
            )
        )
        assert tx_res.is_err
        assert tx_res.unwrap_err().code == EdiErrorCode.TRACE_NOT_FOUND

        del_res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="missing-trace",
                checkpoint=ReplayCheckpoint.DELIVERY,
                actor="USER",
            )
        )
        assert del_res.is_err
        assert del_res.unwrap_err().code == EdiErrorCode.TRACE_NOT_FOUND

    @pytest.mark.asyncio
    async def test_queues_replay_event_to_transactional_outbox_for_valid_trace(self) -> None:
        model = EdiMessage(
            id="msg-1",
            tenant_id=self.tenant_id,
            trace_id="t-001",
            direction=Direction.INBOUND,
            status=RecordStatus.SUCCESS,
        )
        json_model = EdiJson(
            id="json-1",
            tenant_id=self.tenant_id,
            trace_id="t-001",
            direction=Direction.INBOUND,
            status=RecordStatus.SUCCESS,
            payload={"data": "test"},
        )
        self.uow.edi_messages.seed(model)
        self.uow.edi_jsons.seed(json_model)
        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="t-001",
                checkpoint=ReplayCheckpoint.DELIVERY,
                actor="USER",
            )
        )
        assert res.is_ok
        assert self.uow.committed is True
        assert len(self.uow.outbox_events) == 1
        event = self.uow.outbox_events[0]
        assert event["event_type"] == "DELIVERY_REQUESTED"

    @pytest.mark.asyncio
    async def test_replay_event_includes_trace_id_and_unique_idempotency_key(self) -> None:
        model = EdiMessage(
            id="msg-1",
            tenant_id=self.tenant_id,
            trace_id="t-002",
            direction=Direction.INBOUND,
            status=RecordStatus.SUCCESS,
        )
        self.uow.edi_messages.seed(model)
        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="t-002",
                checkpoint=ReplayCheckpoint.TRANSFORM,
                actor="USER",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        payload = self.uow.outbox_events[0]["payload"]
        assert isinstance(payload, dict)
        assert payload["trace_id"] == new_trace_id
        assert self.uow.outbox_events[0]["key"] is not None

    @pytest.mark.asyncio
    async def test_inbound_transform_replay_clones_message_only_with_received_status(self) -> None:
        msg = EdiMessage(
            id="msg-in-1",
            tenant_id=self.tenant_id,
            trace_id="trace-in-1",
            original_trace_id="trace-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            edi_data="RAW_EDI_DATA",
        )
        json_record = EdiJson(
            id="json-in-1",
            tenant_id=self.tenant_id,
            trace_id="trace-in-1",
            original_trace_id="trace-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            payload={"test": "data"},
        )
        self.uow.edi_messages.seed(msg)
        self.uow.edi_jsons.seed(json_record)

        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="trace-in-1",
                checkpoint=ReplayCheckpoint.TRANSFORM,
                actor="USER",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        assert new_trace_id != "trace-in-1"

        cloned_msg = await self.uow.edi_messages.get_edi_message(new_trace_id)
        assert cloned_msg is not None
        assert cloned_msg.status == MessageStatus.RECEIVED
        assert cloned_msg.original_trace_id == "trace-in-1"
        assert cloned_msg.parent_trace_id == "trace-in-1"
        assert cloned_msg.replay_count == 1

        event = self.uow.outbox_events[0]
        assert event["event_type"] == "TRANSFORMATION_REQUESTED"

        cloned_json = await self.uow.edi_jsons.get_edi_json(new_trace_id)
        assert cloned_json is None

    @pytest.mark.asyncio
    async def test_inbound_deliver_replay_clones_json_only_with_pending_delivery_status(
        self,
    ) -> None:
        msg = EdiMessage(
            id="msg-in-1",
            tenant_id=self.tenant_id,
            trace_id="trace-in-1",
            original_trace_id="trace-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            edi_data="RAW_EDI_DATA",
        )
        json_record = EdiJson(
            id="json-in-1",
            tenant_id=self.tenant_id,
            trace_id="trace-in-1",
            original_trace_id="trace-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.FAILED,
            payload={"test": "data"},
        )
        self.uow.edi_messages.seed(msg)
        self.uow.edi_jsons.seed(json_record)

        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="trace-in-1",
                checkpoint=ReplayCheckpoint.DELIVERY,
                actor="USER",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        assert new_trace_id != "trace-in-1"

        cloned_json = await self.uow.edi_jsons.get_edi_json(new_trace_id)
        assert cloned_json is not None
        assert cloned_json.status == MessageStatus.PENDING_DELIVERY
        assert cloned_json.original_trace_id == "trace-in-1"
        assert cloned_json.parent_trace_id == "trace-in-1"
        assert cloned_json.replay_count == 1

        event = self.uow.outbox_events[0]
        assert event["event_type"] == "DELIVERY_REQUESTED"

        cloned_msg = await self.uow.edi_messages.get_edi_message(new_trace_id)
        assert cloned_msg is None

    @pytest.mark.asyncio
    async def test_outbound_transform_replay_clones_json_only_with_received_status(self) -> None:
        json_record = EdiJson(
            id="json-out-1",
            tenant_id=self.tenant_id,
            trace_id="trace-out-1",
            original_trace_id="trace-out-1",
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.FAILED,
            payload={"order": 123},
        )
        self.uow.edi_jsons.seed(json_record)

        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="trace-out-1",
                checkpoint=ReplayCheckpoint.TRANSFORM,
                actor="USER",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        assert new_trace_id != "trace-out-1"

        cloned_json = await self.uow.edi_jsons.get_edi_json(new_trace_id)
        assert cloned_json is not None
        assert cloned_json.status == MessageStatus.RECEIVED
        assert cloned_json.original_trace_id == "trace-out-1"
        assert cloned_json.parent_trace_id == "trace-out-1"
        assert cloned_json.replay_count == 1

        event = self.uow.outbox_events[0]
        assert event["event_type"] == "TRANSFORMATION_REQUESTED"

        cloned_msg = await self.uow.edi_messages.get_edi_message(new_trace_id)
        assert cloned_msg is None

    @pytest.mark.asyncio
    async def test_outbound_deliver_replay_clones_message_only_with_pending_delivery_status(
        self,
    ) -> None:
        json_record = EdiJson(
            id="json-out-1",
            tenant_id=self.tenant_id,
            trace_id="trace-out-1",
            original_trace_id="trace-out-1",
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.TRANSFORMED,
            payload={"order": 123},
        )
        msg = EdiMessage(
            id="msg-out-1",
            tenant_id=self.tenant_id,
            trace_id="trace-out-1",
            original_trace_id="trace-out-1",
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.FAILED,
            edi_data="ISA*...",
        )
        self.uow.edi_jsons.seed(json_record)
        self.uow.edi_messages.seed(msg)

        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="trace-out-1",
                checkpoint=ReplayCheckpoint.DELIVERY,
                actor="USER",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        assert new_trace_id != "trace-out-1"

        cloned_msg = await self.uow.edi_messages.get_edi_message(new_trace_id)
        assert cloned_msg is not None
        assert cloned_msg.status == MessageStatus.PENDING_DELIVERY
        assert cloned_msg.original_trace_id == "trace-out-1"
        assert cloned_msg.parent_trace_id == "trace-out-1"
        assert cloned_msg.replay_count == 1

        event = self.uow.outbox_events[0]
        assert event["event_type"] == "DELIVERY_REQUESTED"

    @pytest.mark.asyncio
    async def test_replay_resolves_parent_stage_when_replaying_from_partial_child_trace(
        self,
    ) -> None:
        root_msg = EdiMessage(
            id="msg-in-root",
            tenant_id=self.tenant_id,
            trace_id="trace-in-root",
            original_trace_id="trace-in-root",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            edi_data="ISA*00*...",
        )
        child_json = EdiJson(
            id="json-in-child",
            tenant_id=self.tenant_id,
            trace_id="trace-in-child",
            parent_trace_id="trace-in-root",
            original_trace_id="trace-in-root",
            replay_count=1,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.FAILED,
            payload={"po": "1"},
        )
        self.uow.edi_messages.seed(root_msg)
        self.uow.edi_jsons.seed(child_json)

        res = await self.use_case.execute(
            ReplayStageCommand(
                tenant_id=self.tenant_id,
                trace_id="trace-in-child",
                checkpoint=ReplayCheckpoint.TRANSFORM,
                actor="USER",
            )
        )
        assert res.is_ok
        replayed_trace = res.unwrap().new_trace_id
        cloned_msg = await self.uow.edi_messages.get_edi_message(replayed_trace)
        assert cloned_msg is not None
        assert cloned_msg.original_trace_id == "trace-in-root"


class TestGetEdiTraceLineageUseCase:
    def setup_method(self) -> None:
        self.trace_repo = InMemoryTraceRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.trace_repo)
        self.use_case = GetEdiTraceLineageUseCase(uow=cast(DataPlaneUnitOfWorkPort, self.uow))
        self.tenant_id = generate_id(DomainIdPrefix.TENANT)

    @pytest.mark.asyncio
    async def test_returns_empty_when_trace_missing(self) -> None:
        assert (
            await self.use_case.execute(
                GetEdiTraceLineageQuery(tenant_id=self.tenant_id, trace_id="nonexistent")
            )
            == []
        )

    @pytest.mark.asyncio
    async def test_lineage_isolation_between_inbound_and_outbound(self) -> None:
        in_msg_1 = EdiMessage(
            id="m-in-1",
            tenant_id=self.tenant_id,
            trace_id="t-in-1",
            original_trace_id="t-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.FAILED,
            replay_count=0,
        )
        in_msg_2 = EdiMessage(
            id="m-in-2",
            tenant_id=self.tenant_id,
            trace_id="t-in-2",
            original_trace_id="t-in-1",
            parent_trace_id="t-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            replay_count=1,
        )
        self.uow.edi_messages.seed(in_msg_1)
        self.uow.edi_messages.seed(in_msg_2)

        out_msg_1 = EdiMessage(
            id="m-out-1",
            tenant_id=self.tenant_id,
            trace_id="t-out-1",
            original_trace_id="t-out-1",
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.FAILED,
            replay_count=0,
        )
        self.uow.edi_messages.seed(out_msg_1)

        lineage = await self.use_case.execute(
            GetEdiTraceLineageQuery(tenant_id=self.tenant_id, trace_id="t-in-1")
        )
        assert len(lineage) == 2
        trace_ids = [item.trace_id for item in lineage]
        assert trace_ids == ["t-in-1", "t-in-2"]
        assert "t-out-1" not in trace_ids

    @pytest.mark.asyncio
    async def test_lineage_includes_downstream_delivery_replay_attempts(self) -> None:
        in_msg_1 = EdiMessage(
            id="m-in-1",
            tenant_id=self.tenant_id,
            trace_id="t-in-1",
            original_trace_id="t-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            replay_count=0,
        )
        in_json_1 = EdiJson(
            id="j-in-1",
            tenant_id=self.tenant_id,
            trace_id="t-in-1",
            original_trace_id="t-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.FAILED,
            replay_count=0,
        )
        self.uow.edi_messages.seed(in_msg_1)
        self.uow.edi_jsons.seed(in_json_1)

        in_json_2 = EdiJson(
            id="j-in-2",
            tenant_id=self.tenant_id,
            trace_id="t-in-2",
            original_trace_id="t-in-1",
            parent_trace_id="t-in-1",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            replay_count=1,
        )
        self.uow.edi_jsons.seed(in_json_2)

        lineage = await self.use_case.execute(
            GetEdiTraceLineageQuery(tenant_id=self.tenant_id, trace_id="t-in-2")
        )
        assert len(lineage) == 2
        assert lineage[0].trace_id == "t-in-1"
        assert lineage[0].replay_count == 0
        assert lineage[1].trace_id == "t-in-2"
        assert lineage[1].replay_count == 1
        assert lineage[1].status == "DELIVERED"

    @pytest.mark.asyncio
    async def test_lineage_enriches_outbound_failed_then_succeeded_attempts(self) -> None:
        orig_json = EdiJson(
            id="j-out-1",
            tenant_id=self.tenant_id,
            trace_id="t-out-1",
            original_trace_id="t-out-1",
            direction=EdiDirection.OUTBOUND,
            status=RecordStatus.TRANSFORMED,
            replay_count=0,
        )
        failed_msg = EdiMessage(
            id="m-out-1",
            tenant_id=self.tenant_id,
            trace_id="t-out-1",
            original_trace_id="t-out-1",
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.FAILED,
            error_code="AS2_BUILD_ERROR",
            status_message="AS2 key missing",
            replay_count=0,
        )
        replayed_msg = EdiMessage(
            id="m-out-2",
            tenant_id=self.tenant_id,
            trace_id="t-out-2",
            original_trace_id="t-out-1",
            parent_trace_id="t-out-1",
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            mdn_id="<mdn-200>",
            mdn_mode="SYNC",
            replay_count=1,
        )
        self.uow.edi_jsons.seed(orig_json)
        self.uow.edi_messages.seed(failed_msg)
        self.uow.edi_messages.seed(replayed_msg)
        await self.trace_repo.save_trace_event(
            TraceEvent(
                id="ev-1",
                tenant_id=self.tenant_id,
                trace_id="t-out-1",
                event_type=EdiTraceEventType.DELIVERY_FAILED.value,
                actor="DELIVERY_WORKER",
                metadata={"error": "AS2 key missing"},
            )
        )
        await self.trace_repo.save_trace_event(
            TraceEvent(
                id="ev-2",
                tenant_id=self.tenant_id,
                trace_id="t-out-2",
                event_type=EdiTraceEventType.DELIVERY_SUCCESSFUL.value,
                actor="DELIVERY_WORKER",
                metadata={"mdn_id": "<mdn-200>"},
            )
        )

        lineage = await self.use_case.execute(
            GetEdiTraceLineageQuery(tenant_id=self.tenant_id, trace_id="t-out-1")
        )
        assert len(lineage) == 2

        attempt_1, attempt_2 = lineage[0], lineage[1]
        assert attempt_1.overall_status == "FAILED"
        assert attempt_1.failed_stage == "DELIVERY"
        assert attempt_1.error_code == "AS2_BUILD_ERROR"
        assert attempt_1.status_message == "AS2 key missing"
        assert attempt_1.replay_trigger == "ORIGINAL"
        assert [ev.event_type for ev in attempt_1.events] == ["DELIVERY_FAILED"]

        assert attempt_2.overall_status == "DELIVERED"
        assert attempt_2.failed_stage is None
        assert attempt_2.replay_trigger == "DELIVERY"
        assert attempt_2.mdn_id == "<mdn-200>"
        assert attempt_2.mdn_mode == "SYNC"
        assert [ev.event_type for ev in attempt_2.events] == ["DELIVERY_SUCCESSFUL"]

    @pytest.mark.asyncio
    async def test_lineage_captures_inbound_webhook_failure_for_attempt(self) -> None:
        in_msg = EdiMessage(
            id="m-in-10",
            tenant_id=self.tenant_id,
            trace_id="t-in-10",
            original_trace_id="t-in-10",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            replay_count=0,
        )
        in_json = EdiJson(
            id="j-in-10",
            tenant_id=self.tenant_id,
            trace_id="t-in-10",
            original_trace_id="t-in-10",
            direction=EdiDirection.INBOUND,
            status=RecordStatus.FAILED,
            error_code="HTTP_502",
            replay_count=0,
        )
        self.uow.edi_messages.seed(in_msg)
        self.uow.edi_jsons.seed(in_json)
        self.uow.api_gateway_receipts.seed(
            ApiGatewayReceipt(
                id="gw-10",
                tenant_id=self.tenant_id,
                trace_id="t-in-10",
                direction=EdiDirection.INBOUND,
                status=RecordStatus.FAILED,
                http_status_code=502,
                error_code="HTTP_502",
            )
        )

        lineage = await self.use_case.execute(
            GetEdiTraceLineageQuery(tenant_id=self.tenant_id, trace_id="t-in-10")
        )
        assert len(lineage) == 1
        assert lineage[0].overall_status == "FAILED"
        assert lineage[0].failed_stage == "DELIVERY"
        assert lineage[0].http_status_code == 502
        assert lineage[0].error_code == "HTTP_502"
        assert lineage[0].status_message == "Webhook delivery failed with HTTP 502."

    @pytest.mark.asyncio
    async def test_lineage_sorts_chronologically_and_labels_modified_replay(self) -> None:
        t0 = datetime(2026, 12, 1, 5, 0, 0, tzinfo=UTC)
        orig_msg = EdiMessage(
            id="m-orig",
            tenant_id=self.tenant_id,
            trace_id="t-orig",
            original_trace_id="t-orig",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.FAILED,
            replay_count=0,
            created_at=t0,
            updated_at=t0,
        )
        replay_msg = EdiMessage(
            id="m-replay",
            tenant_id=self.tenant_id,
            trace_id="t-replay",
            original_trace_id="t-orig",
            parent_trace_id="t-orig",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.FAILED,
            replay_count=2,
            created_at=t0 + timedelta(minutes=2),
            updated_at=t0 + timedelta(minutes=2),
        )
        # Branched from t-orig later in time with lower replay_count, or created via edit
        modified_msg = EdiMessage(
            id="m-mod",
            tenant_id=self.tenant_id,
            trace_id="t-mod",
            original_trace_id="t-orig",
            parent_trace_id="t-orig",
            direction=EdiDirection.INBOUND,
            status=MessageStatus.DELIVERED,
            replay_count=0,
            created_at=t0 + timedelta(minutes=5),
            updated_at=t0 + timedelta(minutes=5),
        )
        self.uow.edi_messages.seed(orig_msg)
        self.uow.edi_messages.seed(replay_msg)
        self.uow.edi_messages.seed(modified_msg)
        self.uow.edi_jsons.seed(
            EdiJson(
                id="j-mod",
                tenant_id=self.tenant_id,
                trace_id="t-mod",
                original_trace_id="t-orig",
                direction=EdiDirection.INBOUND,
                status=RecordStatus.DELIVERED,
                replay_count=0,
                created_at=t0 + timedelta(minutes=5),
                updated_at=t0 + timedelta(minutes=5),
            )
        )
        await self.trace_repo.save_trace_event(
            TraceEvent(
                id="ev-mod",
                tenant_id=self.tenant_id,
                trace_id="t-mod",
                event_type=EdiTraceEventType.RECEIVED.value,
                actor="ops@soopa.io",
                metadata={"replay_mode": ReplayMode.MODIFIED.value, "checkpoint": "TRANSFORM"},
            )
        )

        lineage = await self.use_case.execute(
            GetEdiTraceLineageQuery(tenant_id=self.tenant_id, trace_id="t-orig")
        )
        assert [item.trace_id for item in lineage] == ["t-orig", "t-replay", "t-mod"]
        assert lineage[2].replay_trigger == "MODIFIED"


class TestModifyAndReplayUseCase:
    def setup_method(self) -> None:
        self.trace_repo = InMemoryTraceRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.trace_repo)
        self.use_case = ModifyAndReplayUseCase(uow=cast(DataPlaneUnitOfWorkPort, self.uow))
        self.tenant_id = generate_id(DomainIdPrefix.TENANT)

    @pytest.mark.asyncio
    async def test_returns_not_found_when_trace_missing(self) -> None:
        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="missing-trace",
                modified_payload="ISA*00*...",
                actor="USER",
            )
        )
        assert res.is_err
        assert res.unwrap_err().code == EdiErrorCode.TRACE_NOT_FOUND

    @pytest.mark.asyncio
    async def test_modify_inbound_edi_message_creates_received_clone_and_records_trace_events(
        self,
    ) -> None:
        msg = EdiMessage(
            id="msg-in-1",
            tenant_id=self.tenant_id,
            trace_id="trc-in-orig",
            direction=Direction.INBOUND,
            status=RecordStatus.FAILED,
            edi_data="BAD_EDI",
        )
        self.uow.edi_messages.seed(msg)

        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-in-orig",
                modified_payload="FIXED_EDI_PAYLOAD",
                actor="ops@soopa.io",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        created = await self.uow.edi_messages.get_edi_message(new_trace_id)
        assert created is not None
        assert created.edi_data == "FIXED_EDI_PAYLOAD"
        assert created.status == RecordStatus.RECEIVED
        assert created.parent_trace_id == "trc-in-orig"
        assert created.original_trace_id == "trc-in-orig"
        assert created.replay_count == 1

        old_events = await self.trace_repo.list_trace_events(self.tenant_id, "trc-in-orig")
        new_events = await self.trace_repo.list_trace_events(self.tenant_id, new_trace_id)
        assert len(old_events) == 1
        assert old_events[0].event_type == EdiTraceEventType.REPLAY_REQUESTED.value
        assert old_events[0].metadata == {
            "checkpoint": "TRANSFORM",
            "mode": "MODIFIED",
            "new_trace_id": new_trace_id,
        }
        assert len(new_events) == 1
        assert new_events[0].event_type == EdiTraceEventType.RECEIVED.value
        assert new_events[0].metadata.get("replay_mode") == ReplayMode.MODIFIED.value

    @pytest.mark.asyncio
    async def test_modify_outbound_edi_message_creates_transformed_clone_for_delivery(
        self,
    ) -> None:
        msg = EdiMessage(
            id="msg-out-1",
            tenant_id=self.tenant_id,
            trace_id="trc-out-orig",
            direction=Direction.OUTBOUND,
            status=RecordStatus.FAILED,
            edi_data="OLD_X12",
        )
        self.uow.edi_messages.seed(msg)

        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-out-orig",
                modified_payload="NEW_X12",
                actor="ops@soopa.io",
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        created = await self.uow.edi_messages.get_edi_message(new_trace_id)
        assert created is not None
        assert created.status == RecordStatus.TRANSFORMED
        assert self.uow.outbox_events[-1]["event_type"] == "DELIVERY_REQUESTED"

    @pytest.mark.asyncio
    async def test_modify_outbound_edi_json_and_rejects_invalid_or_inbound_json(
        self,
    ) -> None:
        out_json = EdiJson(
            id="json-out-1",
            tenant_id=self.tenant_id,
            trace_id="trc-json-out",
            direction=Direction.OUTBOUND,
            status=RecordStatus.FAILED,
            payload={"BEG03": "OLD"},
        )
        in_json = EdiJson(
            id="json-in-1",
            tenant_id=self.tenant_id,
            trace_id="trc-json-in",
            direction=Direction.INBOUND,
            status=RecordStatus.FAILED,
            payload={"BEG03": "OLD-IN"},
        )
        self.uow.edi_jsons.seed(out_json)
        self.uow.edi_jsons.seed(in_json)

        bad_json_res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-json-out",
                modified_payload="{invalid-json",
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.EDI_JSON,
            )
        )
        assert bad_json_res.is_err
        assert bad_json_res.unwrap_err().code == EdiErrorCode.INVALID_PAYLOAD

        out_res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-json-out",
                modified_payload='{"BEG03": "NEW"}',
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.EDI_JSON,
            )
        )
        assert out_res.is_ok
        new_out_trace = out_res.unwrap().new_trace_id
        created_out = await self.uow.edi_jsons.get_edi_json(new_out_trace)
        assert created_out is not None
        assert created_out.status == RecordStatus.RECEIVED
        assert created_out.payload == {"BEG03": "NEW"}
        assert created_out.replay_count == 1

        in_res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-json-in",
                modified_payload='{"BEG03": "NEW-IN"}',
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.EDI_JSON,
            )
        )
        assert in_res.is_err
        assert in_res.unwrap_err().code == EdiErrorCode.INVALID_PAYLOAD

    @pytest.mark.asyncio
    async def test_modify_completed_outbound_business_json_target_doc_index_with_edi_message_present(
        self,
    ) -> None:
        trace_id = "trc-completed-biz"
        self.uow.edi_messages.seed(
            EdiMessage(
                id="msg-done-1",
                tenant_id=self.tenant_id,
                trace_id=trace_id,
                direction=Direction.OUTBOUND,
                status=RecordStatus.DELIVERED,
                edi_data="ISA*00*DONE~",
            )
        )
        valid_doc_0 = {
            "schema_version": "1.0",
            "document_type": "load_tender",
            "transaction_type": "204",
            "standard": "x12",
            "shipment_id": "SHIP-0",
            "carrier_scac": "TYLV",
            "purpose": "Original",
            "application_type": "Load Tender",
            "payment_method": "Prepaid (by Seller)",
            "stops": [{"sequence": 1, "stop_type": "Load"}],
        }
        valid_doc_1 = {**valid_doc_0, "shipment_id": "SHIP-1"}
        self.uow.business_jsons.seed(
            BusinessJson(
                id="biz-out-0",
                tenant_id=self.tenant_id,
                trace_id=trace_id,
                direction=Direction.OUTBOUND,
                doc_index=0,
                document_type="load_tender",
                schema_version="1.0",
                transaction_type="204",
                standard="x12",
                trading_partner_id="tp_1",
                status=RecordStatus.DELIVERED,
                payload=valid_doc_0,
            )
        )
        self.uow.business_jsons.seed(
            BusinessJson(
                id="biz-out-1",
                tenant_id=self.tenant_id,
                trace_id=trace_id,
                direction=Direction.OUTBOUND,
                doc_index=1,
                document_type="load_tender",
                schema_version="1.0",
                transaction_type="204",
                standard="x12",
                trading_partner_id="tp_1",
                status=RecordStatus.DELIVERED,
                payload=valid_doc_1,
            )
        )

        edited_doc_1 = {**valid_doc_1, "shipment_id": "SHIP-1-FIXED"}

        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id=trace_id,
                modified_payload=json.dumps(edited_doc_1),
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.BUSINESS_JSON,
                doc_index=1,
            )
        )
        assert res.is_ok
        new_trace_id = res.unwrap().new_trace_id
        cloned = await self.uow.business_jsons.get_by_trace_id(new_trace_id, self.tenant_id)
        assert len(cloned) == 2
        assert cloned[0].payload is not None and cloned[0].payload["shipment_id"] == "SHIP-0"
        assert cloned[1].payload is not None and cloned[1].payload["shipment_id"] == "SHIP-1-FIXED"
        assert all(c.status == RecordStatus.RECEIVED for c in cloned)
        transform_events = [
            e for e in self.uow.outbox_events if e["event_type"] == "TRANSFORMATION_REQUESTED"
        ]
        assert len(transform_events) == 1
        assert (
            transform_events[0]["payload"]["source_format"]
            == OutboundPayloadFormat.BUSINESS_JSON.value
        )

    @pytest.mark.asyncio
    async def test_modify_outbound_business_json_rejects_invalid_canonical_schema(
        self,
    ) -> None:
        self.uow.business_jsons.seed(
            BusinessJson(
                id="biz-invalid-target",
                tenant_id=self.tenant_id,
                trace_id="trc-biz-invalid",
                direction=Direction.OUTBOUND,
                doc_index=0,
                document_type="load_tender",
                schema_version="1.0",
                status=RecordStatus.FAILED,
                payload={"schema_version": "1.0", "document_type": "load_tender"},
            )
        )
        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-biz-invalid",
                modified_payload='{"schema_version": "1.0", "document_type": "load_tender"}',
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.BUSINESS_JSON,
            )
        )
        assert res.is_err
        assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID

    @pytest.mark.asyncio
    async def test_modify_outbound_business_json_persists_normalized_canonical_payload(
        self,
    ) -> None:
        initial_doc = {
            "schema_version": "1.0",
            "document_type": "load_tender",
            "transaction_type": "204",
            "standard": "x12",
            "shipment_id": "SHIP-RAW",
            "stops": [{"sequence": 1, "stop_type": "Load"}],
        }
        self.uow.business_jsons.seed(
            BusinessJson(
                id="biz-norm-1",
                tenant_id=self.tenant_id,
                trace_id="trc-biz-norm",
                direction=Direction.OUTBOUND,
                doc_index=0,
                document_type="load_tender",
                schema_version="1.0",
                transaction_type="204",
                standard="x12",
                status=RecordStatus.FAILED,
                payload=initial_doc,
            )
        )
        edited_with_unnormalized_fields = {
            **initial_doc,
            "standard": "X12",
            "shipment_id": "SHIP-NORM",
            "carrier_scac": None,
        }
        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-biz-norm",
                modified_payload=json.dumps(edited_with_unnormalized_fields),
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.BUSINESS_JSON,
                doc_index=0,
            )
        )
        assert res.is_ok
        cloned = await self.uow.business_jsons.get_by_trace_id(
            res.unwrap().new_trace_id, self.tenant_id
        )
        assert len(cloned) == 1
        assert cloned[0].payload is not None
        assert cloned[0].payload["standard"] == "x12"
        assert "carrier_scac" not in cloned[0].payload

    @pytest.mark.asyncio
    async def test_modify_business_json_resolves_multi_hop_with_clicked_anchor(
        self,
    ) -> None:
        valid_doc = {
            "schema_version": "1.0",
            "document_type": "load_tender",
            "transaction_type": "204",
            "standard": "x12",
            "shipment_id": "SHIP-HOP-1",
            "stops": [{"sequence": 1, "stop_type": "Load"}],
        }
        self.uow.business_jsons.seed(
            BusinessJson(
                id="biz-hop-1",
                tenant_id=self.tenant_id,
                trace_id="trc-hop-1",
                original_trace_id="trc-hop-1",
                direction=Direction.OUTBOUND,
                doc_index=0,
                document_type="load_tender",
                schema_version="1.0",
                transaction_type="204",
                standard="x12",
                status=RecordStatus.DELIVERED,
                payload=valid_doc,
            )
        )
        self.uow.edi_messages.seed(
            EdiMessage(
                id="msg-hop-2",
                tenant_id=self.tenant_id,
                trace_id="trc-hop-2",
                parent_trace_id="trc-hop-1",
                original_trace_id="trc-hop-1",
                direction=EdiDirection.OUTBOUND,
                status=RecordStatus.FAILED,
                edi_data="ISA*HOP2~",
                replay_count=1,
            )
        )
        self.uow.edi_messages.seed(
            EdiMessage(
                id="msg-hop-3",
                tenant_id=self.tenant_id,
                trace_id="trc-hop-3",
                parent_trace_id="trc-hop-2",
                original_trace_id="trc-hop-1",
                direction=EdiDirection.OUTBOUND,
                status=RecordStatus.FAILED,
                edi_data="ISA*HOP3~",
                replay_count=2,
            )
        )

        edited = {**valid_doc, "shipment_id": "SHIP-HOP-FIXED"}
        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-hop-3",
                modified_payload=json.dumps(edited),
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.BUSINESS_JSON,
                doc_index=0,
            )
        )
        assert res.is_ok
        outcome = res.unwrap()
        assert outcome.parent_trace_id == "trc-hop-3"
        assert outcome.original_trace_id == "trc-hop-1"
        assert outcome.replay_count == 3

        cloned = await self.uow.business_jsons.get_by_trace_id(outcome.new_trace_id, self.tenant_id)
        assert len(cloned) == 1
        assert cloned[0].parent_trace_id == "trc-hop-3"
        assert cloned[0].original_trace_id == "trc-hop-1"
        assert cloned[0].replay_count == 3

        anchor_events = await self.trace_repo.list_trace_events(self.tenant_id, "trc-hop-3")
        assert any(
            ev.event_type == EdiTraceEventType.REPLAY_REQUESTED.value
            and ev.metadata.get("mode") == ReplayMode.MODIFIED.value
            for ev in anchor_events
        )

    @pytest.mark.asyncio
    async def test_modify_raw_edi_resolves_multi_hop_with_clicked_anchor(
        self,
    ) -> None:
        self.uow.edi_messages.seed(
            EdiMessage(
                id="msg-raw-hop-1",
                tenant_id=self.tenant_id,
                trace_id="trc-raw-hop-1",
                original_trace_id="trc-raw-hop-1",
                direction=EdiDirection.INBOUND,
                status=RecordStatus.TRANSFORMED,
                edi_data="ISA*RAW1~",
            )
        )
        self.uow.edi_jsons.seed(
            EdiJson(
                id="json-raw-hop-2",
                tenant_id=self.tenant_id,
                trace_id="trc-raw-hop-2",
                parent_trace_id="trc-raw-hop-1",
                original_trace_id="trc-raw-hop-1",
                direction=Direction.INBOUND,
                status=RecordStatus.FAILED,
                payload={"ST01": "850"},
                replay_count=1,
            )
        )

        res = await self.use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=self.tenant_id,
                original_trace_id="trc-raw-hop-2",
                modified_payload="ISA*RAW-FIXED~",
                actor="ops@soopa.io",
                payload_format=EditReplayPayloadFormat.RAW_EDI,
            )
        )
        assert res.is_ok
        outcome = res.unwrap()
        assert outcome.parent_trace_id == "trc-raw-hop-2"
        assert outcome.original_trace_id == "trc-raw-hop-1"
        assert outcome.replay_count == 2

        cloned_msg = await self.uow.edi_messages.get_edi_message(outcome.new_trace_id)
        assert cloned_msg is not None
        assert cloned_msg.edi_data == "ISA*RAW-FIXED~"
        assert cloned_msg.parent_trace_id == "trc-raw-hop-2"
        assert cloned_msg.original_trace_id == "trc-raw-hop-1"
        assert cloned_msg.replay_count == 2

        anchor_events = await self.trace_repo.list_trace_events(self.tenant_id, "trc-raw-hop-2")
        assert any(
            ev.event_type == EdiTraceEventType.REPLAY_REQUESTED.value
            and ev.metadata.get("mode") == ReplayMode.MODIFIED.value
            for ev in anchor_events
        )


@pytest.mark.asyncio
async def test_transform_stage_replay_retries_business_json_outbound_trace() -> None:
    trace_repo = InMemoryTraceRepository()
    uow = FakeDataPlaneUnitOfWork(trace_repo)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    use_case = ReplayStageUseCase(
        cast(DataPlaneUnitOfWorkPort, uow),
        stage_processors=build_default_edi_stage_replay_processors(),
    )

    uow.business_jsons.seed(
        BusinessJson(
            id="biz-out-fail",
            tenant_id=tenant_id,
            trace_id="trc-biz-fail",
            original_trace_id="trc-biz-fail",
            direction=Direction.OUTBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            status=RecordStatus.FAILED,
            payload={"schema_version": "1.0", "document_type": "load_tender"},
        )
    )
    tx_replay = await use_case.execute(
        ReplayStageCommand(
            tenant_id=tenant_id,
            trace_id="trc-biz-fail",
            checkpoint=ReplayCheckpoint.TRANSFORM,
            actor="USER",
        )
    )
    assert tx_replay.is_ok
    tx_child = tx_replay.unwrap().new_trace_id
    cloned_biz = await uow.business_jsons.get_by_trace_id(tx_child, tenant_id)
    assert len(cloned_biz) == 1
    assert cloned_biz[0].status == MessageStatus.RECEIVED
    payload = uow.outbox_events[-1]["payload"]
    assert isinstance(payload, dict)
    assert payload["source_format"] == OutboundPayloadFormat.BUSINESS_JSON.value

    parent_events = await trace_repo.list_trace_events(tenant_id, "trc-biz-fail")
    assert [e.event_type for e in parent_events] == [EdiTraceEventType.REPLAY_REQUESTED.value]
    assert parent_events[0].metadata == {
        "checkpoint": "TRANSFORM",
        "mode": "STANDARD",
        "new_trace_id": tx_child,
    }
    child_events = await trace_repo.list_trace_events(tenant_id, tx_child)
    assert [e.event_type for e in child_events] == [EdiTraceEventType.RECEIVED.value]
    assert child_events[0].metadata.get("replay_mode") == ReplayMode.STANDARD.value
    assert child_events[0].metadata.get("checkpoint") == ReplayCheckpoint.TRANSFORM.value


@pytest.mark.asyncio
async def test_delivery_stage_replay_inbound_clones_dual_json_tables() -> None:
    trace_repo = InMemoryTraceRepository()
    uow = FakeDataPlaneUnitOfWork(trace_repo)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    use_case = ReplayStageUseCase(
        cast(DataPlaneUnitOfWorkPort, uow),
        stage_processors=build_default_edi_stage_replay_processors(),
    )

    uow.edi_jsons.seed(
        EdiJson(
            id="ej-in-del",
            tenant_id=tenant_id,
            trace_id="trc-in-del",
            original_trace_id="trc-in-del",
            direction=Direction.INBOUND,
            doc_index=0,
            status=RecordStatus.FAILED,
            payload={"B2": {"B204": "1"}},
        )
    )
    uow.business_jsons.seed(
        BusinessJson(
            id="biz-in-del",
            tenant_id=tenant_id,
            trace_id="trc-in-del",
            original_trace_id="trc-in-del",
            direction=Direction.INBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            status=RecordStatus.FAILED,
            payload={"schema_version": "1.0", "document_type": "load_tender"},
        )
    )
    del_replay = await use_case.execute(
        ReplayStageCommand(
            tenant_id=tenant_id,
            trace_id="trc-in-del",
            checkpoint=ReplayCheckpoint.DELIVERY,
            actor="USER",
        )
    )
    assert del_replay.is_ok
    del_child = del_replay.unwrap().new_trace_id
    assert len(await uow.edi_jsons.get_edi_jsons_by_trace_id(del_child, tenant_id)) == 1
    assert len(await uow.business_jsons.get_by_trace_id(del_child, tenant_id)) == 1


@pytest.mark.asyncio
async def test_get_edi_trace_supports_business_json_root() -> None:
    trace_repo = InMemoryTraceRepository()
    uow = FakeDataPlaneUnitOfWork(trace_repo)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    uow.business_jsons.seed(
        BusinessJson(
            id="biz-root-1",
            tenant_id=tenant_id,
            trace_id="trc-biz-root",
            original_trace_id="trc-biz-root",
            direction=Direction.OUTBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            transaction_type="204",
            standard="x12",
            status=RecordStatus.FAILED,
            error_code="CANONICAL_SCHEMA_INVALID",
            status_message="Missing shipment_id",
            payload={"schema_version": "1.0", "document_type": "load_tender"},
        )
    )

    trace_res = await GetEdiTraceUseCase(cast(DataPlaneUnitOfWorkPort, uow)).execute(
        GetEdiTraceQuery(tenant_id=tenant_id, trace_id="trc-biz-root")
    )
    assert trace_res.is_ok
    trace_dto = trace_res.unwrap()
    assert len(trace_dto.business_jsons) == 1
    assert trace_dto.overall_status == TransactionOverallStatus.FAILED.value
    assert trace_dto.error_code == "CANONICAL_SCHEMA_INVALID"


@pytest.mark.asyncio
async def test_get_edi_trace_lineage_supports_business_json_root() -> None:
    trace_repo = InMemoryTraceRepository()
    uow = FakeDataPlaneUnitOfWork(trace_repo)
    tenant_id = generate_id(DomainIdPrefix.TENANT)
    uow.business_jsons.seed(
        BusinessJson(
            id="biz-root-2",
            tenant_id=tenant_id,
            trace_id="trc-biz-root-2",
            original_trace_id="trc-biz-root-2",
            direction=Direction.OUTBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            transaction_type="204",
            standard="x12",
            status=RecordStatus.FAILED,
            error_code="CANONICAL_SCHEMA_INVALID",
            status_message="Missing shipment_id",
            payload={"schema_version": "1.0", "document_type": "load_tender"},
        )
    )

    lineage = await GetEdiTraceLineageUseCase(cast(DataPlaneUnitOfWorkPort, uow)).execute(
        GetEdiTraceLineageQuery(tenant_id=tenant_id, trace_id="trc-biz-root-2")
    )
    assert len(lineage) == 1
    assert lineage[0].primary_layer == "BUSINESS_JSON"
    assert lineage[0].overall_status == TransactionOverallStatus.FAILED.value


@pytest.mark.asyncio
async def test_bulk_replay_transform_and_deliver_commit_and_record_trace_events() -> None:
    trace_repo = InMemoryTraceRepository()
    uow = FakeDataPlaneUnitOfWork(trace_repo)
    tenant_id = generate_id(DomainIdPrefix.TENANT)

    model = EdiMessage(
        id="msg-1",
        tenant_id=tenant_id,
        trace_id="trace-1",
        direction=Direction.INBOUND,
        status=RecordStatus.SUCCESS,
    )
    uow.edi_messages.seed(model)

    use_case = BulkReplayStageUseCase(
        cast(DataPlaneUnitOfWorkPort, uow),
        stage_processors=build_default_edi_stage_replay_processors(),
    )
    tx_res = await use_case.execute(
        BulkReplayStageCommand(
            tenant_id=tenant_id,
            trace_ids=("trace-1",),
            checkpoint=ReplayCheckpoint.TRANSFORM,
            actor="USER",
            command_key="request-1",
        )
    )
    assert tx_res.is_ok
    assert tx_res.unwrap().replayed_count == 1
    assert uow.committed is True

    del_res = await use_case.execute(
        BulkReplayStageCommand(
            tenant_id=tenant_id,
            trace_ids=("trace-1",),
            checkpoint=ReplayCheckpoint.DELIVERY,
            actor="USER",
            command_key="request-2",
        )
    )
    assert del_res.is_ok
    assert del_res.unwrap().replayed_count == 1
    recorded_events = await trace_repo.list_trace_events(tenant_id, "trace-1")
    assert [e.event_type for e in recorded_events] == [
        EdiTraceEventType.REPLAY_REQUESTED.value,
        EdiTraceEventType.REPLAY_REQUESTED.value,
    ]
    assert [e.metadata for e in recorded_events] == [
        {"checkpoint": "TRANSFORM", "mode": "BULK"},
        {"checkpoint": "DELIVERY", "mode": "BULK"},
    ]

    missing_res = await use_case.execute(
        BulkReplayStageCommand(
            tenant_id=tenant_id,
            trace_ids=("missing-trace",),
            checkpoint=ReplayCheckpoint.TRANSFORM,
            actor="USER",
        )
    )
    assert missing_res.is_err
    assert missing_res.unwrap_err().code == EdiErrorCode.TRACE_NOT_FOUND


class TestListTransactionsUseCase:
    def setup_method(self) -> None:
        self.trace_repo = InMemoryTraceRepository()
        self.uow = FakeDataPlaneUnitOfWork(self.trace_repo)
        self.use_case = ListTransactionsUseCase(uow=cast(DataPlaneUnitOfWorkPort, self.uow))
        self.tenant_id = generate_id(DomainIdPrefix.TENANT)

    @pytest.mark.asyncio
    async def test_returns_empty_page_when_no_transactions(self) -> None:
        result = await self.use_case.execute(
            ListTransactionsQuery(tenant_id=self.tenant_id, limit=20, offset=0)
        )
        assert result.items == ()
        assert result.total_count == 0
        assert result.limit == 20
        assert result.offset == 0

    @pytest.mark.asyncio
    async def test_filters_transaction_summaries_by_overall_status(self) -> None:
        now = datetime.now(UTC)
        self.uow.transactions.items.extend(
            [
                TransactionSummary(
                    trace_id="trc_001",
                    direction="INBOUND",
                    overall_status=TransactionOverallStatus.DELIVERED,
                    ingest_status=TransactionStageState.COMPLETED,
                    transform_status=TransactionStageState.COMPLETED,
                    delivery_status=TransactionStageState.COMPLETED,
                    transaction_type="204",
                    document_count=1,
                    business_reference="LOAD-88412",
                    trading_partner_id="tp_1",
                    trading_partner_name="Acme Logistics",
                    created_at=now,
                    updated_at=now,
                ),
                TransactionSummary(
                    trace_id="trc_002",
                    direction="OUTBOUND",
                    overall_status=TransactionOverallStatus.FAILED,
                    ingest_status=TransactionStageState.COMPLETED,
                    transform_status=TransactionStageState.FAILED,
                    delivery_status=TransactionStageState.SKIPPED,
                    transaction_type="850",
                    document_count=2,
                    business_reference="PO-1042",
                    trading_partner_id="tp_2",
                    trading_partner_name="Beta Corp",
                    error_code="ENVELOPE_MISSING",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )

        failed_page = await self.use_case.execute(
            ListTransactionsQuery(
                tenant_id=self.tenant_id,
                statuses=(TransactionOverallStatus.FAILED,),
            )
        )
        assert failed_page.total_count == 1
        assert failed_page.items[0].trace_id == "trc_002"
        assert failed_page.items[0].overall_status == "FAILED"
        assert failed_page.items[0].document_count == 2
        assert failed_page.items[0].business_reference == "PO-1042"

    @pytest.mark.asyncio
    async def test_searches_transaction_summaries_by_business_reference(self) -> None:
        now = datetime.now(UTC)
        self.uow.transactions.items.append(
            TransactionSummary(
                trace_id="trc_001",
                direction="INBOUND",
                overall_status=TransactionOverallStatus.DELIVERED,
                ingest_status=TransactionStageState.COMPLETED,
                transform_status=TransactionStageState.COMPLETED,
                delivery_status=TransactionStageState.COMPLETED,
                transaction_type="204",
                document_count=1,
                business_reference="LOAD-88412",
                trading_partner_id="tp_1",
                trading_partner_name="Acme Logistics",
                created_at=now,
                updated_at=now,
            )
        )

        search_page = await self.use_case.execute(
            ListTransactionsQuery(
                tenant_id=self.tenant_id,
                search="LOAD-88412",
            )
        )
        assert search_page.total_count == 1
        assert search_page.items[0].trace_id == "trc_001"
        assert search_page.items[0].trading_partner_name == "Acme Logistics"
