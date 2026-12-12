"""Comprehensive unit tests for NormalizeReplicaRecordUseCase and BackfillStreamNormalizationUseCase."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType

import pytest
from helpers.trace_fakes import (
    DummyEntityMapRepo,
    DummyReplicaRejectionRepo,
    InMemoryInboundRecordRepo,
    InMemoryNormalizedRecordRepo,
    InMemoryOutboundRecordRepo,
    InMemoryQuarantineRecordRepo,
    InMemoryReplicaRecordRepo,
    InMemoryTraceRepo,
)
from ip.engine.application.use_cases.normalization.backfill_stream_normalization_use_case import (
    BackfillStreamNormalizationCommand,
    BackfillStreamNormalizationUseCase,
)
from ip.engine.application.use_cases.normalization.normalize_replica_record_use_case import (
    NormalizeReplicaRecordCommand,
    NormalizeReplicaRecordUseCase,
)
from ip.engine.domain.constants import RETURN_LEG_STREAM_SUFFIX
from ip.engine.domain.exceptions import IpError, Result
from ip.engine.domain.normalization.dtos import (
    CanonicalDraft,
    CanonicalEntityDefinition,
    ReplicaSnapshot,
    SourceReference,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.enums import (
    GemMatchStatus,
    NormalizationOutcome,
    NormalizationRejectionReason,
    RuleSeverity,
)
from ip.engine.domain.normalization.events import CanonicalRecordChangedEvent
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
    PendingReferenceEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.normalization.policies import DefaultNormalizationErrorPolicy
from ip.engine.domain.normalization.registries import (
    GENERIC_SCHEMA_NORMALIZER_ID,
    CanonicalEntityRegistry,
    CanonicalWriterRegistry,
    StreamNormalizerRegistry,
)
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.ports.outbound.canonical_writer_port import CanonicalWriterPort
from ip.engine.ports.outbound.normalization_ledger_repository_port import (
    NormalizationLedgerRepositoryPort,
)
from ip.engine.ports.outbound.normalization_rejection_repository_port import (
    NormalizationRejectionRepositoryPort,
)
from ip.engine.ports.outbound.pending_reference_repository_port import (
    PendingReferenceRepositoryPort,
)
from ip.engine.ports.outbound.transformer_port import StreamNormalizerPort
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from seedwork.domain.types import JsonDict
from seedwork.events import DomainEvent


class _FakeLedgerRepo(NormalizationLedgerRepositoryPort):
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str, str], NormalizationLedgerEntry] = {}
        self.emitted_events: list[DomainEvent] = []

    async def get_latest_version(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> int | None:
        entry = self.entries.get((tenant_id, replica_record_id, normalizer_id))
        return entry.replica_version if entry else None

    async def get_produced_refs(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        entry = self.entries.get((tenant_id, replica_record_id, normalizer_id))
        return entry.produced_canonical_refs if entry else ()

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizationLedgerEntry]:
        items = [
            e for e in self.entries.values() if e.tenant_id == tenant_id and e.trace_id == trace_id
        ]
        return items[:limit] if limit is not None else items

    async def list_canonical_types_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for e in self.entries.values():
            if e.tenant_id == tenant_id and e.trace_id == trace_id:
                for ref in e.produced_canonical_refs:
                    seen[ref.canonical_type] = None
        return tuple(seen.keys())

    async def list_canonical_refs_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        refs: list[ProducedCanonicalRef] = []
        for e in self.entries.values():
            if e.tenant_id == tenant_id and e.trace_id == trace_id:
                refs.extend(e.produced_canonical_refs)
        return tuple(refs)

    async def record_entry(self, entry: NormalizationLedgerEntry) -> None:
        self.entries[(entry.tenant_id, entry.replica_record_id, entry.normalizer_id)] = entry
        self.emitted_events.extend(entry.domain_events)
        entry.clear_domain_events()


class _FakeNormRejectionRepo(NormalizationRejectionRepositoryPort):
    def __init__(self) -> None:
        self.rejections: list[NormalizationRejectionEntry] = []

    async def record_rejection(self, rejection: NormalizationRejectionEntry) -> None:
        self.rejections.append(rejection)


class _FakePendingRefRepo(PendingReferenceRepositoryPort):
    def __init__(self) -> None:
        self.pending: list[PendingReferenceEntry] = []

    async def record_pending(self, entry: PendingReferenceEntry) -> None:
        self.pending.append(entry)

    async def resolve_pending_for_target(
        self,
        *,
        tenant_id: str,
        source_connection_id: str,
        target_canonical_type: str,
        target_source_id: str,
    ) -> list[PendingReferenceEntry]:
        matched: list[PendingReferenceEntry] = []
        remaining: list[PendingReferenceEntry] = []
        for item in self.pending:
            if (
                item.tenant_id == tenant_id
                and item.source_connection_id == source_connection_id
                and item.target_canonical_type == target_canonical_type
                and item.target_source_id == target_source_id
            ):
                matched.append(item)
            else:
                remaining.append(item)
        self.pending = remaining
        return matched


class _ChunkableReplicaRecordRepo(InMemoryReplicaRecordRepo):
    async def list_by_stream_chunk(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        after_id: str | None = None,
        limit: int = 100,
    ) -> Sequence[ReplicaRecord]:
        matched = sorted(
            (
                r
                for r in self.records.values()
                if r.tenant_id == tenant_id
                and r.connection_id == connection_id
                and r.stream == stream
                and (after_id is None or r.id > after_id)
            ),
            key=lambda r: r.id,
        )
        return matched[:limit]


class _FakeDataPlaneUoW(IpDataPlaneUnitOfWorkPort):
    def __init__(self) -> None:
        self.inbound_records = InMemoryInboundRecordRepo()
        self.replica_records = _ChunkableReplicaRecordRepo()
        self.replica_rejections = DummyReplicaRejectionRepo()
        self.normalized_records = InMemoryNormalizedRecordRepo()
        self.entity_maps = DummyEntityMapRepo()
        self.outbound_records = InMemoryOutboundRecordRepo()
        self.quarantine_records = InMemoryQuarantineRecordRepo()
        self.normalization_ledger = _FakeLedgerRepo()
        self.normalization_rejections = _FakeNormRejectionRepo()
        self.pending_references = _FakePendingRefRepo()
        self.traces = InMemoryTraceRepo()
        self.commits = 0

    async def __aenter__(self) -> _FakeDataPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        _ = (exc_type, exc_val, exc_tb)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass


class _FakeDataPlaneProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, uow: _FakeDataPlaneUoW) -> None:
        self._uow = uow

    async def resolve_shard_info(self, tenant_id: str) -> Result[tuple[str, str], IpError]:
        _ = tenant_id
        return Result.ok(("shard_01", "postgresql://fake"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, shard_id: str, shard_dsn: str
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        async with self._uow as uow:
            yield uow


class _InMemoryCanonicalWriter(CanonicalWriterPort):
    def __init__(self, canonical_type: str) -> None:
        self._canonical_type = canonical_type
        self.records: dict[tuple[str, str, str], JsonDict] = {}
        self.soft_deleted: list[tuple[str, str, str]] = []
        self.resolved_refs: list[tuple[str, str, str, str]] = []

    @property
    def canonical_type(self) -> str:
        return self._canonical_type

    @property
    def id_prefix(self) -> str:
        return "ip_canon"

    async def upsert(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        fields: JsonDict,
        extensions: JsonDict,
        trace_id: str,
        normalizer_id: str,
        replica_id: str,
        replica_version: int,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
        canonical_id: str | None = None,
    ) -> str:
        _ = (
            uow,
            extensions,
            trace_id,
            normalizer_id,
            replica_id,
            replica_version,
            correlation_id,
            parent_trace_id,
            original_trace_id,
            replay_count,
        )
        self.records[(tenant_id, connection_id, source_id)] = dict(fields)
        return canonical_id or f"canon_{source_id}"

    async def soft_delete(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        trace_id: str,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
    ) -> None:
        _ = (
            uow,
            trace_id,
            correlation_id,
            parent_trace_id,
            original_trace_id,
            replay_count,
        )
        self.soft_deleted.append((tenant_id, connection_id, source_id))
        self.records.pop((tenant_id, connection_id, source_id), None)

    async def resolve_id(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
    ) -> str | None:
        _ = uow
        if (tenant_id, connection_id, source_id) in self.records:
            return f"canon_{source_id}"
        return None

    async def resolve_reference(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        connection_id: str,
        source_id: str,
        field_name: str,
        target_id: str,
        trace_id: str,
    ) -> None:
        _ = (uow, tenant_id, connection_id, trace_id)
        self.resolved_refs.append((source_id, field_name, target_id, self._canonical_type))
        key = (tenant_id, connection_id, source_id)
        if key in self.records:
            self.records[key][field_name] = target_id


@dataclass(frozen=True)
class _PositiveAmountRule:
    @property
    def code(self) -> str:
        return "QR_POSITIVE_AMOUNT"

    @property
    def severity(self) -> RuleSeverity:
        return RuleSeverity.REJECT

    def evaluate(self, fields: JsonDict) -> str | None:
        amt = fields.get("amount")
        if isinstance(amt, (int, float)) and amt < 0:
            return "Amount cannot be negative"
        return None


class _AlphaOrderNormalizer(StreamNormalizerPort):
    @property
    def normalizer_id(self) -> str:
        return "synthetic.order_alpha"

    @property
    def target_types(self) -> tuple[str, ...]:
        return ("canonical.order",)

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        _ = context
        if replica.data.get("raise_value_error"):
            raise ValueError("Malformed order payload")
        refs: list[SourceReference] = []
        if isinstance(replica.data.get("customer_id"), str):
            refs.append(
                SourceReference(
                    field_name="customer_canonical_id",
                    target_canonical_type="canonical.customer",
                    target_source_id=str(replica.data["customer_id"]),
                )
            )
        return TransformationResult(
            drafts=(
                CanonicalDraft(
                    canonical_type="canonical.order",
                    source_id=str(replica.data.get("id", replica.record_key)),
                    fields={
                        "order_id": str(replica.data.get("id", replica.record_key)),
                        "amount": replica.data.get("amount", 0.0),
                    },
                    references=tuple(refs),
                ),
            )
        )


class _CustomerNormalizer(StreamNormalizerPort):
    @property
    def normalizer_id(self) -> str:
        return "synthetic.customer"

    @property
    def target_types(self) -> tuple[str, ...]:
        return ("canonical.customer",)

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        _ = context
        cust_id = str(replica.data.get("id", replica.record_key))
        return TransformationResult(
            drafts=(
                CanonicalDraft(
                    canonical_type="canonical.customer",
                    source_id=cust_id,
                    fields={"customer_id": cust_id, "name": str(replica.data.get("name", ""))},
                ),
            )
        )


@dataclass
class NormalizationTestEnv:
    dp_uow: _FakeDataPlaneUoW
    dp_provider: _FakeDataPlaneProvider
    order_writer: _InMemoryCanonicalWriter
    customer_writer: _InMemoryCanonicalWriter
    normalizer_registry: StreamNormalizerRegistry
    use_case: NormalizeReplicaRecordUseCase


@pytest.fixture
def setup_env() -> NormalizationTestEnv:
    dp_uow = _FakeDataPlaneUoW()
    dp_provider = _FakeDataPlaneProvider(dp_uow)

    order_writer = _InMemoryCanonicalWriter("canonical.order")
    customer_writer = _InMemoryCanonicalWriter("canonical.customer")

    writer_reg: CanonicalWriterRegistry[CanonicalWriterPort] = CanonicalWriterRegistry()
    writer_reg.register(order_writer)
    writer_reg.register(customer_writer)

    entity_reg = CanonicalEntityRegistry()
    entity_reg.register(
        CanonicalEntityDefinition(
            canonical_type="canonical.order",
            schema_version=1,
            quality_rules=(_PositiveAmountRule(),),
        )
    )
    entity_reg.register(
        CanonicalEntityDefinition(canonical_type="canonical.customer", schema_version=1)
    )

    norm_reg = StreamNormalizerRegistry()
    norm_reg.register(_AlphaOrderNormalizer(), app_streams=(("vendor_alpha", "orders"),))
    norm_reg.register(_CustomerNormalizer(), app_streams=(("vendor_alpha", "customers"),))

    uc = NormalizeReplicaRecordUseCase(
        data_plane_uow_provider=dp_provider,
        normalizer_registry=norm_reg,
        writer_registry=writer_reg,
        entity_registry=entity_reg,
        error_policy=DefaultNormalizationErrorPolicy(),
    )
    return NormalizationTestEnv(
        dp_uow=dp_uow,
        dp_provider=dp_provider,
        order_writer=order_writer,
        customer_writer=customer_writer,
        normalizer_registry=norm_reg,
        use_case=uc,
    )


def _seed_replica(
    env: NormalizationTestEnv,
    *,
    replica_id: str,
    stream: str,
    record_key: str,
    data: JsonDict,
    version: int = 1,
    deleted_at: datetime | None = None,
) -> ReplicaRecord:
    replica = ReplicaRecord(
        id=replica_id,
        tenant_id="ten_01",
        connection_id="conn_01",
        stream=stream,
        record_key=record_key,
        primary_key_values=(record_key,),
        data=data,
        data_hash="hash_01",
        version=version,
        generation_id=1,
        last_seen_generation=1,
        trace_id="trc_01",
        deleted_at=deleted_at,
    )
    env.dp_uow.replica_records.records[replica.id] = replica
    return replica


@pytest.mark.asyncio
async def test_normalize_falls_back_to_generic_schema_normalizer(
    setup_env: NormalizationTestEnv,
) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_generic_1",
        stream="custom_widgets",
        record_key="WDG-1",
        data={"id": "WDG-1", "color": "blue"},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="custom_widgets",
            replica_record_id="rep_generic_1",
            replica_version=1,
            trace_id="trc_generic_1",
            app_id="custom_vendor",
            canonical_entity_type="hub.widget",
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.outcome == NormalizationOutcome.NORMALIZED
    assert len(dto.canonical_refs_produced) == 1
    assert dto.canonical_refs_produced[0].canonical_type == "hub.widget"
    assert dto.canonical_refs_produced[0].source_id == "WDG-1"
    # Clean V1: Tier B entities without a dedicated CanonicalWriterPort stop cleanly at L2 replica_records
    # and do NOT write a redundant generic JSONB row to normalized_records.
    assert len(setup_env.dp_uow.normalized_records.records) == 0
    assert ("ten_01", "rep_generic_1", GENERIC_SCHEMA_NORMALIZER_ID) in (
        setup_env.dp_uow.normalization_ledger.entries
    )


@pytest.mark.asyncio
async def test_normalize_version_guard_skips_stale_replica_version(
    setup_env: NormalizationTestEnv,
) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_stale_1",
        stream="orders",
        record_key="ORD-1",
        data={"id": "ORD-1", "amount": 50.0},
        version=2,
    )

    first = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_stale_1",
            replica_version=2,
            trace_id="trc_v2",
            app_id="vendor_alpha",
        )
    )
    assert first.is_ok
    assert first.unwrap().outcome == NormalizationOutcome.NORMALIZED

    stale = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_stale_1",
            replica_version=1,
            trace_id="trc_v1",
            app_id="vendor_alpha",
        )
    )
    assert stale.is_ok
    assert stale.unwrap().outcome == NormalizationOutcome.SKIPPED_STALE


@pytest.mark.asyncio
async def test_normalize_success_persists_canonical_draft(
    setup_env: NormalizationTestEnv,
) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_ord_1",
        stream="orders",
        record_key="ORD-100",
        data={"id": "ORD-100", "amount": 125.0},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_ord_1",
            replica_version=1,
            trace_id="trc_ord_1",
            app_id="vendor_alpha",
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.outcome == NormalizationOutcome.NORMALIZED
    assert ("ten_01", "conn_01", "ORD-100") in setup_env.order_writer.records
    assert any(
        isinstance(e, CanonicalRecordChangedEvent)
        for e in setup_env.dp_uow.normalization_ledger.emitted_events
    )


@pytest.mark.asyncio
async def test_normalize_backpatches_pending_reference_on_late_target_arrival(
    setup_env: NormalizationTestEnv,
) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_ord_ref",
        stream="orders",
        record_key="ORD-200",
        data={"id": "ORD-200", "amount": 50.0, "customer_id": "CUST-9"},
    )
    ord_res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_ord_ref",
            replica_version=1,
            trace_id="trc_ord_ref",
            app_id="vendor_alpha",
        )
    )
    assert ord_res.is_ok
    assert len(setup_env.dp_uow.pending_references.pending) == 1

    _seed_replica(
        setup_env,
        replica_id="rep_cust_9",
        stream="customers",
        record_key="CUST-9",
        data={"id": "CUST-9", "name": "Acme Corp"},
    )
    cust_res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="customers",
            replica_record_id="rep_cust_9",
            replica_version=1,
            trace_id="trc_cust_9",
            app_id="vendor_alpha",
        )
    )
    assert cust_res.is_ok
    assert cust_res.unwrap().resolved_references_count == 1
    assert (
        setup_env.order_writer.records[("ten_01", "conn_01", "ORD-200")]["customer_canonical_id"]
        == "canon_CUST-9"
    )


@pytest.mark.asyncio
async def test_normalize_resolves_reference_immediately_when_target_exists(
    setup_env: NormalizationTestEnv,
) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_cust_1",
        stream="customers",
        record_key="CUST-1",
        data={"id": "CUST-1", "name": "Existing Co"},
    )
    await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="customers",
            replica_record_id="rep_cust_1",
            replica_version=1,
            trace_id="trc_cust_1",
            app_id="vendor_alpha",
        )
    )

    _seed_replica(
        setup_env,
        replica_id="rep_ord_imm",
        stream="orders",
        record_key="ORD-201",
        data={"id": "ORD-201", "amount": 75.0, "customer_id": "CUST-1"},
    )
    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_ord_imm",
            replica_version=1,
            trace_id="trc_ord_imm",
            app_id="vendor_alpha",
        )
    )
    assert res.is_ok
    assert len(setup_env.dp_uow.pending_references.pending) == 0
    assert (
        setup_env.order_writer.records[("ten_01", "conn_01", "ORD-201")]["customer_canonical_id"]
        == "canon_CUST-1"
    )


@pytest.mark.asyncio
async def test_normalize_quality_rule_rejection(setup_env: NormalizationTestEnv) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_bad_amt",
        stream="orders",
        record_key="ORD-NEG",
        data={"id": "ORD-NEG", "amount": -25.0},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_bad_amt",
            replica_version=1,
            trace_id="trc_bad",
            app_id="vendor_alpha",
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.outcome == NormalizationOutcome.REJECTED
    assert dto.rejections_count == 1
    assert ("ten_01", "conn_01", "ORD-NEG") not in setup_env.order_writer.records


@pytest.mark.asyncio
async def test_normalize_tombstone_cascades_soft_delete(setup_env: NormalizationTestEnv) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_tomb_1",
        stream="orders",
        record_key="ORD-DEL",
        data={"id": "ORD-DEL", "amount": 10.0},
        version=1,
    )
    await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_tomb_1",
            replica_version=1,
            trace_id="trc_v1",
            app_id="vendor_alpha",
        )
    )
    assert ("ten_01", "conn_01", "ORD-DEL") in setup_env.order_writer.records

    _seed_replica(
        setup_env,
        replica_id="rep_tomb_1",
        stream="orders",
        record_key="ORD-DEL",
        data={"id": "ORD-DEL", "amount": 10.0},
        version=2,
        deleted_at=datetime.now(UTC),
    )
    tomb_res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_tomb_1",
            replica_version=2,
            trace_id="trc_v2",
            app_id="vendor_alpha",
        )
    )
    assert tomb_res.is_ok
    assert tomb_res.unwrap().outcome == NormalizationOutcome.TOMBSTONED
    assert ("ten_01", "conn_01", "ORD-DEL") in setup_env.order_writer.soft_deleted


@pytest.mark.asyncio
async def test_normalize_terminal_normalizer_error_handling(
    setup_env: NormalizationTestEnv,
) -> None:
    _seed_replica(
        setup_env,
        replica_id="rep_err_1",
        stream="orders",
        record_key="ORD-ERR",
        data={"id": "ORD-ERR", "raise_value_error": True},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            replica_record_id="rep_err_1",
            replica_version=1,
            trace_id="trc_err",
            app_id="vendor_alpha",
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.outcome == NormalizationOutcome.REJECTED
    assert len(setup_env.dp_uow.normalization_rejections.rejections) == 1
    assert (
        setup_env.dp_uow.normalization_rejections.rejections[0].reason_code
        == NormalizationRejectionReason.NORMALIZER_ERROR.value
    )


@pytest.mark.asyncio
async def test_backfill_stream_normalization_chunks_records(
    setup_env: NormalizationTestEnv,
) -> None:
    for idx in range(5):
        _seed_replica(
            setup_env,
            replica_id=f"rep_bf_{idx:02d}",
            stream="orders",
            record_key=f"ORD-BF-{idx}",
            data={"id": f"ORD-BF-{idx}", "amount": float(idx + 1) * 10.0},
        )

    backfill_uc = BackfillStreamNormalizationUseCase(
        data_plane_uow_provider=setup_env.dp_provider,
        normalize_use_case=setup_env.use_case,
    )
    res = await backfill_uc.execute(
        BackfillStreamNormalizationCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="orders",
            chunk_size=2,
        )
    )
    assert res.is_ok
    summary = res.unwrap()
    assert summary.processed_count == 5
    assert summary.normalized_count == 5
    assert summary.chunks_processed == 3


class _InMemoryRecordingEntityMapRepo(DummyEntityMapRepo):
    def __init__(self) -> None:
        self.entries: list[GlobalEntityMap] = []

    async def save(self, entity_map: GlobalEntityMap) -> None:
        self.entries = [item for item in self.entries if item.id != entity_map.id]
        self.entries.append(entity_map)

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        for item in self.entries:
            if (
                item.tenant_id == tenant_id
                and item.entity_domain == entity_domain
                and item.source_connection_id == source_connection_id
                and item.source_entity_id == source_entity_id
            ):
                return item
        return None


class _NaturalKeyNormalizer(StreamNormalizerPort):
    @property
    def normalizer_id(self) -> str:
        return "test.natural_key_generic"

    @property
    def target_types(self) -> tuple[str, ...]:
        return ("generic.item",)

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        _ = context
        return TransformationResult(
            drafts=(
                CanonicalDraft(
                    canonical_type="generic.item",
                    source_id=replica.record_key,
                    fields=dict(replica.data),
                    natural_key=str(replica.data.get("business_key") or ""),
                ),
            )
        )


@pytest.mark.asyncio
async def test_normalize_generic_record_registers_source_gem_with_natural_key(
    setup_env: NormalizationTestEnv,
) -> None:
    gem_repo = _InMemoryRecordingEntityMapRepo()
    setup_env.dp_uow.entity_maps = gem_repo
    setup_env.normalizer_registry.register(
        _NaturalKeyNormalizer(),
        app_streams=(("vendor_alpha", "items"),),
    )
    _seed_replica(
        setup_env,
        replica_id="rep_nk_1",
        stream="items",
        record_key="ITEM-100",
        data={"id": "ITEM-100", "business_key": "BK-9001"},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="items",
            replica_record_id="rep_nk_1",
            replica_version=1,
            trace_id="trc_nk_1",
            app_id="vendor_alpha",
        )
    )

    assert res.is_ok
    assert len(gem_repo.entries) == 1
    gem = gem_repo.entries[0]
    assert gem.entity_domain == "generic.item"
    assert gem.source_connection_id == "conn_01"
    assert gem.source_entity_id == "ITEM-100"
    assert gem.natural_key == "BK-9001"
    assert gem.match_status is GemMatchStatus.UNMATCHED


@pytest.mark.asyncio
async def test_normalize_resync_preserves_existing_gem_destination_while_updating_natural_key(
    setup_env: NormalizationTestEnv,
) -> None:
    gem_repo = _InMemoryRecordingEntityMapRepo()
    setup_env.dp_uow.entity_maps = gem_repo
    setup_env.normalizer_registry.register(
        _NaturalKeyNormalizer(),
        app_streams=(("vendor_alpha", "items"),),
    )
    existing = GlobalEntityMap.create(
        tenant_id="ten_01",
        trace_id="trc_old",
        entity_domain="generic.item",
        canonical_id="ip_norm_existing_1",
        source_connection_id="conn_01",
        source_entity_id="ITEM-200",
        dest_connection_id="conn_dest_02",
        dest_entity_id="DEST-200",
        natural_key="BK-OLD",
        match_status=GemMatchStatus.CONFIRMED,
    )
    await gem_repo.save(existing)
    _seed_replica(
        setup_env,
        replica_id="rep_nk_2",
        stream="items",
        record_key="ITEM-200",
        data={"id": "ITEM-200", "business_key": "BK-UPDATED"},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream="items",
            replica_record_id="rep_nk_2",
            replica_version=2,
            trace_id="trc_nk_2",
            app_id="vendor_alpha",
        )
    )

    assert res.is_ok
    assert len(gem_repo.entries) == 1
    gem = gem_repo.entries[0]
    assert gem.canonical_id == "ip_norm_existing_1"
    assert gem.dest_connection_id == "conn_dest_02"
    assert gem.dest_entity_id == "DEST-200"
    assert gem.match_status is GemMatchStatus.CONFIRMED
    assert gem.natural_key == "BK-UPDATED"


@pytest.mark.asyncio
async def test_normalize_skips_source_gem_registration_for_return_leg_streams(
    setup_env: NormalizationTestEnv,
) -> None:
    gem_repo = _InMemoryRecordingEntityMapRepo()
    setup_env.dp_uow.entity_maps = gem_repo
    return_stream = f"items{RETURN_LEG_STREAM_SUFFIX}"
    _seed_replica(
        setup_env,
        replica_id="rep_ret_1",
        stream=return_stream,
        record_key="DEST-100",
        data={"id": "DEST-100", "destination_id": "DEST-100"},
    )

    res = await setup_env.use_case.execute(
        NormalizeReplicaRecordCommand(
            tenant_id="ten_01",
            connection_id="conn_01",
            stream=return_stream,
            replica_record_id="rep_ret_1",
            replica_version=1,
            trace_id="trc_ret_1",
            app_id="vendor_alpha",
        )
    )

    assert res.is_ok
    assert gem_repo.entries == []
