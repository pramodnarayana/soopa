import contextlib
import copy
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import cast

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.exceptions import ErrorCode, TerminalDomainError
from seedwork.domain.types import JsonValue
from seedwork.utils import generate_id

from edi.application.use_cases.pipeline.canonical_projection_service import (
    CanonicalProjectionContext,
    project_canonical_business_json,
)
from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.domain.canonical import (
    CanonicalMapperRegistry,
    build_default_canonical_registry,
)
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import EdiTransformationError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import EdiStandard, MessageStatus
from edi.ports.outbound.transformer_port import ParsedEdiMessage, TransformerPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class ComputeTransformCommand:
    trace_id: str
    tenant_id: str
    idempotency_key: str
    standard: str = EdiStandard.X12.name
    transaction_type: str | None = None

    def __post_init__(self) -> None:
        if not self.trace_id or not self.trace_id.strip():
            raise ValueError("Required field 'trace_id' is missing or empty")
        if not self.tenant_id or not self.tenant_id.strip():
            raise ValueError("Required field 'tenant_id' is missing or empty")
        if not self.idempotency_key or not self.idempotency_key.strip():
            raise ValueError("Required field 'idempotency_key' is missing or empty")


class ComputeTransformUseCase:
    """
    Application Use Case running exclusively in the Compute Worker.
    Executes heavy EDI to JSON transformations and performs metadata extraction.
    """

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

    async def execute(self, command: ComputeTransformCommand) -> None:
        """Transforms an inbound X12 EDI payload to JSON and dispatches TRANSFORMATION_COMPLETED."""
        trace_id = command.trace_id.strip()
        standard = command.standard
        transaction_type = command.transaction_type

        logger.info(
            "compute_transform.started",
            trace_id=trace_id,
            standard=standard,
            transaction_type=transaction_type,
        )

        try:
            async with self.uow_factory() as uow, uow:
                # 0. Idempotency Check — use per-event idempotency_key, NOT trace_id.
                # trace_id is stable across replays; using it would cause replays to be
                # silently dropped as duplicates.
                is_new = await uow.record_idempotency(command.tenant_id, command.idempotency_key)
                if not is_new:
                    logger.info("compute_transform.duplicate_skipped", trace_id=trace_id)
                    return

                edi_msg = await uow.edi_messages.get_edi_message(trace_id)
                if not edi_msg:
                    logger.error("compute_transform.edi_message_not_found", trace_id=trace_id)
                    raise TerminalDomainError(
                        message=f"No EDI message found for trace_id={trace_id}",
                        code=ErrorCode.NOT_FOUND,
                    )

                if not edi_msg.edi_data:
                    logger.error("compute_transform.edi_data_missing", trace_id=trace_id)
                    raise TerminalDomainError(
                        message=f"No EDI data found for trace_id={trace_id}",
                        code=ErrorCode.INVALID_PAYLOAD,
                    )

                raw_payload = edi_msg.edi_data.encode("utf-8")

                # 1. Transform
                try:
                    transformed_txns = await self.transformer.transform_edi_to_json(
                        payload=raw_payload,
                        standard=standard,
                        transaction_type=transaction_type or "",
                    )
                except ValueError as e:
                    raise TerminalDomainError(
                        message=f"Invalid payload format: {e}",
                        code=ErrorCode.TRANSFORMATION_FAILED,
                    ) from e

                if not transformed_txns:
                    logger.error(
                        "compute_transform.transform_failed",
                        trace_id=trace_id,
                        transaction_type=transaction_type,
                    )
                    raise TerminalDomainError(
                        message=f"Failed to transform EDI transaction {transaction_type}",
                        code=ErrorCode.TRANSFORMATION_FAILED,
                    )

                logger.info(
                    "compute_transform.transform_succeeded",
                    trace_id=trace_id,
                    transaction_count=len(transformed_txns),
                )

                await self._process_transformed_transactions(
                    trace_id, standard, edi_msg, transformed_txns, uow
                )

            logger.info("compute_transform.completed", trace_id=trace_id)
        except (TerminalDomainError, EdiTransformationError) as e:
            terminal_err = (
                e
                if isinstance(e, TerminalDomainError)
                else TerminalDomainError(
                    message=str(e),
                    code=ErrorCode.TRANSFORMATION_FAILED,
                )
            )
            await self._handle_permanent_failure(trace_id, command.tenant_id, terminal_err)
        except Exception as e:
            logger.exception("compute_transform.transient_failure", trace_id=trace_id, error=str(e))
            raise

    async def _handle_permanent_failure(
        self, trace_id: str, tenant_id: str, error: TerminalDomainError
    ) -> None:
        logger.error(
            "compute_transform.permanent_failure",
            trace_id=trace_id,
            error_code=str(error.code),
            error=error.message,
        )
        # Emit failure domain event in a separate transaction
        async with self.uow_factory() as failure_uow, failure_uow:
            edi_msg_fallback = await failure_uow.edi_messages.get_edi_message(trace_id)
            if edi_msg_fallback:
                edi_msg_fallback.fail_transformation(
                    reason=error.message,
                    error_code=error.code,
                    error_details=error.details,
                    direction=EdiDirection.INBOUND.value,
                    tenant_id=edi_msg_fallback.tenant_id or tenant_id,
                )
                await failure_uow.edi_messages.update_outbound_delivery_metadata(edi_msg_fallback)
                await failure_uow.edi_messages.flush_events(edi_msg_fallback)
                await failure_uow.commit()

    async def _process_transformed_transactions(
        self,
        trace_id: str,
        standard: str,
        edi_msg: EdiMessage,
        transformed_txns: Sequence[ParsedEdiMessage],
        uow: DataPlaneUnitOfWorkPort,
    ) -> None:
        extractor = MetadataExtractorService(canonical_registry=self.canonical_registry)

        gs_sender_global = None
        gs_receiver_global = None

        if transformed_txns:
            first_txn = transformed_txns[0]
            if first_txn.envelope_version:
                edi_msg.envelope_version = first_txn.envelope_version
            if first_txn.usage_indicator:
                edi_msg.usage_indicator = first_txn.usage_indicator

        for doc_index, txn in enumerate(transformed_txns):
            txn_type = txn.transaction_type
            gs_sender = txn.gs_sender_id
            gs_receiver = txn.gs_receiver_id

            if not gs_sender_global and gs_sender:
                gs_sender_global = gs_sender
                gs_receiver_global = gs_receiver

            raw_ast_dict = copy.deepcopy(txn.payload) if txn.payload else {}
            json_dict = copy.deepcopy(raw_ast_dict)
            if isinstance(json_dict, dict):
                json_dict["transaction_type"] = txn_type
            business_metadata = extractor.extract(
                txn_type, json_dict if isinstance(json_dict, dict) else {}
            )

            await uow.edi_jsons.save(
                EdiJson(
                    id=generate_id(DomainIdPrefix.EDI_JSON.value),
                    trace_id=trace_id,
                    tenant_id=edi_msg.tenant_id,
                    direction=EdiDirection.INBOUND,
                    doc_index=doc_index,
                    trading_partner_id=edi_msg.trading_partner_id,
                    transaction_type=txn_type,
                    standard=standard,
                    business_metadata=business_metadata,
                    payload=cast(JsonValue, json_dict),
                    status=MessageStatus.PARSED,
                    replay_count=edi_msg.replay_count,
                    parent_trace_id=edi_msg.parent_trace_id,
                    original_trace_id=edi_msg.original_trace_id or edi_msg.trace_id,
                )
            )
            if isinstance(raw_ast_dict, dict):
                await project_canonical_business_json(
                    uow=uow,
                    canonical_registry=self.canonical_registry,
                    extractor=extractor,
                    ctx=CanonicalProjectionContext(
                        tenant_id=edi_msg.tenant_id,
                        trace_id=trace_id,
                        direction=EdiDirection.INBOUND,
                        doc_index=doc_index,
                        standard=standard,
                        transaction_type=txn_type,
                        standard_version=edi_msg.envelope_version,
                        trading_partner_id=edi_msg.trading_partner_id,
                        parent_trace_id=edi_msg.parent_trace_id,
                        original_trace_id=edi_msg.original_trace_id or edi_msg.trace_id,
                        replay_count=edi_msg.replay_count,
                        log_prefix="compute_transform",
                    ),
                    ast_dict=raw_ast_dict,
                )
            logger.info(
                "compute_transform.edi_json_saved",
                trace_id=trace_id,
                transaction_type=txn_type,
                doc_index=doc_index,
            )

        # Metadata to emit in event
        txn_type_for_parent = transformed_txns[0].transaction_type if transformed_txns else None

        # 4. Record TRANSFORMATION_SUCCESSFUL on the aggregate — repository drains to outbox.
        edi_msg.complete_transformation(
            direction=EdiDirection.INBOUND.value,
            isa_sender_id=edi_msg.sender_id,
            isa_receiver_id=edi_msg.receiver_id,
            gs_sender_id=gs_sender_global,
            gs_receiver_id=gs_receiver_global,
            transaction_type=txn_type_for_parent,
        )
        await uow.edi_messages.update_outbound_delivery_metadata(edi_msg)
        await uow.edi_messages.flush_events(edi_msg)
        logger.info(
            "compute_transform.outbox_event_dispatched",
            trace_id=trace_id,
        )

        await uow.commit()
