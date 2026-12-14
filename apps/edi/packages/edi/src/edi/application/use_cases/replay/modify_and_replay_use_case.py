from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

import structlog
from seedwork import generate_id
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import trim
from strace.domain import TraceReplayResultDTO

from edi.application.use_cases.trace._stage_resolution import (
    flush_anchor_trace_events,
    resolve_stage_business_jsons,
    resolve_stage_edi_jsons,
    resolve_stage_edi_message,
)
from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.canonical import CanonicalMapperRegistry, build_default_canonical_registry
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    InvalidPayloadEdiError,
    TraceNotFoundEdiError,
)
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import (
    EditReplayPayloadFormat,
    OutboundPayloadFormat,
    ReplayCheckpoint,
    ReplayMode,
)
from edi.domain.transaction.record_base import EdiRecordBase
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

_MODIFIED_STAGE_LABEL = "MODIFIED"


@dataclass(frozen=True, kw_only=True)
class ModifyAndReplayCommand:
    tenant_id: str
    original_trace_id: str
    modified_payload: str
    actor: str = "USER"
    payload_format: EditReplayPayloadFormat = EditReplayPayloadFormat.RAW_EDI
    doc_index: int = 0


def _merge_sanitized_metadata(
    existing_metadata: JsonDict | None,
    extracted_metadata: JsonDict,
) -> JsonDict:
    merged = dict(extracted_metadata)
    if existing_metadata and "_routing" in existing_metadata:
        merged["_routing"] = existing_metadata["_routing"]
    merged.pop("_idempotency_key", None)
    return merged


