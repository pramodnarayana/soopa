"""Use Case executing heavy outbound Business JSON <-> Bots AST <-> EDI transforms."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.exceptions import ErrorCode, TerminalDomainError
from seedwork.domain.types import JsonDict
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_deterministic_id, generate_id

from edi.application.use_cases.pipeline.canonical_projection_service import (
    CanonicalProjectionContext,
    load_outbound_source_batch,
    project_canonical_business_json,
)
from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.domain.canonical import (
    CanonicalMapperRegistry,
    CanonicalMappingError,
    build_default_canonical_registry,
)
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import EdiTransformationError
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import (
    EdiStandard,
    MessageStatus,
    OutboundPayloadFormat,
)
from edi.domain.transaction.functional_ack_parser import extract_edi_control_numbers
from edi.domain.types import AstNode
from edi.ports.outbound.transformer_port import TransformerPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class ComputeOutboundTransformCommand:
    trace_id: str
    tenant_id: str
    idempotency_key: str
    edi_headers: EdiEnvelopeHeaders
    standard: str = EdiStandard.X12.value
    source_format: str | None = None

    def __post_init__(self) -> None:
        if not self.trace_id or not self.trace_id.strip():
            raise ValueError("Required field 'trace_id' is missing or empty")
        if not self.tenant_id or not self.tenant_id.strip():
            raise ValueError("Required field 'tenant_id' is missing or empty")
        if not self.idempotency_key or not self.idempotency_key.strip():
            raise ValueError("Required field 'idempotency_key' is missing or empty")


class ComputeOutboundTransformUseCase:
    """Application Use Case running exclusively in `edi-compute-worker` for Outbound."""

    def __init__(
        self,
        transformer: TransformerPort,
        uow_factory: Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        publisher: OutboxPublisherPort | None = None,
        canonical_registry: CanonicalMapperRegistry | None = None,
    ) -> None:
        self.transformer = transformer
        self.uow_factory = uow_factory
        self.publisher = publisher
        self.canonical_registry = canonical_registry or build_default_canonical_registry()
        self.extractor = MetadataExtractorService(canonical_registry=self.canonical_registry)

    async def _save_edi_message(
        self,
        uow: DataPlaneUnitOfWorkPort,
        source_record: EdiJson | BusinessJson,
        trace_id: str,
        edi_str: str,
        standard: str,
        source_format: str,
        idempotency_key: str,
        edi_headers: EdiEnvelopeHeaders,
        trading_partner_id: str | None,
    ) -> Sequence[EventEnvelope]:
        if not trading_partner_id:
            business_metadata = source_record.business_metadata or {}
            routing_meta = business_metadata.get("_routing")
            if isinstance(routing_meta, dict):
                tp_id = routing_meta.get("trading_partner_id")
                trading_partner_id = str(tp_id) if tp_id else None

        interchange_control_no, _group_control_no = extract_edi_control_numbers(edi_str)
        existing_msg = await uow.edi_messages.get_edi_message(trace_id)
        if existing_msg:
            edi_msg = existing_msg
            edi_msg.mark_outbound_pending_delivery(
                edi_data=edi_str,
                format_standard=standard,
                transaction_type=edi_headers.transaction_type,
                sender_id=edi_headers.interchange_sender_id,
                receiver_id=edi_headers.interchange_receiver_id,
                gs_sender_id=edi_headers.gs_sender_id,
                gs_receiver_id=edi_headers.gs_receiver_id,
                trading_partner_id=trading_partner_id,
                envelope_version=edi_headers.version,
                usage_indicator=edi_headers.usage_indicator,
                interchange_control_no=interchange_control_no,
            )
        else:
            edi_msg = EdiMessage.create_outbound(
                id=generate_id(DomainIdPrefix.EDI_MESSAGE.value),
                trace_id=trace_id,
                tenant_id=source_record.tenant_id or "",
                replay_count=source_record.replay_count,
                parent_trace_id=source_record.parent_trace_id,
                original_trace_id=source_record.original_trace_id or source_record.trace_id,
                edi_data=edi_str,
                format_standard=standard,
                transaction_type=edi_headers.transaction_type,
                sender_id=edi_headers.interchange_sender_id,
                receiver_id=edi_headers.interchange_receiver_id,
                gs_sender_id=edi_headers.gs_sender_id,
                gs_receiver_id=edi_headers.gs_receiver_id,
                trading_partner_id=trading_partner_id,
                envelope_version=edi_headers.version,
                usage_indicator=edi_headers.usage_indicator,
                interchange_control_no=interchange_control_no,
            )

        transform_successful_key = generate_deterministic_id(
            SystemIdPrefix.IDEMPOTENCY,
            idempotency_key,
            "TRANSFORMATION_SUCCESSFUL",
        )
        edi_msg.complete_transformation(
            direction=EdiDirection.OUTBOUND.value,
            trading_partner_id=trading_partner_id,
            standard=standard,
            source_format=source_format,
            isa_sender_id=edi_headers.interchange_sender_id,
            isa_receiver_id=edi_headers.interchange_receiver_id,
            gs_sender_id=edi_headers.gs_sender_id,
            gs_receiver_id=edi_headers.gs_receiver_id,
            transaction_type=edi_headers.transaction_type,
            idempotency_key=transform_successful_key,
        )
        edi_msg.status = MessageStatus.PENDING_DELIVERY
        return await uow.edi_messages.save(edi_msg)

    async def _prepare_asts_from_business_json(
        self,
        *,
        uow: DataPlaneUnitOfWorkPort,
        biz_rows: list[BusinessJson],
        trace_id: str,
        standard: str,
        transaction_type: str,
        standard_version: str | None = None,
    ) -> tuple[list[AstNode], BusinessJson, CanonicalMappingError | None]:
        ast_nodes: list[AstNode] = []
        for biz in biz_rows:
            if not isinstance(biz.payload, dict) or not biz.payload:
                raise TerminalDomainError(
                    message=f"Business JSON payload for doc_index={biz.doc_index} is missing or not an object.",
                    code=ErrorCode.INVALID_PAYLOAD,
                    details={"trace_id": trace_id, "doc_index": biz.doc_index},
                )
            ast_res = self.canonical_registry.to_bots_ast(
                biz.payload, standard_version=standard_version
            )
            if ast_res.is_err:
                return [], biz_rows[0], ast_res.unwrap_err()
            ast_dict = ast_res.unwrap()
            ast_nodes.append(ast_dict)

            doc_meta = EdiJson.sanitize_metadata_copy(biz.business_metadata) or {}
            edi_row = EdiJson(
                id=generate_id(DomainIdPrefix.EDI_JSON.value),
                tenant_id=biz.tenant_id,
                trace_id=trace_id,
                parent_trace_id=biz.parent_trace_id,
                original_trace_id=biz.original_trace_id or biz.trace_id,
                replay_count=biz.replay_count,
                direction=EdiDirection.OUTBOUND,
                doc_index=biz.doc_index,
                trading_partner_id=biz.trading_partner_id,
                partner_account_id=biz.partner_account_id,
                account_id=biz.account_id,
                account_name=biz.account_name,
                transaction_type=transaction_type,
                standard=standard,
                business_metadata=doc_meta,
                payload=ast_dict,
                status=MessageStatus.PARSED,
            )
            await uow.edi_jsons.save(edi_row)

        await uow.business_jsons.update_status(trace_id, MessageStatus.PARSED)
        return ast_nodes, biz_rows[0], None

    async def _project_business_jsons_from_edi_rows(
        self,
        *,
        uow: DataPlaneUnitOfWorkPort,
        edi_rows: list[EdiJson],
        trace_id: str,
        standard: str,
        edi_headers: EdiEnvelopeHeaders,
    ) -> list[AstNode]:
        ast_nodes: list[AstNode] = []
        for row in edi_rows:
            raw_payload = row.payload
            if not isinstance(raw_payload, dict) or not raw_payload:
                raise TerminalDomainError(
                    message=f"EDI JSON payload for doc_index={row.doc_index} must be a non-empty JSON object.",
                    code=ErrorCode.INVALID_PAYLOAD,
                    details={"trace_id": trace_id, "doc_index": row.doc_index},
                )
            ast_nodes.append(raw_payload)
            await project_canonical_business_json(
                uow=uow,
                canonical_registry=self.canonical_registry,
                extractor=self.extractor,
                ctx=CanonicalProjectionContext(
                    tenant_id=row.tenant_id,
                    trace_id=trace_id,
                    direction=EdiDirection.OUTBOUND,
                    doc_index=row.doc_index,
                    standard=standard,
                    transaction_type=edi_headers.transaction_type,
                    standard_version=edi_headers.version,
                    trading_partner_id=row.trading_partner_id,
                    partner_account_id=row.partner_account_id,
                    account_id=row.account_id,
                    account_name=row.account_name,
                    parent_trace_id=row.parent_trace_id,
                    original_trace_id=row.original_trace_id or row.trace_id,
                    replay_count=row.replay_count,
                    routing_metadata=(row.business_metadata or {}).get("_routing"),
                    log_prefix="compute_outbound_transform",
                ),
                ast_dict=raw_payload,
            )

        return ast_nodes

    async def execute(self, command: ComputeOutboundTransformCommand) -> None:
        """Transforms outbound Business JSON / EDI JSON rows (`0..N-1`) into Raw EDI."""
        trace_id = command.trace_id.strip()
        standard = command.standard

        logger.info(
            "compute_outbound_transform.started",
            trace_id=trace_id,
            standard=standard,
            source_format=command.source_format,
            transaction_type=command.edi_headers.transaction_type,
        )

        canonical_error: CanonicalMappingError | None = None
        try:
            async with self.uow_factory() as uow, uow:
                is_new = await uow.record_idempotency(command.tenant_id, command.idempotency_key)
                if not is_new:
                    logger.info("compute_outbound_transform.duplicate_skipped", trace_id=trace_id)
                    return

                biz_rows, edi_rows, resolved_source_format = await load_outbound_source_batch(
                    uow, trace_id, source_format=command.source_format
                )
                primary_source: EdiJson | BusinessJson
                if resolved_source_format == OutboundPayloadFormat.BUSINESS_JSON.value:
                    (
                        ast_nodes,
                        primary_source,
                        canonical_error,
                    ) = await self._prepare_asts_from_business_json(
                        uow=uow,
                        biz_rows=biz_rows,
                        trace_id=trace_id,
                        standard=standard,
                        transaction_type=command.edi_headers.transaction_type,
                        standard_version=command.edi_headers.version,
                    )
                else:
                    ast_nodes = await self._project_business_jsons_from_edi_rows(
                        uow=uow,
                        edi_rows=edi_rows,
                        trace_id=trace_id,
                        standard=standard,
                        edi_headers=command.edi_headers,
                    )
                    primary_source = edi_rows[0]

                if canonical_error is not None:
                    await uow.rollback()
                else:
                    transformer_arg: AstNode | list[AstNode] = (
                        ast_nodes[0] if len(ast_nodes) == 1 else ast_nodes
                    )
                    raw_edi_bytes = await self.transformer.transform_json_to_edi(
                        payload=transformer_arg,
                        standard=standard,
                        transaction_type=command.edi_headers.transaction_type,
                        edi_headers=command.edi_headers,
                    )

                    edi_str = raw_edi_bytes.decode("utf-8")
                    trading_partner_id = primary_source.trading_partner_id

                    await self._save_edi_message(
                        uow=uow,
                        source_record=primary_source,
                        trace_id=trace_id,
                        edi_str=edi_str,
                        standard=standard,
                        source_format=resolved_source_format,
                        idempotency_key=command.idempotency_key,
                        edi_headers=command.edi_headers,
                        trading_partner_id=trading_partner_id,
                    )
                    await uow.commit()

            if canonical_error is not None:
                logger.error(
                    "compute_outbound_transform.canonical_schema_invalid",
                    trace_id=trace_id,
                    error_code=canonical_error.code.value,
                    reason=canonical_error.message,
                )
                await self._record_outbound_failure(
                    command,
                    trace_id,
                    canonical_error.message,
                    error_code=canonical_error.code.value,
                    error_details=dict(canonical_error.details),
                )
                return

            logger.info("compute_outbound_transform.completed", trace_id=trace_id)
        except (TerminalDomainError, EdiTransformationError) as e:
            logger.error(
                "compute_outbound_transform.permanent_failure",
                trace_id=trace_id,
                error=str(e),
            )
            err_code = (
                str(e.code)
                if isinstance(e, TerminalDomainError)
                else ErrorCode.TRANSFORMATION_FAILED.value
            )
            err_details = dict(e.details) if isinstance(e, TerminalDomainError) else None
            await self._record_outbound_failure(
                command,
                trace_id,
                str(e),
                error_code=err_code,
                error_details=err_details,
            )
        except Exception as e:
            logger.exception(
                "compute_outbound_transform.transient_failure", trace_id=trace_id, error=str(e)
            )
            raise

    async def _record_outbound_failure(
        self,
        command: ComputeOutboundTransformCommand,
        trace_id: str,
        reason: str,
        *,
        error_code: str | None = None,
        error_details: JsonDict | None = None,
    ) -> None:
        async with self.uow_factory() as failure_uow, failure_uow:
            event_key = generate_deterministic_id(
                SystemIdPrefix.IDEMPOTENCY,
                command.idempotency_key,
                "TRANSFORMATION_FAILED",
            )
            event_emitted = False
            edi_rows = await failure_uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id)
            for row in edi_rows:
                if not event_emitted:
                    row.fail_transformation(
                        reason=reason,
                        error_code=error_code,
                        error_details=error_details,
                        direction=EdiDirection.OUTBOUND.value,
                        tenant_id=row.tenant_id,
                        idempotency_key=event_key,
                    )
                    event_emitted = True
                else:
                    row.mark_transform_failed(
                        reason=reason, error_code=error_code, error_details=error_details
                    )
                await failure_uow.edi_jsons.save(row)

            biz_rows = await failure_uow.business_jsons.get_by_trace_id(trace_id)
            for biz in biz_rows:
                if not event_emitted:
                    biz.fail_transformation(
                        reason=reason,
                        error_code=error_code,
                        error_details=error_details,
                        direction=EdiDirection.OUTBOUND.value,
                        tenant_id=biz.tenant_id,
                        idempotency_key=event_key,
                    )
                    event_emitted = True
                else:
                    biz.mark_transform_failed(
                        reason=reason, error_code=error_code, error_details=error_details
                    )
                await failure_uow.business_jsons.save(biz)

            if edi_rows or biz_rows:
                await failure_uow.commit()
