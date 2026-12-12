"""Isolated stage replay processor for PipelineStage.HYDRATE (Stitch)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ip.engine.application.responses import CanonicalRecordRefDTO, IpTraceDTO
from ip.engine.application.use_cases.replay.stage_replay_processor import (
    StageReplayOutcome,
    StageReplayProcessorPort,
    StageReplayRequest,
)
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.exceptions import IpError, ReplayStageNotAvailableError, Result
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    ProducedCanonicalRef,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkPort

STITCH_REPLAY_NORMALIZER_ID = "ip.stitch_replay"


class StitchStageReplayProcessor(StageReplayProcessorPort):
    """Clones NormalizedRecords for stitch replay without coupling replay orchestration to normalization aggregates."""

    stage: PipelineStage = PipelineStage.HYDRATE

    async def replay(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        trace: IpTraceDTO,
        request: StageReplayRequest,
    ) -> Result[StageReplayOutcome, IpError]:
        if trace.canonical_refs:
            refs_by_type: dict[str, list[str]] = {}
            for ref in trace.canonical_refs:
                refs_by_type.setdefault(ref.canonical_type, []).append(ref.record_id)
            normalized_records = tuple(
                await uow.normalized_records.get_by_ids(
                    trace.tenant_id,
                    refs_by_type=refs_by_type,
                )
            )
        else:
            canonical_types = tuple(
                dict.fromkeys(
                    ctype
                    for ctype in (
                        *(d.canonical_event_type for d in trace.stitch_routing_decisions),
                        *(m.entity_domain for m in trace.entity_mappings),
                    )
                    if ctype
                )
            )
            normalized_records = tuple(
                await uow.normalized_records.get_by_trace_id(
                    request.parent_trace_id,
                    trace.tenant_id,
                    canonical_types=canonical_types or None,
                )
            )
        if not normalized_records:
            return Result.err(
                ReplayStageNotAvailableError.for_stage(
                    request.parent_trace_id,
                    request.stage_label,
                    f"Trace '{request.parent_trace_id}' has no NormalizedRecord to stitch.",
                )
            )

        if request.target_record_id is not None:
            matched = tuple(r for r in normalized_records if r.id == request.target_record_id)
            if not matched:
                return Result.err(
                    ReplayStageNotAvailableError.for_stage(
                        request.parent_trace_id,
                        request.stage_label,
                        f"Target NormalizedRecord '{request.target_record_id}' was not found on trace '{request.parent_trace_id}'.",
                    )
                )
            target_records = matched
        elif request.modified_payload is not None:
            target_records = (normalized_records[-1],)
        else:
            target_records = normalized_records

        ref_by_record_id = {ref.record_id: ref for ref in trace.canonical_refs}
        replayed_refs: list[ProducedCanonicalRef] = []
        for idx, norm in enumerate(target_records):
            cloned_norm = norm.clone_for_replay(
                new_trace_id=request.new_trace_id,
                parent_trace_id=request.parent_trace_id,
                original_trace_id=request.original_trace_id,
                replay_count=request.next_replay_count,
                modified_canonical_data=(
                    dict(request.modified_payload) if request.modified_payload is not None else None
                ),
                actor=request.actor,
            )
            if idx > 0:
                cloned_norm.clear_trace_events()
            await uow.normalized_records.save(cloned_norm)
            replayed_refs.append(
                ProducedCanonicalRef(
                    canonical_type=norm.canonical_type,
                    record_id=norm.id,
                    source_id=norm.source_id,
                )
            )

        if replayed_refs:
            await self._record_replay_ledger_entries(
                uow=uow,
                trace=trace,
                request=request,
                ref_by_record_id=ref_by_record_id,
                replayed_refs=replayed_refs,
            )

        return Result.ok(
            StageReplayOutcome(
                original_trace_id=request.original_trace_id,
                parent_trace_id=request.parent_trace_id,
                new_trace_id=request.new_trace_id,
                replay_count=request.next_replay_count,
                correlation_id=request.correlation_id,
            )
        )

    @staticmethod
    async def _record_replay_ledger_entries(
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        trace: IpTraceDTO,
        request: StageReplayRequest,
        ref_by_record_id: Mapping[str, CanonicalRecordRefDTO],
        replayed_refs: Sequence[ProducedCanonicalRef],
    ) -> None:
        version_by_replica_id = {rep.id: rep.version for rep in trace.replica_records}
        grouped_refs: dict[tuple[str, str], list[ProducedCanonicalRef]] = {}
        for produced_ref in replayed_refs:
            source_meta = ref_by_record_id.get(produced_ref.record_id)
            replica_id = (
                source_meta.replica_record_id
                if source_meta is not None
                else request.parent_trace_id
            )
            normalizer_id = (
                source_meta.normalizer_id
                if source_meta is not None
                else STITCH_REPLAY_NORMALIZER_ID
            )
            grouped_refs.setdefault((replica_id, normalizer_id), []).append(produced_ref)

        for (replica_id, normalizer_id), refs in grouped_refs.items():
            actual_version = version_by_replica_id.get(replica_id, 0)
            replay_ledger = NormalizationLedgerEntry.create(
                tenant_id=trace.tenant_id,
                replica_record_id=replica_id,
                replica_version=actual_version,
                normalizer_id=normalizer_id,
                produced_canonical_refs=tuple(refs),
                outcome=NormalizationOutcome.NORMALIZED,
                trace_id=request.new_trace_id,
                correlation_id=request.correlation_id,
                parent_trace_id=request.parent_trace_id,
                original_trace_id=request.original_trace_id,
                replay_count=request.next_replay_count,
            )
            await uow.normalization_ledger.record_entry(replay_ledger)


__all__ = ["StitchStageReplayProcessor"]