class ModifyAndReplayUseCase:
    """Manual Intervention (Modify & Replay).

    Routes explicitly by `payload_format` (`RAW_EDI` | `EDI_JSON` | `BUSINESS_JSON`) and `doc_index`.
    JSON edit-and-replay is outbound-only, validates Business JSON synchronously, and clones all
    `0..N-1` batch documents under `new_trace_id` with a single `TRANSFORM_REQUESTED` event.
    """

    def __init__(
        self,
        uow: DataPlaneUnitOfWorkPort,
        *,
        canonical_registry: CanonicalMapperRegistry | None = None,
    ) -> None:
        self._uow = uow
        self._canonical_registry = canonical_registry or build_default_canonical_registry()
        self._extractor = MetadataExtractorService(canonical_registry=self._canonical_registry)

    async def execute(
        self, command: ModifyAndReplayCommand
    ) -> Result[TraceReplayResultDTO, EdiError]:
        new_trace_id = generate_id(SystemIdPrefix.TRACE)

        logger.info(
            "modify_and_replay.started",
            tenant_id=command.tenant_id,
            original_trace_id=command.original_trace_id,
            new_trace_id=new_trace_id,
            actor=command.actor,
            payload_format=command.payload_format.value,
            doc_index=command.doc_index,
        )

        if command.payload_format == EditReplayPayloadFormat.RAW_EDI:
            original_msg, clicked_anchor = await resolve_stage_edi_message(
                self._uow, command.original_trace_id, tenant_id=command.tenant_id
            )
            if original_msg is None:
                return self._fail_not_found(command)
            outcome = await self._handle_edi_message(
                command=command,
                new_trace_id=new_trace_id,
                original=original_msg,
                clicked_anchor=clicked_anchor,
            )
            return Result.ok(outcome)

        if command.payload_format == EditReplayPayloadFormat.EDI_JSON:
            return await self._handle_edi_json(
                command=command,
                new_trace_id=new_trace_id,
            )

        if command.payload_format == EditReplayPayloadFormat.BUSINESS_JSON:
            return await self._handle_business_json(
                command=command,
                new_trace_id=new_trace_id,
            )

        return Result.fail(
            InvalidPayloadEdiError.with_message(
                f"Unsupported payload_format: {command.payload_format}",
                details={"original_trace_id": command.original_trace_id},
            )
        )

    def _fail_not_found(
        self, command: ModifyAndReplayCommand
    ) -> Result[TraceReplayResultDTO, EdiError]:
        not_found = TraceNotFoundEdiError.for_trace_id(command.original_trace_id)
        logger.error(
            "modify_and_replay.not_found",
            tenant_id=command.tenant_id,
            original_trace_id=command.original_trace_id,
            payload_format=command.payload_format.value,
            error_code=not_found.code,
        )
        return Result.fail(not_found)

    def _parse_json_payload(self, command: ModifyAndReplayCommand) -> Result[JsonValue, EdiError]:
        try:
            parsed: JsonValue = json.loads(command.modified_payload)
        except json.JSONDecodeError as e:
            bad_payload = InvalidPayloadEdiError.with_message(
                f"Invalid JSON payload provided for correction: {e}",
                details={"original_trace_id": command.original_trace_id},
            )
            logger.error(
                "modify_and_replay.invalid_json_payload",
                tenant_id=command.tenant_id,
                original_trace_id=command.original_trace_id,
                error_code=bad_payload.code,
                reason=str(e),
            )
            return Result.fail(bad_payload)
        return Result.ok(parsed)

    def _parse_json_object(self, command: ModifyAndReplayCommand) -> Result[JsonDict, EdiError]:
        parsed_res = self._parse_json_payload(command)
        if parsed_res.is_err:
            return Result.fail(parsed_res.unwrap_err())
        parsed = parsed_res.unwrap()
        if not isinstance(parsed, dict):
            bad_obj = InvalidPayloadEdiError.with_message(
                "Business JSON payload for edit-and-replay must be a JSON object.",
                details={"original_trace_id": command.original_trace_id},
            )
            logger.error(
                "modify_and_replay.invalid_json_object",
                tenant_id=command.tenant_id,
                original_trace_id=command.original_trace_id,
                error_code=bad_obj.code,
            )
            return Result.fail(bad_obj)
        return Result.ok(parsed)

    def _validate_outbound_and_doc_index(
        self,
        command: ModifyAndReplayCommand,
        rows: Sequence[EdiJson | BusinessJson],
    ) -> Result[int, EdiError]:
        if not rows:
            return Result.fail(TraceNotFoundEdiError.for_trace_id(command.original_trace_id))
        if rows[0].direction != EdiDirection.OUTBOUND:
            err = InvalidPayloadEdiError.with_message(
                "JSON edit-and-replay is supported strictly for OUTBOUND transactions.",
                details={
                    "original_trace_id": command.original_trace_id,
                    "direction": rows[0].direction.value,
                },
            )
            logger.error(
                "modify_and_replay.inbound_json_edit_rejected",
                tenant_id=command.tenant_id,
                original_trace_id=command.original_trace_id,
                error_code=err.code,
            )
            return Result.fail(err)

        for idx, row in enumerate(rows):
            if row.doc_index == command.doc_index:
                return Result.ok(idx)

        out_of_range = InvalidPayloadEdiError.with_message(
            f"doc_index {command.doc_index} is out of range for trace with {len(rows)} documents.",
            details={
                "original_trace_id": command.original_trace_id,
                "doc_index": command.doc_index,
            },
        )
        logger.error(
            "modify_and_replay.doc_index_out_of_range",
            tenant_id=command.tenant_id,
            original_trace_id=command.original_trace_id,
            doc_index=command.doc_index,
            document_count=len(rows),
            error_code=out_of_range.code,
        )
        return Result.fail(out_of_range)

    async def _flush_anchor_audit_event(
        self,
        *,
        anchor: EdiRecordBase,
        new_trace_id: str,
        actor: str,
    ) -> None:
        anchor.record_replay_requested(
            checkpoint=ReplayCheckpoint.TRANSFORM,
            mode=ReplayMode.MODIFIED,
            new_trace_id=new_trace_id,
            actor=actor,
        )
        await flush_anchor_trace_events(self._uow, anchor)

    def _build_replay_result(
        self,
        *,
        command: ModifyAndReplayCommand,
        anchor_cloned: EdiJson | BusinessJson,
        new_trace_id: str,
        doc_count: int,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        logger.info(
            "modify_and_replay.completed",
            tenant_id=command.tenant_id,
            original_trace_id=command.original_trace_id,
            new_trace_id=new_trace_id,
            payload_format=command.payload_format.value,
            doc_index=command.doc_index,
            document_count=doc_count,
        )
        return Result.ok(
            TraceReplayResultDTO(
                original_trace_id=anchor_cloned.original_trace_id or command.original_trace_id,
                parent_trace_id=anchor_cloned.parent_trace_id or command.original_trace_id,
                new_trace_id=anchor_cloned.trace_id,
                stage=_MODIFIED_STAGE_LABEL,
                replay_count=anchor_cloned.replay_count,
                correlation_id=anchor_cloned.correlation_id,
            )
        )

    async def _handle_edi_message(
        self,
        *,
        command: ModifyAndReplayCommand,
        new_trace_id: str,
        original: EdiMessage,
        clicked_anchor: EdiRecordBase | None = None,
    ) -> TraceReplayResultDTO:
        anchor = clicked_anchor or original
        new_msg = original.clone_with_modified_payload(
            new_id=generate_id(DomainIdPrefix.EDI_MESSAGE.value),
            new_trace_id=new_trace_id,
            modified_payload=command.modified_payload,
            actor=command.actor,
            anchor_record=anchor,
        )
        await self._uow.edi_messages.save(new_msg)
        await flush_anchor_trace_events(self._uow, anchor)
        await self._uow.commit()
        logger.info(
            "modify_and_replay.completed",
            tenant_id=command.tenant_id,
            original_trace_id=command.original_trace_id,
            new_trace_id=new_trace_id,
        )
        return TraceReplayResultDTO(
            original_trace_id=new_msg.original_trace_id or command.original_trace_id,
            parent_trace_id=new_msg.parent_trace_id or command.original_trace_id,
            new_trace_id=new_msg.trace_id,
            stage=_MODIFIED_STAGE_LABEL,
            replay_count=new_msg.replay_count,
            correlation_id=new_msg.correlation_id,
        )

    async def _handle_edi_json(
        self,
        *,
        command: ModifyAndReplayCommand,
        new_trace_id: str,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        originals, clicked_anchor = await resolve_stage_edi_jsons(
            self._uow, command.original_trace_id, tenant_id=command.tenant_id
        )
        target_res = self._validate_outbound_and_doc_index(command, originals)
        if target_res.is_err:
            err = target_res.unwrap_err()
            if err.code == EdiErrorCode.TRACE_NOT_FOUND:
                return self._fail_not_found(command)
            return Result.fail(err)
        target_pos = target_res.unwrap()

        parsed_res = self._parse_json_payload(command)
        if parsed_res.is_err:
            return Result.fail(parsed_res.unwrap_err())
        parsed_payload = parsed_res.unwrap()

        anchor_for_lineage = clicked_anchor or originals[0]
        replay_count = anchor_for_lineage.replay_count + 1
        cloned_rows: list[EdiJson] = []
        for idx, orig in enumerate(originals):
            cloned = orig.clone_for_transform_retry(
                generate_id(DomainIdPrefix.EDI_JSON.value),
                new_trace_id,
                parent_trace_id=command.original_trace_id,
                replay_count=replay_count,
            )
            if idx == target_pos:
                resolved_txn_type = TransactionTypeResolver.resolve(
                    explicit_type=orig.transaction_type,
                    payload=parsed_payload,
                    canonical_registry=self._canonical_registry,
                )
                re_extracted = self._extractor.extract(resolved_txn_type or "", parsed_payload)
                cloned.apply_modified_content(
                    transaction_type=resolved_txn_type,
                    business_metadata=_merge_sanitized_metadata(
                        orig.business_metadata, re_extracted
                    ),
                    payload=parsed_payload,
                )
            cloned_rows.append(cloned)

        anchor_cloned = cloned_rows[0]
        root_trace_id = anchor_for_lineage.original_trace_id or anchor_for_lineage.trace_id
        anchor_cloned.request_transformation(
            trading_partner_id=anchor_cloned.trading_partner_id,
            source_format=OutboundPayloadFormat.EDI_JSON.value,
        )
        anchor_cloned.record_received(
            actor=command.actor,
            replay_mode=ReplayMode.MODIFIED.value,
            checkpoint=ReplayCheckpoint.TRANSFORM.value,
            parent_trace_id=command.original_trace_id,
            original_trace_id=root_trace_id,
        )

        for row in cloned_rows:
            await self._uow.edi_jsons.save(row)
        await self._flush_anchor_audit_event(
            anchor=anchor_for_lineage, new_trace_id=new_trace_id, actor=command.actor
        )
        await self._uow.commit()
        return self._build_replay_result(
            command=command,
            anchor_cloned=anchor_cloned,
            new_trace_id=new_trace_id,
            doc_count=len(cloned_rows),
        )

    async def _handle_business_json(
        self,
        *,
        command: ModifyAndReplayCommand,
        new_trace_id: str,
    ) -> Result[TraceReplayResultDTO, EdiError]:
        originals, clicked_anchor = await resolve_stage_business_jsons(
            self._uow, command.original_trace_id, tenant_id=command.tenant_id
        )
        target_res = self._validate_outbound_and_doc_index(command, originals)
        if target_res.is_err:
            err = target_res.unwrap_err()
            if err.code == EdiErrorCode.TRACE_NOT_FOUND:
                return self._fail_not_found(command)
            return Result.fail(err)
        target_pos = target_res.unwrap()

        parsed_res = self._parse_json_object(command)
        if parsed_res.is_err:
            return Result.fail(parsed_res.unwrap_err())
        parsed_dict = parsed_res.unwrap()

        validation_res = self._canonical_registry.validate_business_json(parsed_dict)
        if validation_res.is_err:
            val_err = validation_res.unwrap_err()
            logger.error(
                "modify_and_replay.canonical_schema_invalid",
                tenant_id=command.tenant_id,
                original_trace_id=command.original_trace_id,
                error_code=val_err.code.value,
                reason=val_err.message,
            )
            return Result.fail(val_err)
        mapped = validation_res.unwrap()

        anchor_for_lineage = clicked_anchor or originals[0]
        replay_count = anchor_for_lineage.replay_count + 1
        cloned_rows: list[BusinessJson] = []
        for idx, orig in enumerate(originals):
            cloned = orig.clone_for_transform_retry(
                generate_id(DomainIdPrefix.BUSINESS_JSON.value),
                new_trace_id,
                parent_trace_id=command.original_trace_id,
                replay_count=replay_count,
            )
            if idx == target_pos:
                extracted = self._extractor.extract_from_mapped_document(mapped)
                updated_txn_type = (
                    trim(mapped.transaction_type)
                    or trim(orig.transaction_type)
                    or TransactionTypeResolver.resolve(
                        explicit_type=None,
                        payload=parsed_dict,
                        canonical_registry=self._canonical_registry,
                    )
                )
                cloned.apply_modified_content(
                    document_type=mapped.document_type,
                    schema_version=mapped.schema_version,
                    standard=mapped.standard.value,
                    transaction_type=updated_txn_type,
                    business_metadata=_merge_sanitized_metadata(orig.business_metadata, extracted),
                    payload=mapped.payload,
                )
            cloned_rows.append(cloned)

        anchor_cloned = cloned_rows[0]
        root_trace_id = anchor_for_lineage.original_trace_id or anchor_for_lineage.trace_id
        anchor_cloned.request_transformation(
            trading_partner_id=anchor_cloned.trading_partner_id,
            source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
        )
        anchor_cloned.record_received(
            actor=command.actor,
            replay_mode=ReplayMode.MODIFIED.value,
            checkpoint=ReplayCheckpoint.TRANSFORM.value,
            parent_trace_id=command.original_trace_id,
            original_trace_id=root_trace_id,
        )

        for row in cloned_rows:
            await self._uow.business_jsons.save(row)
        await self._flush_anchor_audit_event(
            anchor=anchor_for_lineage, new_trace_id=new_trace_id, actor=command.actor
        )
        await self._uow.commit()
        return self._build_replay_result(
            command=command,
            anchor_cloned=anchor_cloned,
            new_trace_id=new_trace_id,
            doc_count=len(cloned_rows),
        )
