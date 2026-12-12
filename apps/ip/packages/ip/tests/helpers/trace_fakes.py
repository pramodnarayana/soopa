"""Shared pure in-memory test fakes for trace query and stage replay use-case unit tests."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import datetime

from ip.engine.application.responses import IpTraceLineageItemDTO
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.dispatch.quarantine_record import QuarantineRecord
from ip.engine.domain.exceptions import Result, TenantShardNotFoundError
from ip.engine.domain.intervals.models import BatchManifest, BatchReconciliationSummary
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
    PendingReferenceEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.domain.replication.enums import SyncRunStatus
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord, ReplicaRejection
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.domain.stitch.routing_decision import StitchRoutingDecision
from ip.engine.domain.trace import IpTraceStatus as TraceStatus
from ip.engine.ports.outbound.batch_manifest_repository_port import BatchManifestRepositoryPort
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.inbound_record_repository_port import InboundRecordRepositoryPort
from ip.engine.ports.outbound.normalization_ledger_repository_port import (
    NormalizationLedgerRepositoryPort,
)
from ip.engine.ports.outbound.normalization_rejection_repository_port import (
    NormalizationRejectionRepositoryPort,
)
from ip.engine.ports.outbound.normalized_record_repository_port import (
    NormalizedRecordRepositoryPort,
)
from ip.engine.ports.outbound.outbound_record_repository_port import OutboundRecordRepositoryPort
from ip.engine.ports.outbound.pending_reference_repository_port import (
    PendingReferenceRepositoryPort,
)
from ip.engine.ports.outbound.pipeline_event_policy_port import ReplicationEventPolicyPort
from ip.engine.ports.outbound.quarantine_record_repository_port import (
    QuarantineRecordRepositoryPort,
)
from ip.engine.ports.outbound.replica_record_repository_port import (
    MergeResult,
    ReplicaMergeCandidate,
    ReplicaRecordRepositoryPort,
)
from ip.engine.ports.outbound.replica_rejection_repository_port import (
    ReplicaRejectionRepositoryPort,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from ip.engine.ports.outbound.stream_sync_state_repository_port import (
    StreamSyncStateRepositoryPort,
)
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from seedwork.events import EventEnvelope
from strace.domain import TraceEvent
from strace.ports import TraceRepositoryPort


class InMemoryInboundRecordRepo(InboundRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: dict[str, InboundRecord] = {}

    async def save(self, record: InboundRecord) -> None:
        self.records[record.id] = record

    async def save_batch(self, records: Sequence[InboundRecord]) -> None:
        for record in records:
            self.records[record.id] = record

    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
    ) -> InboundRecord | None:
        rec = self.records.get(record_id)
        return rec if rec and rec.tenant_id == tenant_id else None

    async def list_by_range(
        self,
        tenant_id: str,
        *,
        batch_id: str = "",
        range_start: str = "",
        range_end: str = "",
        record_ids: Sequence[str] = (),
    ) -> Sequence[InboundRecord]:
        if batch_id and range_start and range_end:
            matched = [
                r
                for r in self.records.values()
                if r.tenant_id == tenant_id
                and r.batch_id == batch_id
                and range_start <= r.id <= range_end
            ]
            return sorted(matched, key=lambda r: (r.batch_seq, r.id))
        if batch_id:
            matched = [
                r
                for r in self.records.values()
                if r.tenant_id == tenant_id and r.batch_id == batch_id
            ]
            return sorted(matched, key=lambda r: (r.batch_seq, r.id))
        target_ids = list(record_ids) or ([range_start] if range_start else [])
        return [
            self.records[rec_id]
            for rec_id in target_ids
            if rec_id in self.records and self.records[rec_id].tenant_id == tenant_id
        ]

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[InboundRecord]:
        items = [
            r for r in self.records.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]
        return items[-limit:] if limit is not None else items

    async def get_by_external_event_id(
        self, tenant_id: str, connection_id: str, external_event_id: str
    ) -> InboundRecord | None:
        return None

    async def list_records(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        stream_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[InboundRecord]:
        res = [
            r
            for r in self.records.values()
            if r.tenant_id == tenant_id
            and (connection_id is None or r.connection_id == connection_id)
            and (stream_name is None or r.stream_name == stream_name)
        ]
        return res[offset : offset + limit]


class InMemoryReplicaRecordRepo(ReplicaRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: dict[str, ReplicaRecord] = {}

    async def save(self, record: ReplicaRecord) -> None:
        self.records[record.id] = record

    async def get_by_id(self, tenant_id: str, record_id: str) -> ReplicaRecord | None:
        rec = self.records.get(record_id)
        return rec if rec and rec.tenant_id == tenant_id else None

    async def get_by_key(
        self, tenant_id: str, connection_id: str, stream: str, record_key: str
    ) -> ReplicaRecord | None:
        return None

    async def merge_batch(
        self,
        candidates: Sequence[ReplicaMergeCandidate],
        *,
        event_policy: ReplicationEventPolicyPort | None = None,
    ) -> list[MergeResult]:
        _ = (candidates, event_policy)
        return []

    async def tombstone_unseen_generations(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
        current_generation: int,
        limit: int = 500,
        trace_id: str = "",
    ) -> int:
        return 0

    async def list_by_stream_chunk(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        after_id: str | None = None,
        limit: int = 100,
    ) -> list[ReplicaRecord]:
        return []

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[ReplicaRecord]:
        items = [
            r for r in self.records.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]
        return items[:limit] if limit is not None else items


class InMemoryNormalizedRecordRepo(NormalizedRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: dict[str, NormalizedRecord] = {}

    async def save(self, record: NormalizedRecord) -> None:
        self.records[record.id] = record

    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
        *,
        canonical_type: str | None = None,
    ) -> NormalizedRecord | None:
        rec = self.records.get(record_id)
        if not rec or rec.tenant_id != tenant_id:
            return None
        if canonical_type is not None and rec.canonical_type != canonical_type:
            return None
        return rec

    async def list_by_source(
        self,
        tenant_id: str,
        canonical_type: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        return [
            r
            for r in self.records.values()
            if r.tenant_id == tenant_id
            and r.canonical_type == canonical_type
            and r.source_id == source_id
            and (connection_id is None or r.connection_id == connection_id)
        ]

    async def get_by_ids(
        self,
        tenant_id: str,
        *,
        refs_by_type: Mapping[str, Sequence[str]],
        connection_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        items: list[NormalizedRecord] = []
        for canonical_type, ids in refs_by_type.items():
            target_ids = set(ids)
            for rec in self.records.values():
                if (
                    rec.tenant_id == tenant_id
                    and rec.canonical_type == canonical_type
                    and rec.id in target_ids
                    and (connection_id is None or rec.connection_id == connection_id)
                ):
                    items.append(rec)
        items.sort(key=lambda r: (r.normalized_at, r.id), reverse=True)
        sliced = items[offset:]
        return sliced[:limit] if limit is not None else sliced

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        canonical_types: Sequence[str] | None = None,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        allowed = set(canonical_types) if canonical_types is not None else None
        items = [
            r
            for r in self.records.values()
            if r.trace_id == trace_id
            and r.tenant_id == tenant_id
            and (allowed is None or r.canonical_type in allowed)
        ]
        return items[:limit] if limit is not None else items


class InMemoryOutboundRecordRepo(OutboundRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: dict[str, OutboundRecord] = {}

    async def save(self, record: OutboundRecord) -> None:
        self.records[record.id] = record

    async def save_fenced(
        self,
        record: OutboundRecord,
        *,
        expected_attempt_number: int,
        expected_status: str = "IN_FLIGHT",
    ) -> bool:
        existing = self.records.get(record.id)
        if (
            existing is None
            or existing.tenant_id != record.tenant_id
            or existing.sent_at != record.sent_at
            or existing.attempt_number != expected_attempt_number
            or existing.status != expected_status
        ):
            record.clear_trace_events()
            record.clear_domain_events()
            return False
        self.records[record.id] = record
        return True

    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
    ) -> OutboundRecord | None:
        rec = self.records.get(record_id)
        return rec if rec and rec.tenant_id == tenant_id else None

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[OutboundRecord]:
        items = [
            r for r in self.records.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]
        return items[:limit] if limit is not None else items


class InMemoryTraceRepo(TraceRepositoryPort):
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []
        self.lineage_items: list[IpTraceLineageItemDTO] = []

    async def list_trace_events(
        self,
        tenant_id: str,
        trace_id: str,
    ) -> list[TraceEvent]:
        return [e for e in self.events if e.tenant_id == tenant_id and e.trace_id == trace_id]

    async def list_trace_events_by_trace_ids(
        self,
        tenant_id: str,
        trace_ids: Sequence[str],
    ) -> dict[str, list[TraceEvent]]:
        target_ids = set(trace_ids)
        grouped: dict[str, list[TraceEvent]] = {}
        for event in self.events:
            if event.tenant_id == tenant_id and event.trace_id in target_ids:
                grouped.setdefault(event.trace_id, []).append(event)
        return grouped

    async def save_trace_event(
        self,
        event: TraceEvent,
    ) -> None:
        self.events.append(event)

    async def save_all_trace_events(
        self,
        events: Sequence[TraceEvent],
    ) -> None:
        self.events.extend(events)

    async def resolve_root_trace_id(
        self,
        tenant_id: str,
        trace_id: str,
    ) -> str:
        _ = tenant_id
        return trace_id

    async def get_trace_lineage(
        self,
        tenant_id: str,
        trace_id: str,
    ) -> list[IpTraceLineageItemDTO]:
        _ = (tenant_id, trace_id)
        return list(self.lineage_items)

    async def find_traces_by_correlation_id(
        self,
        tenant_id: str,
        correlation_id: str,
        *,
        limit: int = 50,
    ) -> list[IpTraceLineageItemDTO]:
        _ = tenant_id
        return [item for item in self.lineage_items if item.correlation_id == correlation_id][
            :limit
        ]

    async def list_recent_traces(
        self,
        tenant_id: str,
        *,
        status: TraceStatus | str | None = None,
        min_replay_count: int | None = None,
        limit: int = 50,
    ) -> list[IpTraceLineageItemDTO]:
        _ = tenant_id
        target_status = status.value if isinstance(status, TraceStatus) else status
        matching = [
            item
            for item in self.lineage_items
            if (target_status is None or str(item.status) == target_status)
            and (min_replay_count is None or item.replay_count >= min_replay_count)
        ]
        ordered = sorted(
            matching,
            key=lambda item: str(item.created_at or ""),
            reverse=True,
        )
        return ordered[:limit]


class DummyReplicaRejectionRepo(ReplicaRejectionRepositoryPort):
    async def save_batch(self, rejections: Sequence[ReplicaRejection]) -> None:
        pass


class DummyEntityMapRepo(GlobalEntityMapRepositoryPort):
    async def save(self, entity_map: GlobalEntityMap) -> None:
        pass

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        return None

    async def get_by_canonical_id(
        self, tenant_id: str, canonical_id: str
    ) -> Sequence[GlobalEntityMap]:
        return ()

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        return None

    async def list_entries(
        self,
        tenant_id: str,
        *,
        entity_domain: str | None = None,
        source_connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[GlobalEntityMap]:
        return ()

    async def list_by_source_ids(
        self,
        tenant_id: str,
        *,
        entity_domain: str,
        source_connection_id: str,
        source_entity_ids: Sequence[str],
    ) -> Sequence[GlobalEntityMap]:
        return ()

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[GlobalEntityMap]:
        _ = (trace_id, tenant_id, limit)
        return ()


class DummyLedgerRepo(NormalizationLedgerRepositoryPort):
    def __init__(self) -> None:
        self.entries: list[NormalizationLedgerEntry] = []

    async def get_latest_version(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> int | None:
        versions = [
            e.replica_version
            for e in self.entries
            if e.tenant_id == tenant_id
            and e.replica_record_id == replica_record_id
            and e.normalizer_id == normalizer_id
        ]
        return max(versions) if versions else None

    async def get_produced_refs(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        matching = [
            e
            for e in self.entries
            if e.tenant_id == tenant_id
            and e.replica_record_id == replica_record_id
            and e.normalizer_id == normalizer_id
        ]
        return matching[-1].produced_canonical_refs if matching else ()

    async def record_entry(self, entry: NormalizationLedgerEntry) -> None:
        self.entries.append(entry)

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizationLedgerEntry]:
        items = [e for e in self.entries if e.tenant_id == tenant_id and e.trace_id == trace_id]
        return items[:limit] if limit is not None else items

    async def list_canonical_types_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for entry in self.entries:
            if entry.tenant_id == tenant_id and entry.trace_id == trace_id:
                for ref in entry.produced_canonical_refs:
                    seen[ref.canonical_type] = None
        return tuple(seen.keys())

    async def list_canonical_refs_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        canonical_type: str | None = None,
    ) -> tuple[ProducedCanonicalRef, ...]:
        seen: dict[tuple[str, str], ProducedCanonicalRef] = {}
        for entry in self.entries:
            if entry.tenant_id == tenant_id and entry.trace_id == trace_id:
                for ref in entry.produced_canonical_refs:
                    if canonical_type is not None and ref.canonical_type != canonical_type:
                        continue
                    seen[(ref.canonical_type, ref.record_id)] = ref
        return tuple(seen.values())


class DummyNormRejectionRepo(NormalizationRejectionRepositoryPort):
    async def record_rejection(self, rejection: NormalizationRejectionEntry) -> None:
        pass


class DummyPendingRefRepo(PendingReferenceRepositoryPort):
    async def record_pending(self, entry: PendingReferenceEntry) -> None:
        pass

    async def resolve_pending_for_target(
        self,
        *,
        tenant_id: str,
        source_connection_id: str,
        target_canonical_type: str,
        target_source_id: str,
    ) -> list[PendingReferenceEntry]:
        return []


class InMemoryQuarantineRecordRepo(QuarantineRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: dict[str, QuarantineRecord] = {}

    async def save(self, record: QuarantineRecord) -> None:
        self.records[record.id] = record

    async def get_by_id(self, record_id: str, tenant_id: str) -> QuarantineRecord | None:
        rec = self.records.get(record_id)
        return rec if rec and rec.tenant_id == tenant_id else None

    async def list_by_tenant(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[QuarantineRecord]:
        items = [
            r
            for r in self.records.values()
            if r.tenant_id == tenant_id
            and (connection_id is None or r.connection_id == connection_id)
        ]
        return items[offset : offset + limit]


class InMemoryStitchRoutingDecisionRepo(StitchRoutingDecisionRepositoryPort):
    def __init__(self) -> None:
        self.decisions: list[StitchRoutingDecision] = []

    async def save(self, decision: StitchRoutingDecision) -> None:
        self.decisions.append(decision)

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[StitchRoutingDecision]:
        items = [d for d in self.decisions if d.tenant_id == tenant_id and d.trace_id == trace_id]
        return items[:limit] if limit is not None else items

    async def delete_older_than_batch(
        self,
        *,
        tenant_id: str,
        cutoff: datetime,
        limit: int = 500,
    ) -> int:
        _ = (tenant_id, cutoff, limit)
        return 0


class InMemorySyncRunRepo(SyncRunRepositoryPort):
    def __init__(self) -> None:
        self.runs: dict[str, SyncRun] = {}

    async def save(self, run: SyncRun) -> None:
        self.runs[run.id] = run

    async def get_by_id(self, run_id: str, tenant_id: str) -> SyncRun | None:
        run = self.runs.get(run_id)
        return run if run is not None and run.tenant_id == tenant_id else None

    async def get_by_trace_id(self, trace_id: str, tenant_id: str) -> Sequence[SyncRun]:
        return [
            r for r in self.runs.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]

    async def get_active_run(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        for r in self.runs.values():
            if (
                r.tenant_id == tenant_id
                and r.connection_id == connection_id
                and r.stream == stream
                and r.status in (SyncRunStatus.PENDING, SyncRunStatus.RUNNING)
            ):
                return r
        return None

    async def get_active_run_for_update(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        return await self.get_active_run(tenant_id, connection_id, stream)

    async def list_active_by_tenant(self, tenant_id: str) -> Sequence[SyncRun]:
        return [
            r
            for r in self.runs.values()
            if r.tenant_id == tenant_id
            and r.status in (SyncRunStatus.PENDING, SyncRunStatus.RUNNING)
        ]

    async def list_stale_active_runs(
        self,
        tenant_id: str,
        *,
        pending_before: datetime,
        running_before: datetime,
    ) -> Sequence[SyncRun]:
        return [
            r
            for r in self.runs.values()
            if r.tenant_id == tenant_id
            and (
                (r.status == SyncRunStatus.PENDING and r.created_at < pending_before)
                or (r.status == SyncRunStatus.RUNNING and r.updated_at < running_before)
            )
        ]

    async def get_latest_generation_id(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> int:
        gen = 0
        for r in self.runs.values():
            if r.tenant_id == tenant_id and r.connection_id == connection_id and r.stream == stream:
                gen = max(gen, r.generation_id)
        return gen

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
        limit: int = 50,
    ) -> Sequence[SyncRun]:
        return [
            r
            for r in self.runs.values()
            if r.tenant_id == tenant_id and r.connection_id == connection_id
        ][:limit]


class InMemoryStreamSyncStateRepo(StreamSyncStateRepositoryPort):
    def __init__(self) -> None:
        self.states: dict[tuple[str, str, str], StreamSyncState] = {}

    async def get_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> StreamSyncState | None:
        return self.states.get((tenant_id, connection_id, stream_name))

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> Sequence[StreamSyncState]:
        return [
            s
            for s in self.states.values()
            if s.tenant_id == tenant_id and s.connection_id == connection_id
        ]

    async def list_by_tenant(self, tenant_id: str) -> Sequence[StreamSyncState]:
        return [s for s in self.states.values() if s.tenant_id == tenant_id]

    async def save(self, state: StreamSyncState) -> None:
        self.states[(state.tenant_id, state.connection_id, state.stream_name)] = state

    async def delete_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> None:
        self.states.pop((tenant_id, connection_id, stream_name), None)


class InMemoryBatchManifestRepo(BatchManifestRepositoryPort):
    def __init__(self) -> None:
        self.manifests: dict[str, BatchManifest] = {}

    async def save(self, manifest: BatchManifest) -> None:
        self.manifests[manifest.id] = manifest

    async def get_by_id(self, tenant_id: str, manifest_id: str) -> BatchManifest | None:
        item = self.manifests.get(manifest_id)
        return item if item is not None and item.tenant_id == tenant_id else None

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[BatchManifest]:
        items = [
            m
            for m in self.manifests.values()
            if m.trace_id == trace_id and m.tenant_id == tenant_id
        ]
        return items[:limit] if limit is not None else items

    async def get_by_sha256(
        self,
        tenant_id: str,
        connection_id: str,
        payload_sha256: str,
    ) -> BatchManifest | None:
        for m in self.manifests.values():
            if (
                m.tenant_id == tenant_id
                and m.connection_id == connection_id
                and m.payload_sha256 == payload_sha256
            ):
                return m
        return None

    async def list_by_connection(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        limit: int = 50,
    ) -> Sequence[BatchManifest]:
        items = [
            m
            for m in self.manifests.values()
            if m.tenant_id == tenant_id
            and (connection_id is None or m.connection_id == connection_id)
        ]
        return items[:limit]

    async def get_reconciliation_summary(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
    ) -> BatchReconciliationSummary:
        _ = (tenant_id, connection_id)
        return BatchReconciliationSummary(
            total_batches=0,
            completed_batches=0,
            failed_batches=0,
            quarantined_batches=0,
            in_progress_batches=0,
            total_expected_rows=0,
            total_valid_rows=0,
            total_quarantined_rows=0,
            total_duplicate_rows=0,
            total_dropped_rows=0,
        )


class InMemoryDataPlaneUoW(IpDataPlaneUnitOfWorkPort):
    def __init__(self) -> None:
        self.inbound_records = InMemoryInboundRecordRepo()
        self.replica_records = InMemoryReplicaRecordRepo()
        self.replica_rejections = DummyReplicaRejectionRepo()
        self.normalized_records = InMemoryNormalizedRecordRepo()
        self.entity_maps = DummyEntityMapRepo()
        self.outbound_records = InMemoryOutboundRecordRepo()
        self.quarantine_records = InMemoryQuarantineRecordRepo()
        self.normalization_ledger = DummyLedgerRepo()
        self.normalization_rejections = DummyNormRejectionRepo()
        self.pending_references = DummyPendingRefRepo()
        self.sync_runs = InMemorySyncRunRepo()
        self.stream_sync_states = InMemoryStreamSyncStateRepo()
        self.batch_manifests = InMemoryBatchManifestRepo()
        self.traces = InMemoryTraceRepo()
        self.routing_decisions = InMemoryStitchRoutingDecisionRepo()
        self.committed = False

    async def __aenter__(self) -> InMemoryDataPlaneUoW:
        return self

    async def __aexit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        pass

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        _ = (tenant_id, idempotency_key)
        return True

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        _ = (tenant_id, idempotency_key)

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        _ = envelope

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        _ = lock_key


class InMemoryDataPlaneUoWProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(
        self,
        uow: InMemoryDataPlaneUoW,
        *,
        missing_tenant_ids: set[str] | None = None,
    ) -> None:
        self._uow = uow
        self._missing_tenant_ids = missing_tenant_ids or set()

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        if tenant_id in self._missing_tenant_ids:
            return Result.err(TenantShardNotFoundError.for_tenant(tenant_id))
        return Result.ok(("shard_01", "in-memory://shard-01"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        yield self._uow
