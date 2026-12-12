"""Universal Layer 3 Canonical Normalization Use Case.

Orchestrates transforming Layer 2 Replica snapshots into Layer 3 Canonical domain entities
using internal in-process `StreamNormalizerPort` implementations (resolved automatically by
`(app_id, stream_name)` with `GenericSchemaNormalizer` fallback — zero Control Plane DB
queries, zero version suffixes, zero shadow deployment modes).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import structlog
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id
from structlog.typing import FilteringBoundLogger

from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    format_gem_source_lock_key,
)
from ip.engine.domain.constants import RETURN_LEG_STREAM_SUFFIX, IpIdPrefix
from ip.engine.domain.dispatch.enums import FailureDisposition
from ip.engine.domain.exceptions import (
    IpError,
    NormalizationFailedError,
    ReplicaRecordNotFoundError,
    Result,
)
from ip.engine.domain.normalization.dtos import (
    CanonicalDraft,
    ReplicaSnapshot,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.enums import (
    NormalizationOutcome,
    NormalizationRejectionReason,
    RuleSeverity,
)
from ip.engine.domain.normalization.event_policies import (
    STANDALONE_OUTBOX_EVENT_POLICY,
    VERSION_MONOTONIC_IDEMPOTENCY_POLICY,
)
from ip.engine.domain.normalization.events import CanonicalRecordChangedEvent
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
    PendingReferenceEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.normalization.normalized_record import (
    GlobalEntityMap,
)
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.ports.outbound.canonical_writer_port import (
    CanonicalEntityRegistryPort,
    CanonicalWriterRegistryPort,
)
from ip.engine.ports.outbound.normalization_error_policy_port import (
    NormalizationErrorPolicyPort,
)
from ip.engine.ports.outbound.pipeline_event_policy_port import (
    NormalizationEventPolicyPort,
    NormalizationIdempotencyPolicyPort,
)
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.transformer_port import (
    StreamNormalizerPort,
    StreamNormalizerRegistryPort,
)
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class NormalizeReplicaRecordCommand:
    """Command triggering universal Layer 3 normalization for an extracted replica record."""

    tenant_id: str
    connection_id: str
    stream: str
    replica_record_id: str
    replica_version: int
    trace_id: str
    app_id: str = ""
    canonical_entity_type: str | None = None
    connection_entity_id: str | None = None
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0


@dataclass(frozen=True)
class NormalizeReplicaRecordResultDTO:
    """Result payload from the universal Layer 3 normalization engine."""

    outcome: NormalizationOutcome
    canonical_refs_produced: tuple[ProducedCanonicalRef, ...] = ()
    canonical_events: tuple[CanonicalRecordChangedEvent, ...] = ()
    rejections_count: int = 0
    resolved_references_count: int = 0
    error_detail: str | None = None
    canonical_payloads: Mapping[tuple[str, str], JsonDict] = field(default_factory=dict)


class NormalizeReplicaRecordUseCase:
    """Pure Data Plane Layer 3 normalization engine with zero Control Plane DB dependencies."""

    def __init__(
        self,
        *,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        normalizer_registry: StreamNormalizerRegistryPort,
        entity_registry: CanonicalEntityRegistryPort,
        writer_registry: CanonicalWriterRegistryPort,
        error_policy: NormalizationErrorPolicyPort,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
    ) -> None:
        self._data_plane_uow_provider = data_plane_uow_provider
        self._normalizer_registry = normalizer_registry
        self._entity_registry = entity_registry
        self._writer_registry = writer_registry
        self._error_policy = error_policy
        self._runtime_config_registry = runtime_config_registry

    def _resolve_normalizer(
        self,
        command: NormalizeReplicaRecordCommand,
    ) -> Result[StreamNormalizerPort, IpError]:
        app_id = command.app_id.strip()
        canonical_entity_type = (
            command.canonical_entity_type.strip()
            if command.canonical_entity_type and command.canonical_entity_type.strip()
            else None
        )
        if self._runtime_config_registry is not None:
            if not app_id:
                conn_meta = self._runtime_config_registry.get_connection(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                )
                if conn_meta is not None:
                    app_id = conn_meta.app_id
            if canonical_entity_type is None:
                entity_meta = self._runtime_config_registry.get_connection_entity(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream,
                )
                if entity_meta is not None and entity_meta.canonical_entity_type:
                    canonical_entity_type = entity_meta.canonical_entity_type
            if not app_id and self._normalizer_registry.has_app_specific_bindings(command.stream):
                return Result.err(
                    NormalizationFailedError(
                        message=(
                            f"Cannot resolve vendor normalizer for stream '{command.stream}' "
                            f"on connection '{command.connection_id}': connection metadata not yet "
                            "hydrated in local Data Plane config registry."
                        ),
                        disposition=FailureDisposition.RETRY,
                    )
                )
        return Result.ok(
            self._normalizer_registry.resolve_for_stream(
                app_id=app_id,
                stream_name=command.stream,
                canonical_entity_type=canonical_entity_type,
            )
        )

    def resolve_normalizer_for_stream(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        app_id: str = "",
        canonical_entity_type: str | None = None,
    ) -> Result[StreamNormalizerPort, IpError]:
        """Public helper resolving the internal L3 normalizer for a stream without executing it."""
        return self._resolve_normalizer(
            NormalizeReplicaRecordCommand(
                tenant_id=tenant_id,
                connection_id=connection_id,
                stream=stream,
                replica_record_id="",
                replica_version=0,
                trace_id="",
                app_id=app_id,
                canonical_entity_type=canonical_entity_type,
            )
        )

    async def execute(
        self,
        command: NormalizeReplicaRecordCommand,
        *,
        idempotency_policy: NormalizationIdempotencyPolicyPort | None = None,
    ) -> Result[NormalizeReplicaRecordResultDTO, IpError]:
        """Executes standalone L3 normalization for a single replica inside a tenant Data Plane UoW."""
        bound_logger: FilteringBoundLogger = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream,
            replica_record_id=command.replica_record_id,
            replica_version=command.replica_version,
            trace_id=command.trace_id,
        )
        bound_logger.info("l3_normalization_started")

        shard_info_result = await self._data_plane_uow_provider.resolve_shard_info(
            command.tenant_id
        )
        if shard_info_result.is_err:
            bound_logger.error(
                "tenant_shard_resolution_failed",
                error=shard_info_result.unwrap_err().message,
            )
            return Result.err(shard_info_result.unwrap_err())

        shard_id, shard_dsn = shard_info_result.unwrap()
        async with self._data_plane_uow_provider.get_data_plane_uow(
            command.tenant_id, shard_id, shard_dsn
        ) as uow:
            result = await self.normalize_replica_in_uow(
                uow=uow,
                command=command,
                event_policy=STANDALONE_OUTBOX_EVENT_POLICY,
                idempotency_policy=idempotency_policy,
            )
            if result.is_ok:
                await uow.commit()
            return result

    async def normalize_replica_in_uow(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        command: NormalizeReplicaRecordCommand,
        replica: ReplicaRecord | None = None,
        event_policy: NormalizationEventPolicyPort | None = None,
        idempotency_policy: NormalizationIdempotencyPolicyPort | None = None,
    ) -> Result[NormalizeReplicaRecordResultDTO, IpError]:
        """Executes Layer 3 normalization inside a caller-managed Data Plane UoW."""
        effective_policy = event_policy or STANDALONE_OUTBOX_EVENT_POLICY
        effective_idempotency = idempotency_policy or VERSION_MONOTONIC_IDEMPOTENCY_POLICY
        normalizer_res = self._resolve_normalizer(command)
        if normalizer_res.is_err:
            return Result.err(normalizer_res.unwrap_err())
        normalizer = normalizer_res.unwrap()
        normalizer_id = normalizer.normalizer_id
        bound_logger: FilteringBoundLogger = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream,
            replica_record_id=command.replica_record_id,
            replica_version=command.replica_version,
            trace_id=command.trace_id,
            normalizer_id=normalizer_id,
        )

        # 1. Polymorphic Idempotency guard (allows explicit replays & backfills to reprocess)
        latest_version = await uow.normalization_ledger.get_latest_version(
            tenant_id=command.tenant_id,
            replica_record_id=command.replica_record_id,
            normalizer_id=normalizer_id,
        )
        if effective_idempotency.should_skip(
            latest_version=latest_version,
            replica_version=command.replica_version,
            replay_count=command.replay_count,
        ):
            bound_logger.info("l3_normalization_skipped_stale", latest_version=latest_version)
            return Result.ok(
                NormalizeReplicaRecordResultDTO(outcome=NormalizationOutcome.SKIPPED_STALE)
            )

        # 2. Fetch L2 Replica Snapshot
        resolved_replica = replica
        if resolved_replica is None:
            resolved_replica = await uow.replica_records.get_by_id(
                command.tenant_id, command.replica_record_id
            )
        if resolved_replica is None:
            bound_logger.error("replica_record_not_found")
            return Result.err(ReplicaRecordNotFoundError.for_id(command.replica_record_id))

        # 3. Handle Tombstone Cascade Soft-Delete
        if resolved_replica.deleted_at is not None:
            return await self._handle_tombstone(
                uow=uow,
                command=command,
                normalizer_id=normalizer_id,
                event_policy=effective_policy,
                bound_logger=bound_logger,
            )

        snapshot = ReplicaSnapshot(
            id=resolved_replica.id,
            connection_id=resolved_replica.connection_id,
            stream=resolved_replica.stream,
            record_key=resolved_replica.record_key,
            version=resolved_replica.version,
            data=resolved_replica.data,
            is_deleted=resolved_replica.deleted_at is not None,
        )
        resolved_entity_id = (
            command.connection_entity_id.strip()
            if command.connection_entity_id and command.connection_entity_id.strip()
            else None
        )
        if resolved_entity_id is None and self._runtime_config_registry is not None:
            entity_meta = self._runtime_config_registry.get_connection_entity(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream,
            )
            if entity_meta is not None:
                resolved_entity_id = entity_meta.id

        context = TransformationContext(
            connection_id=command.connection_id,
            stream=command.stream,
            tenant_id=command.tenant_id,
            trace_id=command.trace_id,
            correlation_id=command.correlation_id,
            connection_entity_id=resolved_entity_id,
        )

        # 4. Execute pure normalizer
        norm_result, early_return = await self._run_normalizer(
            uow=uow,
            normalizer=normalizer,
            snapshot=snapshot,
            context=context,
            command=command,
            bound_logger=bound_logger,
        )
        if early_return is not None or norm_result is None:
            return early_return or Result.err(
                NormalizationFailedError(
                    message=f"Normalizer '{normalizer_id}' produced no result.",
                    disposition=FailureDisposition.FAIL,
                )
            )

        ledger_entry = NormalizationLedgerEntry.begin(
            tenant_id=command.tenant_id,
            replica_record_id=command.replica_record_id,
            replica_version=command.replica_version,
            normalizer_id=normalizer_id,
            trace_id=command.trace_id,
            correlation_id=command.correlation_id,
            parent_trace_id=command.parent_trace_id,
            original_trace_id=command.original_trace_id,
            replay_count=command.replay_count,
        )

        # 5. Record explicit normalizer rejections
        rejections_count = await self._record_normalizer_rejections(
            uow, command, normalizer_id, norm_result
        )

        # 6. Evaluate quality rules, resolve references, and upsert canonical records
        (
            current_produced_refs,
            qr_rej_count,
            accepted_payloads,
        ) = await self._apply_drafts_and_references(
            uow=uow,
            ledger_entry=ledger_entry,
            command=command,
            normalizer_id=normalizer_id,
            drafts=norm_result.drafts,
        )
        rejections_count += qr_rej_count

        # 7. Tombstone unseen previous drafts
        await self._tombstone_unseen_drafts(
            uow=uow,
            ledger_entry=ledger_entry,
            command=command,
            normalizer_id=normalizer_id,
            current_produced_refs=current_produced_refs,
        )

        # 8. Back-patch late-arriving pending references
        resolved_count = await self._resolve_late_arriving_references(
            uow=uow,
            ledger_entry=ledger_entry,
            command=command,
            current_produced_refs=current_produced_refs,
        )

        # 9. Finalize ledger & apply event policy
        outcome = ledger_entry.complete_normalization(rejections_count=rejections_count)
        canonical_events = effective_policy.prepare_ledger_for_persistence(ledger_entry)
        await uow.normalization_ledger.record_entry(ledger_entry)

        bound_logger.info(
            "l3_normalization_completed",
            outcome=outcome.value,
            produced_count=len(current_produced_refs),
            rejections_count=rejections_count,
            resolved_refs_count=resolved_count,
        )
        return Result.ok(
            NormalizeReplicaRecordResultDTO(
                outcome=outcome,
                canonical_refs_produced=ledger_entry.produced_canonical_refs,
                canonical_events=canonical_events,
                rejections_count=rejections_count,
                resolved_references_count=resolved_count,
                canonical_payloads=accepted_payloads,
            )
        )

    async def _run_normalizer(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        normalizer: StreamNormalizerPort,
        snapshot: ReplicaSnapshot,
        context: TransformationContext,
        command: NormalizeReplicaRecordCommand,
        bound_logger: FilteringBoundLogger,
    ) -> tuple[
        TransformationResult | None, Result[NormalizeReplicaRecordResultDTO, IpError] | None
    ]:
        try:
            return normalizer.normalize(snapshot, context), None
        except Exception as exc:
            detail = str(exc) or exc.__class__.__name__
            if not self._error_policy.is_terminal_failure(exc):
                bound_logger.exception(
                    "normalizer_retryable_exception",
                    error_type=exc.__class__.__name__,
                    detail=detail,
                )
                return None, Result.err(
                    NormalizationFailedError(
                        message=f"Transient normalizer failure: {detail}",
                        disposition=FailureDisposition.RETRY,
                    )
                )

            reason_code = NormalizationRejectionReason.NORMALIZER_ERROR.value
            bound_logger.exception(
                "normalizer_terminal_exception",
                reason=reason_code,
                detail=detail,
            )
            rej_entry = NormalizationRejectionEntry.create(
                tenant_id=command.tenant_id,
                replica_record_id=command.replica_record_id,
                stream=command.stream,
                normalizer_id=normalizer.normalizer_id,
                reason_code=reason_code,
                detail=detail,
                trace_id=command.trace_id,
                correlation_id=command.correlation_id,
            )
            await uow.normalization_rejections.record_rejection(rej_entry)
            rejected_ledger = NormalizationLedgerEntry.reject_execution(
                tenant_id=command.tenant_id,
                replica_record_id=command.replica_record_id,
                replica_version=command.replica_version,
                normalizer_id=normalizer.normalizer_id,
                reason_code=rej_entry.reason_code,
                detail=detail,
                summary_message=f"Normalizer '{normalizer.normalizer_id}' failed: {detail}",
                trace_id=command.trace_id,
                correlation_id=command.correlation_id,
                parent_trace_id=command.parent_trace_id,
                original_trace_id=command.original_trace_id,
                replay_count=command.replay_count,
            )
            await uow.normalization_ledger.record_entry(rejected_ledger)
            return None, Result.ok(
                NormalizeReplicaRecordResultDTO(
                    outcome=NormalizationOutcome.REJECTED,
                    rejections_count=1,
                    error_detail=detail,
                )
            )

    async def _handle_tombstone(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        command: NormalizeReplicaRecordCommand,
        normalizer_id: str,
        event_policy: NormalizationEventPolicyPort,
        bound_logger: FilteringBoundLogger,
    ) -> Result[NormalizeReplicaRecordResultDTO, IpError]:
        previous_refs = await uow.normalization_ledger.get_produced_refs(
            tenant_id=command.tenant_id,
            replica_record_id=command.replica_record_id,
            normalizer_id=normalizer_id,
        )
        ledger_entry = NormalizationLedgerEntry.begin(
            tenant_id=command.tenant_id,
            replica_record_id=command.replica_record_id,
            replica_version=command.replica_version,
            normalizer_id=normalizer_id,
            trace_id=command.trace_id,
            correlation_id=command.correlation_id,
            parent_trace_id=command.parent_trace_id,
            original_trace_id=command.original_trace_id,
            replay_count=command.replay_count,
        )
        for ref in previous_refs:
            writer = self._writer_registry.get(ref.canonical_type)
            if writer is not None:
                await writer.soft_delete(
                    uow,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    source_id=ref.source_id,
                    trace_id=command.trace_id,
                    correlation_id=command.correlation_id,
                    parent_trace_id=command.parent_trace_id,
                    original_trace_id=command.original_trace_id,
                    replay_count=command.replay_count,
                )
            ledger_entry.record_canonical_tombstone(
                connection_id=command.connection_id,
                canonical_type=ref.canonical_type,
                source_id=ref.source_id,
            )

        outcome = ledger_entry.complete_tombstone(tombstoned_count=len(previous_refs))
        canonical_events = event_policy.prepare_ledger_for_persistence(ledger_entry)
        await uow.normalization_ledger.record_entry(ledger_entry)

        bound_logger.info("l3_normalization_tombstoned", tombstoned_count=len(previous_refs))
        return Result.ok(
            NormalizeReplicaRecordResultDTO(
                outcome=outcome,
                canonical_refs_produced=(),
                canonical_events=canonical_events,
            )
        )

    @staticmethod
    async def _record_normalizer_rejections(
        uow: IpDataPlaneUnitOfWorkPort,
        command: NormalizeReplicaRecordCommand,
        normalizer_id: str,
        norm_result: TransformationResult,
    ) -> int:
        for rej in norm_result.rejections:
            reason_str = (
                rej.reason.value
                if isinstance(rej.reason, NormalizationRejectionReason)
                else str(rej.reason)
            )
            rej_entry = NormalizationRejectionEntry.create(
                tenant_id=command.tenant_id,
                replica_record_id=command.replica_record_id,
                stream=command.stream,
                normalizer_id=normalizer_id,
                reason_code=reason_str,
                field_path=rej.field_path,
                detail=rej.detail,
                trace_id=command.trace_id,
                correlation_id=command.correlation_id,
            )
            await uow.normalization_rejections.record_rejection(rej_entry)
        return len(norm_result.rejections)

    async def _apply_drafts_and_references(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        ledger_entry: NormalizationLedgerEntry,
        command: NormalizeReplicaRecordCommand,
        normalizer_id: str,
        drafts: tuple[CanonicalDraft, ...],
    ) -> tuple[list[ProducedCanonicalRef], int, dict[tuple[str, str], JsonDict]]:
        produced_refs: list[ProducedCanonicalRef] = []
        accepted_payloads: dict[tuple[str, str], JsonDict] = {}
        rejected_count = 0

        for draft in drafts:
            draft_rejected, fields_dict, rej_entry = self._evaluate_draft_quality_rules(
                command, normalizer_id, draft
            )
            if draft_rejected:
                if rej_entry is not None:
                    await uow.normalization_rejections.record_rejection(rej_entry)
                rejected_count += 1
                continue

            await self._resolve_or_record_draft_references(
                uow=uow,
                ledger_entry=ledger_entry,
                command=command,
                draft=draft,
                fields_dict=fields_dict,
            )

            writer = self._writer_registry.get(draft.canonical_type)
            entity_id_prefix = (
                writer.id_prefix if writer is not None else IpIdPrefix.NORMALIZED.value
            )
            canonical_id = await self._resolve_or_upsert_source_entity_map(
                uow=uow,
                command=command,
                draft=draft,
                id_prefix=entity_id_prefix,
            )

            if writer is not None:
                persisted_record_id = await writer.upsert(
                    uow,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    source_id=draft.source_id,
                    fields=fields_dict,
                    extensions=draft.extensions,
                    trace_id=command.trace_id,
                    correlation_id=command.correlation_id,
                    parent_trace_id=command.parent_trace_id,
                    original_trace_id=command.original_trace_id,
                    replay_count=command.replay_count,
                    normalizer_id=normalizer_id,
                    replica_id=command.replica_record_id,
                    replica_version=command.replica_version,
                    canonical_id=canonical_id,
                )
            else:
                persisted_record_id = canonical_id or command.replica_record_id
                logger.info(
                    "l3_normalization_tier_b_replica_only",
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream=command.stream,
                    canonical_type=draft.canonical_type,
                    source_id=draft.source_id,
                    trace_id=command.trace_id,
                )

            produced_ref = ProducedCanonicalRef(
                canonical_type=draft.canonical_type,
                record_id=persisted_record_id,
                source_id=draft.source_id,
            )
            produced_refs.append(produced_ref)
            accepted_payloads[(draft.canonical_type, draft.source_id)] = dict(fields_dict)
            ledger_entry.record_canonical_upsert(
                connection_id=command.connection_id,
                canonical_type=draft.canonical_type,
                record_id=persisted_record_id,
                source_id=draft.source_id,
                changed_fields=tuple(fields_dict.keys()),
            )

        return produced_refs, rejected_count, accepted_payloads

    @staticmethod
    async def _resolve_or_upsert_source_entity_map(
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        command: NormalizeReplicaRecordCommand,
        draft: CanonicalDraft,
        id_prefix: str = IpIdPrefix.NORMALIZED.value,
    ) -> str | None:
        """Single source of truth resolving or registering the L3 source GEM entry for a draft.

        Skips synthetic L5 -> L1 return-leg callback streams so internal response envelopes never
        pollute the tenant's GEM crosswalk table.
        """
        if command.stream.endswith(RETURN_LEG_STREAM_SUFFIX):
            return None

        await uow.acquire_advisory_xact_lock(
            format_gem_source_lock_key(
                command.tenant_id,
                draft.canonical_type,
                command.connection_id,
                draft.source_id,
            )
        )

        existing = await uow.entity_maps.get_by_source(
            tenant_id=command.tenant_id,
            entity_domain=draft.canonical_type,
            source_connection_id=command.connection_id,
            source_entity_id=draft.source_id,
        )
        cleaned_natural_key = (
            draft.natural_key.strip()
            if draft.natural_key is not None and draft.natural_key.strip()
            else None
        )
        if existing is not None:
            if cleaned_natural_key and cleaned_natural_key != existing.natural_key:
                existing.update_natural_key(cleaned_natural_key)
                await uow.entity_maps.save(existing)
            return existing.canonical_id

        new_canonical_id = generate_id(id_prefix)
        gem_entry = GlobalEntityMap.create(
            tenant_id=command.tenant_id,
            trace_id=command.trace_id,
            correlation_id=command.correlation_id,
            parent_trace_id=command.parent_trace_id,
            original_trace_id=command.original_trace_id,
            replay_count=command.replay_count,
            entity_domain=draft.canonical_type,
            canonical_id=new_canonical_id,
            source_connection_id=command.connection_id,
            source_entity_id=draft.source_id,
            natural_key=cleaned_natural_key,
        )
        await uow.entity_maps.save(gem_entry)
        return new_canonical_id

    async def _resolve_or_record_draft_references(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        ledger_entry: NormalizationLedgerEntry,
        command: NormalizeReplicaRecordCommand,
        draft: CanonicalDraft,
        fields_dict: JsonDict,
    ) -> None:
        for ref in draft.references:
            target_writer = self._writer_registry.get(ref.target_canonical_type)
            resolved_target_id: str | None = None
            if target_writer is not None:
                resolved_target_id = await target_writer.resolve_id(
                    uow,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    source_id=ref.target_source_id,
                )
            if resolved_target_id is not None:
                fields_dict[ref.field_name] = resolved_target_id
                continue

            pending_ref = PendingReferenceEntry.create(
                tenant_id=command.tenant_id,
                source_connection_id=command.connection_id,
                target_canonical_type=ref.target_canonical_type,
                target_source_id=ref.target_source_id,
                referencing_canonical_type=draft.canonical_type,
                referencing_source_id=draft.source_id,
                referencing_field=ref.field_name,
                trace_id=command.trace_id,
            )
            await uow.pending_references.record_pending(pending_ref)
            ledger_entry.record_pending_reference(
                field_name=ref.field_name,
                target_canonical_type=ref.target_canonical_type,
                target_source_id=ref.target_source_id,
            )

    def _evaluate_draft_quality_rules(
        self,
        command: NormalizeReplicaRecordCommand,
        normalizer_id: str,
        draft: CanonicalDraft,
    ) -> tuple[bool, JsonDict, NormalizationRejectionEntry | None]:
        entity_def = self._entity_registry.get(draft.canonical_type)
        fields_dict = dict(draft.fields)
        if entity_def is None:
            return False, fields_dict, None

        for rule in entity_def.quality_rules:
            failure_msg = rule.evaluate(fields_dict)
            if failure_msg is None:
                continue
            if rule.severity == RuleSeverity.REJECT:
                rej_entry = NormalizationRejectionEntry.create(
                    tenant_id=command.tenant_id,
                    replica_record_id=command.replica_record_id,
                    stream=command.stream,
                    normalizer_id=normalizer_id,
                    reason_code=NormalizationRejectionReason.QUALITY_RULE_REJECTED.value,
                    field_path=rule.code,
                    detail=failure_msg,
                    trace_id=command.trace_id,
                    correlation_id=command.correlation_id,
                )
                return True, fields_dict, rej_entry
            if rule.severity == RuleSeverity.FLAG:
                fields_dict["quality_flag"] = True

        return False, fields_dict, None

    async def _tombstone_unseen_drafts(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        ledger_entry: NormalizationLedgerEntry,
        command: NormalizeReplicaRecordCommand,
        normalizer_id: str,
        current_produced_refs: list[ProducedCanonicalRef],
    ) -> None:
        previous_refs = await uow.normalization_ledger.get_produced_refs(
            tenant_id=command.tenant_id,
            replica_record_id=command.replica_record_id,
            normalizer_id=normalizer_id,
        )
        current_source_keys = {(ref.canonical_type, ref.source_id) for ref in current_produced_refs}
        previous_source_keys = {(ref.canonical_type, ref.source_id) for ref in previous_refs}
        unseen_refs = previous_source_keys - current_source_keys
        for canonical_type, source_id in unseen_refs:
            writer = self._writer_registry.get(canonical_type)
            if writer is not None:
                await writer.soft_delete(
                    uow,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    source_id=source_id,
                    trace_id=command.trace_id,
                    correlation_id=command.correlation_id,
                    parent_trace_id=command.parent_trace_id,
                    original_trace_id=command.original_trace_id,
                    replay_count=command.replay_count,
                )
            ledger_entry.record_unseen_draft_tombstone(
                connection_id=command.connection_id,
                canonical_type=canonical_type,
                source_id=source_id,
            )

    async def _resolve_late_arriving_references(
        self,
        *,
        uow: IpDataPlaneUnitOfWorkPort,
        ledger_entry: NormalizationLedgerEntry,
        command: NormalizeReplicaRecordCommand,
        current_produced_refs: list[ProducedCanonicalRef],
    ) -> int:
        resolved_count = 0
        for produced_ref in current_produced_refs:
            canonical_type = produced_ref.canonical_type
            source_id = produced_ref.source_id
            resolved_entries = await uow.pending_references.resolve_pending_for_target(
                tenant_id=command.tenant_id,
                source_connection_id=command.connection_id,
                target_canonical_type=canonical_type,
                target_source_id=source_id,
            )
            if not resolved_entries:
                continue

            target_writer = self._writer_registry.get(canonical_type)
            resolved_target_id: str | None = None
            if target_writer is not None:
                resolved_target_id = await target_writer.resolve_id(
                    uow,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    source_id=source_id,
                )
            effective_target_id = (
                resolved_target_id if resolved_target_id is not None else source_id
            )

            for entry in resolved_entries:
                referencing_writer = self._writer_registry.get(entry.referencing_canonical_type)
                if referencing_writer is not None:
                    await referencing_writer.resolve_reference(
                        uow,
                        tenant_id=command.tenant_id,
                        connection_id=command.connection_id,
                        source_id=entry.referencing_source_id,
                        field_name=entry.referencing_field,
                        target_id=effective_target_id,
                        trace_id=command.trace_id,
                    )
                ledger_entry.record_resolved_reference(
                    field_name=entry.referencing_field,
                    referencing_canonical_type=entry.referencing_canonical_type,
                    referencing_source_id=entry.referencing_source_id,
                    target_id=effective_target_id,
                )
            resolved_count += len(resolved_entries)
        return resolved_count
