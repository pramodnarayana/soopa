"""Use case for fetching the end-to-end 5-layer waterfall snapshot of an IP trace.

Architectural boundary:
Trace assembly reads strictly engine-owned pipeline/observability tables
(`sync_runs`, `inbound_records`, `replica_records`, `replica_rejections`,
`normalization_ledger`, `normalization_rejections`, `global_entity_map`,
`stitch_routing_decisions`, `outbound_records`, `ip_trace_events`) and NEVER
queries vertical L3 canonical business tables. L3 business payloads are fetched
on-demand through `GET /records/normalized`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from strace.domain import (
    TraceEvent,
    TraceLineageContext,
    extract_deepest_lineage_context,
)

from ip.engine.application.responses import CanonicalRecordRefDTO, IpTraceDTO
from ip.engine.application.use_cases.records.payload_hydrator import WirePayloadHydrator
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.exceptions import IpError, Result, TraceNotFoundError
from ip.engine.domain.intervals.enums import BatchManifestStatus
from ip.engine.domain.intervals.models import BatchManifest
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.replication.enums import SyncRunStatus
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord, ReplicaRejection
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.domain.stitch.routing_decision import (
    StitchRoutingDecision,
    StitchRoutingOutcome,
)
from ip.engine.domain.trace import IpTraceStatus, map_outbound_status_to_trace_status
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)


@dataclass(frozen=True, kw_only=True)
class UpstreamTraceStages:
    """Hydrated L1, L2, and L3 ledger-ref upstream records for a partial-stage replay trace."""

    inbound_record: InboundRecord | None
    replica_records: list[ReplicaRecord]
    canonical_refs: list[CanonicalRecordRefDTO]


@dataclass(frozen=True, kw_only=True)
class GetIpTraceQuery:
    """Query to fetch the bounded 5-layer trace snapshot for a single trace_id."""

    tenant_id: str
    trace_id: str
    hydrate_payloads: bool = False
    stage_limit: int = 50


class GetIpTraceUseCase:
    """Assembles the 5-layer waterfall trace projection strictly from engine-owned pipeline tables."""

    def __init__(
        self,
        uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        *,
        tiered_storage: TieredStoragePort | None = None,
    ) -> None:
        self._uow_provider = uow_provider
        self._tiered_storage = tiered_storage

    @staticmethod
    def _ledger_entries_to_canonical_refs(
        entries: Sequence[NormalizationLedgerEntry],
        *,
        limit: int | None = None,
    ) -> list[CanonicalRecordRefDTO]:
        refs: list[CanonicalRecordRefDTO] = []
        seen_keys: set[tuple[str, str]] = set()
        for entry in entries:
            for produced_ref in entry.produced_canonical_refs:
                canonical_type = produced_ref.canonical_type
                record_id = produced_ref.record_id
                key = (canonical_type, record_id)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                refs.append(
                    CanonicalRecordRefDTO(
                        canonical_type=canonical_type,
                        record_id=record_id,
                        replica_record_id=entry.replica_record_id,
                        normalizer_id=entry.normalizer_id,
                        outcome=entry.outcome.value,
                        trace_id=entry.trace_id,
                        correlation_id=entry.correlation_id,
                        created_at=entry.created_at,
                    )
                )
                if limit is not None and len(refs) >= limit:
                    return refs
        return refs

    @staticmethod
    def _derive_sync_run_status(sync_runs: Sequence[SyncRun]) -> IpTraceStatus:
        if not sync_runs:
            return IpTraceStatus.UNKNOWN
        latest_status = sync_runs[-1].status
        status_map: dict[SyncRunStatus, IpTraceStatus] = {
            SyncRunStatus.PENDING: IpTraceStatus.PENDING,
            SyncRunStatus.RUNNING: IpTraceStatus.PENDING,
            SyncRunStatus.SUCCEEDED: IpTraceStatus.PROCESSED,
            SyncRunStatus.SKIPPED_ALREADY_ACTIVE: IpTraceStatus.PROCESSED,
            SyncRunStatus.FAILED: IpTraceStatus.FAILED,
            SyncRunStatus.CANCELLED: IpTraceStatus.FAILED,
        }
        return status_map.get(latest_status, IpTraceStatus.UNKNOWN)

    @staticmethod
    def _derive_outbound_status(outbound_records: Sequence[OutboundRecord]) -> IpTraceStatus:
        for out in outbound_records:
            mapped = map_outbound_status_to_trace_status(out.status)
            if mapped in {IpTraceStatus.FAILED, IpTraceStatus.DEAD_LETTERED}:
                return mapped
            if out.response_status_code is not None and out.response_status_code >= 400:
                return IpTraceStatus.FAILED
        return map_outbound_status_to_trace_status(outbound_records[-1].status)

    @staticmethod
    def _derive_batch_manifest_status(batch_manifests: Sequence[BatchManifest]) -> IpTraceStatus:
        if not batch_manifests:
            return IpTraceStatus.UNKNOWN
        for manifest in batch_manifests:
            if manifest.status is BatchManifestStatus.QUARANTINED:
                return IpTraceStatus.DEAD_LETTERED
            if manifest.status is BatchManifestStatus.FAILED:
                return IpTraceStatus.FAILED
        latest = batch_manifests[-1].status
        if latest is BatchManifestStatus.COMPLETED:
            return IpTraceStatus.PROCESSED
        if latest is BatchManifestStatus.PROCESSING:
            return IpTraceStatus.PENDING
        return IpTraceStatus.INGESTED

    @staticmethod
    def derive_overall_status(
        *,
        outbound_records: Sequence[OutboundRecord],
        normalization_rejections: Sequence[NormalizationRejectionEntry],
        canonical_refs: Sequence[CanonicalRecordRefDTO],
        replica_rejections: Sequence[ReplicaRejection],
        replica_records: Sequence[ReplicaRecord],
        inbound_record: InboundRecord | None,
        stitch_routing_decisions: Sequence[StitchRoutingDecision] = (),
        sync_runs: Sequence[SyncRun] = (),
        batch_manifests: Sequence[BatchManifest] = (),
    ) -> IpTraceStatus:
        """Derives the overall trace lifecycle status prioritizing terminal failures across all stages."""
        if any(r.status in {SyncRunStatus.FAILED, SyncRunStatus.CANCELLED} for r in sync_runs):
            return IpTraceStatus.FAILED
        if outbound_records:
            return GetIpTraceUseCase._derive_outbound_status(outbound_records)
        if any(d.outcome == StitchRoutingOutcome.FAILED for d in stitch_routing_decisions):
            return IpTraceStatus.FAILED
        if any(
            m.status in {BatchManifestStatus.FAILED, BatchManifestStatus.QUARANTINED}
            for m in batch_manifests
        ):
            return GetIpTraceUseCase._derive_batch_manifest_status(batch_manifests)
        if normalization_rejections or replica_rejections:
            return IpTraceStatus.REJECTED
        if canonical_refs:
            return IpTraceStatus.NORMALIZED
        if replica_records:
            return IpTraceStatus.REPLICATED
        if batch_manifests:
            return GetIpTraceUseCase._derive_batch_manifest_status(batch_manifests)
        if inbound_record is not None:
            has_http_err = (
                inbound_record.response_status_code is not None
                and inbound_record.response_status_code >= 400
            )
            return IpTraceStatus.FAILED if has_http_err else IpTraceStatus.INGESTED
        return GetIpTraceUseCase._derive_sync_run_status(sync_runs)

    @staticmethod
    def extract_lineage_context(
        *,
        trace_id: str,
        outbound_records: Sequence[OutboundRecord],
        inbound_record: InboundRecord | None,
        replica_records: Sequence[ReplicaRecord],
        trace_events: Sequence[TraceEvent],
        entity_mappings: Sequence[GlobalEntityMap] = (),
        canonical_refs: Sequence[CanonicalRecordRefDTO] = (),
        stitch_routing_decisions: Sequence[StitchRoutingDecision] = (),
        sync_runs: Sequence[SyncRun] = (),
        batch_manifests: Sequence[BatchManifest] = (),
    ) -> TraceLineageContext:
        """Extracts parent_trace_id, original_trace_id, replay_count, and correlation_id from the deepest stage."""
        fallback_correlation_id: str | None = None
        if canonical_refs and canonical_refs[-1].correlation_id:
            fallback_correlation_id = canonical_refs[-1].correlation_id
        elif replica_records:
            fallback_correlation_id = replica_records[-1].correlation_id
        elif batch_manifests:
            fallback_correlation_id = batch_manifests[-1].correlation_id
        elif stitch_routing_decisions:
            fallback_correlation_id = stitch_routing_decisions[-1].correlation_id
        elif trace_events:
            fallback_correlation_id = trace_events[-1].correlation_id
        elif sync_runs:
            fallback_correlation_id = sync_runs[-1].correlation_id

        return extract_deepest_lineage_context(
            trace_id=trace_id,
            stages_deepest_first=(
                outbound_records,
                entity_mappings,
                batch_manifests,
                replica_records,
                (inbound_record,) if inbound_record is not None else (),
            ),
            fallback_correlation_id=fallback_correlation_id,
        )

    @classmethod
    async def _hydrate_parent_hop(
        cls,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        parent_id: str,
        stages: UpstreamTraceStages,
        allow_hydrate_inbound: bool,
        allow_hydrate_replica: bool,
        allow_hydrate_canonical: bool,
        stage_limit: int | None,
    ) -> tuple[UpstreamTraceStages, str | None]:
        inbound_record = stages.inbound_record
        replica_records = stages.replica_records
        canonical_refs = stages.canonical_refs
        next_parent_id: str | None = None

        if allow_hydrate_canonical and not canonical_refs:
            parent_ledger = await uow.normalization_ledger.list_by_trace_id(
                tenant_id=tenant_id,
                trace_id=parent_id,
                limit=stage_limit,
            )
            parent_refs = cls._ledger_entries_to_canonical_refs(parent_ledger, limit=stage_limit)
            if parent_refs:
                canonical_refs = parent_refs

        if allow_hydrate_replica and not replica_records:
            p_reps = list(
                await uow.replica_records.get_by_trace_id(parent_id, tenant_id, limit=stage_limit)
            )
            if p_reps:
                replica_records = p_reps
                next_parent_id = p_reps[0].parent_trace_id

        if allow_hydrate_inbound and inbound_record is None:
            p_inbs = await uow.inbound_records.get_by_trace_id(parent_id, tenant_id, limit=1)
            if p_inbs:
                inbound_record = p_inbs[-1]
                next_parent_id = next_parent_id or inbound_record.parent_trace_id

        if next_parent_id is None:
            p_outs = await uow.outbound_records.get_by_trace_id(parent_id, tenant_id, limit=1)
            if p_outs:
                next_parent_id = p_outs[0].parent_trace_id

        return (
            UpstreamTraceStages(
                inbound_record=inbound_record,
                replica_records=replica_records,
                canonical_refs=canonical_refs,
            ),
            next_parent_id,
        )

    @classmethod
    async def _hydrate_upstream_stages(
        cls,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        parent_trace_id: str | None,
        inbound_record: InboundRecord | None,
        replica_records: list[ReplicaRecord],
        canonical_refs: list[CanonicalRecordRefDTO],
        allow_hydrate_inbound: bool = True,
        allow_hydrate_replica: bool = True,
        allow_hydrate_canonical: bool = True,
        stage_limit: int | None = None,
    ) -> UpstreamTraceStages:
        stages = UpstreamTraceStages(
            inbound_record=inbound_record,
            replica_records=replica_records,
            canonical_refs=canonical_refs,
        )
        if not (allow_hydrate_inbound or allow_hydrate_replica or allow_hydrate_canonical):
            return stages
        current_parent_id = parent_trace_id
        for _ in range(10):
            if not current_parent_id:
                break
            stages, next_parent_id = await cls._hydrate_parent_hop(
                uow,
                tenant_id=tenant_id,
                parent_id=current_parent_id,
                stages=stages,
                allow_hydrate_inbound=allow_hydrate_inbound,
                allow_hydrate_replica=allow_hydrate_replica,
                allow_hydrate_canonical=allow_hydrate_canonical,
                stage_limit=stage_limit,
            )
            inbound_done = (not allow_hydrate_inbound) or (stages.inbound_record is not None)
            replica_done = (not allow_hydrate_replica) or bool(stages.replica_records)
            canonical_done = (not allow_hydrate_canonical) or bool(stages.canonical_refs)
            if inbound_done and replica_done and canonical_done:
                break
            current_parent_id = next_parent_id
        return stages

    @classmethod
    async def assemble_in_uow(
        cls,
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        trace_id: str,
        stage_limit: int | None = 50,
    ) -> IpTraceDTO | None:
        """Assembles the 5-layer IpTraceDTO strictly from engine-owned Data Plane tables."""
        bounded_limit: int | None = (
            max(1, min(stage_limit, 200)) if stage_limit is not None else None
        )
        inb_list = await uow.inbound_records.get_by_trace_id(
            trace_id,
            tenant_id,
            limit=1,
        )
        inbound_record = inb_list[-1] if inb_list else None
        replica_records = list(
            await uow.replica_records.get_by_trace_id(
                trace_id,
                tenant_id,
                limit=bounded_limit,
            )
        )
        replica_rejections = list(
            await uow.replica_rejections.get_by_trace_id(
                trace_id,
                tenant_id,
                limit=bounded_limit,
            )
        )
        ledger_entries = await uow.normalization_ledger.list_by_trace_id(
            tenant_id=tenant_id,
            trace_id=trace_id,
            limit=bounded_limit,
        )
        canonical_refs = cls._ledger_entries_to_canonical_refs(
            ledger_entries,
            limit=bounded_limit,
        )
        normalization_rejections = list(
            await uow.normalization_rejections.get_by_trace_id(
                trace_id,
                tenant_id,
                limit=bounded_limit,
            )
        )
        entity_mappings = list(
            await uow.entity_maps.get_by_trace_id(
                trace_id,
                tenant_id,
                limit=bounded_limit,
            )
        )
        outbound_records = list(
            await uow.outbound_records.get_by_trace_id(
                trace_id,
                tenant_id,
                limit=bounded_limit,
            )
        )
        stitch_routing_decisions = list(
            await uow.routing_decisions.list_by_trace_id(
                tenant_id=tenant_id,
                trace_id=trace_id,
                limit=bounded_limit,
            )
        )
        raw_events = list(await uow.traces.list_trace_events(tenant_id, trace_id))
        trace_events = raw_events[-bounded_limit:] if bounded_limit is not None else raw_events
        sync_runs = list(await uow.sync_runs.get_by_trace_id(trace_id, tenant_id))
        batch_manifests = list(await uow.batch_manifests.get_by_trace_id(trace_id, tenant_id))

        if not any(
            (
                inbound_record is not None,
                replica_records,
                replica_rejections,
                canonical_refs,
                normalization_rejections,
                entity_mappings,
                outbound_records,
                stitch_routing_decisions,
                trace_events,
                sync_runs,
                batch_manifests,
            )
        ):
            return None

        lineage_ctx = cls.extract_lineage_context(
            trace_id=trace_id,
            outbound_records=outbound_records,
            inbound_record=inbound_record,
            replica_records=replica_records,
            trace_events=trace_events,
            entity_mappings=entity_mappings,
            canonical_refs=canonical_refs,
            stitch_routing_decisions=stitch_routing_decisions,
            sync_runs=sync_runs,
            batch_manifests=batch_manifests,
        )

        has_own_ingest = inbound_record is not None
        has_own_replica = bool(replica_records or replica_rejections)
        has_own_normalize = bool(canonical_refs or normalization_rejections)

        upstream = await cls._hydrate_upstream_stages(
            uow,
            tenant_id=tenant_id,
            parent_trace_id=lineage_ctx.parent_trace_id,
            inbound_record=inbound_record,
            replica_records=replica_records,
            canonical_refs=canonical_refs,
            allow_hydrate_inbound=not has_own_ingest,
            allow_hydrate_replica=not has_own_ingest and not has_own_replica,
            allow_hydrate_canonical=(
                not has_own_ingest and not has_own_replica and not has_own_normalize
            ),
            stage_limit=bounded_limit,
        )

        overall_status = cls.derive_overall_status(
            outbound_records=outbound_records,
            normalization_rejections=normalization_rejections,
            canonical_refs=upstream.canonical_refs,
            replica_rejections=replica_rejections,
            replica_records=upstream.replica_records,
            inbound_record=upstream.inbound_record,
            stitch_routing_decisions=stitch_routing_decisions,
            sync_runs=sync_runs,
            batch_manifests=batch_manifests,
        )

        return IpTraceDTO(
            trace_id=trace_id,
            tenant_id=tenant_id,
            correlation_id=lineage_ctx.correlation_id,
            original_trace_id=lineage_ctx.original_trace_id,
            parent_trace_id=lineage_ctx.parent_trace_id,
            replay_count=lineage_ctx.replay_count,
            status=overall_status,
            inbound_record=upstream.inbound_record,
            replica_records=tuple(upstream.replica_records),
            replica_rejections=tuple(replica_rejections),
            canonical_refs=tuple(upstream.canonical_refs),
            normalization_rejections=tuple(normalization_rejections),
            entity_mappings=tuple(entity_mappings),
            outbound_records=tuple(outbound_records),
            stitch_routing_decisions=tuple(stitch_routing_decisions),
            trace_events=tuple(trace_events),
        )

    async def execute(self, query: GetIpTraceQuery) -> Result[IpTraceDTO, IpError]:
        shard_res = await self._uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())

        shard_id, shard_dsn = shard_res.unwrap()
        async with self._uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as uow:
            trace = await self.assemble_in_uow(
                uow,
                tenant_id=query.tenant_id,
                trace_id=query.trace_id,
                stage_limit=query.stage_limit,
            )
        if trace is None:
            return Result.err(TraceNotFoundError.for_trace(query.trace_id))
        if query.hydrate_payloads and self._tiered_storage is not None:
            await WirePayloadHydrator(self._tiered_storage).hydrate_trace(trace)
        return Result.ok(trace)


__all__ = ["GetIpTraceQuery", "GetIpTraceUseCase", "UpstreamTraceStages"]
