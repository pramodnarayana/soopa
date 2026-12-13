from collections.abc import Awaitable, Callable

import structlog
from edi.application.use_cases.pipeline.compute_outbound_transform_use_case import (
    ComputeOutboundTransformCommand,
    ComputeOutboundTransformUseCase,
)
from edi.application.use_cases.pipeline.compute_transform_use_case import (
    ComputeTransformCommand,
    ComputeTransformUseCase,
)
from edi.domain.exceptions import InvalidMessageError
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders, normalize_segment_terminator
from edi.domain.routing.enums import EdiDirection, EdiEnvelopeStandard
from edi.domain.transaction.enums import EdiStandard
from pubsub.exceptions import ConsumerTerminalError
from seedwork.domain.types import JsonDict
from sharding.domain.exceptions import TenantNotFoundError

logger = structlog.get_logger(__name__)


class EdiComputeDispatcher:
    """
    Dispatcher that routes messages to the pure Python Use Case.
    """

    def __init__(
        self,
        use_case_factory: Callable[[str], Awaitable[ComputeTransformUseCase]],
        outbound_use_case_factory: Callable[[str], Awaitable[ComputeOutboundTransformUseCase]],
    ) -> None:
        self.use_case_factory = use_case_factory
        self.outbound_use_case_factory = outbound_use_case_factory

    def _parse_inbound_command(
        self, *, trace_id: str, tenant_id: str, idempotency_key: str, standard: str
    ) -> ComputeTransformCommand:
        return ComputeTransformCommand(
            trace_id=trace_id,
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            standard=standard,
        )

    def _parse_outbound_command(
        self,
        payload: JsonDict,
        *,
        trace_id: str,
        tenant_id: str,
        idempotency_key: str,
        standard: str,
    ) -> ComputeOutboundTransformCommand:
        try:
            raw_transaction_type = payload["transaction_type"]
            interchange_sender_id = payload["interchange_sender_id"]
            interchange_receiver_id = payload["interchange_receiver_id"]
        except KeyError as e:
            raise InvalidMessageError(f"Missing required field in outbound payload: {e}")

        standard_upper = standard.strip().upper() or EdiStandard.X12.value
        gs_sender_id = payload.get("gs_sender_id")
        gs_receiver_id = payload.get("gs_receiver_id")
        syntax_identifier = payload.get("syntax_identifier")
        usage_indicator = payload.get("usage_indicator")

        if not raw_transaction_type or not str(raw_transaction_type).strip():
            raise InvalidMessageError("Missing or empty transaction_type in outbound compute event")

        if not interchange_sender_id or not interchange_receiver_id:
            raise InvalidMessageError(
                "Missing or empty interchange_sender_id or interchange_receiver_id in outbound compute event"
            )

        if standard_upper == EdiEnvelopeStandard.X12.value and (
            not gs_sender_id or not gs_receiver_id
        ):
            raise InvalidMessageError(
                "Missing or empty gs_sender_id or gs_receiver_id in X12 outbound compute event"
            )

        if standard_upper == EdiEnvelopeStandard.EDIFACT.value and not syntax_identifier:
            raise InvalidMessageError(
                "Missing or empty syntax_identifier in EDIFACT outbound compute event"
            )

        if not usage_indicator:
            raise InvalidMessageError("Missing or empty usage_indicator in outbound compute event")

        default_qual = "14" if standard_upper == EdiEnvelopeStandard.EDIFACT.value else "ZZ"
        default_version = (
            "D96A" if standard_upper == EdiEnvelopeStandard.EDIFACT.value else "005010"
        )

        raw_source_fmt = payload.get("source_format")
        source_format = (
            str(raw_source_fmt).strip()
            if isinstance(raw_source_fmt, str) and raw_source_fmt.strip()
            else None
        )

        return ComputeOutboundTransformCommand(
            trace_id=trace_id,
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            standard=standard,
            source_format=source_format,
            edi_headers=EdiEnvelopeHeaders(
                standard=standard_upper,
                version=str(payload.get("version") or default_version).strip(),
                transaction_type=str(raw_transaction_type).strip(),
                usage_indicator=str(usage_indicator).strip(),
                interchange_sender_qualifier=str(
                    payload.get("interchange_sender_qualifier") or default_qual
                ).strip(),
                interchange_sender_id=str(interchange_sender_id).strip(),
                interchange_receiver_qualifier=str(
                    payload.get("interchange_receiver_qualifier") or default_qual
                ).strip(),
                interchange_receiver_id=str(interchange_receiver_id).strip(),
                gs_sender_id=str(gs_sender_id).strip() if gs_sender_id else None,
                gs_receiver_id=str(gs_receiver_id).strip() if gs_receiver_id else None,
                syntax_identifier=str(syntax_identifier).strip() if syntax_identifier else None,
                segment_terminator=(
                    normalize_segment_terminator(str(payload["segment_terminator"]))
                    if payload.get("segment_terminator") is not None
                    else None
                ),
                element_separator=(
                    str(payload["element_separator"]) if payload.get("element_separator") else None
                ),
                subelement_separator=(
                    str(payload["subelement_separator"])
                    if payload.get("subelement_separator")
                    else None
                ),
            ),
        )

    def _parse_command(
        self, payload: JsonDict, idempotency_key: str
    ) -> ComputeTransformCommand | ComputeOutboundTransformCommand:
        direction_val = payload.get("direction")
        standard_val = payload.get("standard")
        try:
            trace_id = payload["trace_id"]
            tenant_id = payload["tenant_id"]
        except KeyError as e:
            raise InvalidMessageError(f"Missing required field in payload: {e}")

        direction = str(direction_val if direction_val else EdiDirection.INBOUND.value)

        if not trace_id or not tenant_id:
            raise InvalidMessageError("Missing or empty trace_id or tenant_id in payload")

        trace_id_str = str(trace_id)
        tenant_id_str = str(tenant_id)
        standard_str = str(standard_val) if standard_val else EdiStandard.X12.value

        if direction == EdiDirection.INBOUND.value:
            return self._parse_inbound_command(
                trace_id=trace_id_str,
                tenant_id=tenant_id_str,
                idempotency_key=idempotency_key,
                standard=standard_str,
            )
        elif direction == EdiDirection.OUTBOUND.value:
            return self._parse_outbound_command(
                payload,
                trace_id=trace_id_str,
                tenant_id=tenant_id_str,
                idempotency_key=idempotency_key,
                standard=standard_str,
            )
        else:
            raise InvalidMessageError(f"Invalid direction: {direction}")

    async def dispatch_raw(self, body_json: JsonDict) -> None:
        """Parses the queue payload and invokes the pure Domain logic."""
        try:
            payload = body_json.get("payload")
            if not isinstance(payload, dict) or not payload:
                raise InvalidMessageError("Message payload must be a valid JSON dictionary")

            idempotency_key = body_json.get("idempotency_key")
            if not idempotency_key or not str(idempotency_key).strip():
                raise InvalidMessageError("Missing or empty 'idempotency_key' in message body")

            try:
                command = self._parse_command(payload, str(idempotency_key))
            except ValueError as e:
                raise InvalidMessageError(str(e))

        except InvalidMessageError as e:
            logger.exception("edi_message_validation_failed", error=str(e))
            raise ConsumerTerminalError(f"Permanently malformed EDI compute message: {e}") from e

        try:
            logger.info("sqs_message_received", trace_id=command.trace_id)

            if isinstance(command, ComputeTransformCommand):
                inbound_use_case = await self.use_case_factory(command.tenant_id)
                await inbound_use_case.execute(command)
            else:
                outbound_use_case = await self.outbound_use_case_factory(command.tenant_id)
                await outbound_use_case.execute(command)

            logger.info("edi_transformed_successfully", trace_id=command.trace_id)

        except TenantNotFoundError as exc:
            logger.error(
                "compute_worker.tenant_not_found_terminal_error",
                tenant_id=command.tenant_id,
                trace_id=command.trace_id,
                error=str(exc),
            )
            raise ConsumerTerminalError(
                f"Tenant {command.tenant_id} not found in Global DB"
            ) from exc
        except Exception:
            logger.exception("edi_message_processing_failed")
            raise
