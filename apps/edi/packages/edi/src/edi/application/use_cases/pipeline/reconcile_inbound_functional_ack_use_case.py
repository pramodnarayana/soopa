"""Application Use Case and Reconciler for Inbound Functional Acknowledgments (997/999/CONTRL)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import EdiError, TraceNotFoundEdiError
from edi.domain.transaction.ack_receipt import AckReceipt
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.functional_ack_parser import extract_inbound_functional_ack_groups
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

__all__ = [
    "InboundFunctionalAckReconciler",
    "ReconcileFunctionalAckCommand",
    "ReconcileFunctionalAckResult",
    "ReconcileInboundFunctionalAckUseCase",
]


@dataclass(frozen=True, kw_only=True)
class ReconcileFunctionalAckCommand:
    """Command to reconcile an inbound 997/999/CONTRL trace against outbound interchanges."""

    tenant_id: str
    inbound_trace_id: str


@dataclass(frozen=True, kw_only=True)
class ReconcileFunctionalAckResult:
    """Structured reconciliation summary returned after persisting inbound AckReceipts."""

    reconciled_outbound_trace_ids: tuple[str, ...] = ()
    matched_control_numbers: tuple[str, ...] = ()
    unmatched_control_numbers: tuple[str, ...] = ()


class InboundFunctionalAckReconciler:
    """Stateless application collaborator correlating inbound ACKs within an active Unit of Work."""

    async def reconcile_in_uow(
        self,
        uow: DataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        inbound_trace_id: str,
        edi_msg: EdiMessage,
        edi_jsons: Sequence[EdiJson],
    ) -> ReconcileFunctionalAckResult:
        """Extract AK1/AK9 or UCI/UCF groups and attach inbound AckReceipts atomically."""
        matched_traces: list[str] = []
        matched_controls: list[str] = []
        unmatched_controls: list[str] = []

        for edi_json in edi_jsons:
            groups = extract_inbound_functional_ack_groups(
                edi_json.payload,
                standard=edi_json.standard or edi_msg.format_standard,
                transaction_type=edi_json.transaction_type or edi_msg.transaction_type,
            )
            for group in groups:
                ctrl_no = group.group_control_number
                if not ctrl_no:
                    logger.warning(
                        "functional_ack_reconciliation.missing_control_number",
                        tenant_id=tenant_id,
                        inbound_trace_id=inbound_trace_id,
                        ack_type=group.ack_type.value,
                        functional_group_id=group.functional_group_id,
                    )
                    continue

                outbound_msg = await uow.edi_messages.find_outbound_for_ack_reconciliation(
                    tenant_id=tenant_id,
                    control_number=ctrl_no,
                    trading_partner_id=edi_msg.trading_partner_id,
                    functional_group_id=group.functional_group_id,
                )
                if outbound_msg is None:
                    unmatched_controls.append(ctrl_no)
                    logger.info(
                        "functional_ack_reconciliation.outbound_not_found",
                        tenant_id=tenant_id,
                        inbound_trace_id=inbound_trace_id,
                        trading_partner_id=edi_msg.trading_partner_id,
                        control_number=ctrl_no,
                        functional_group_id=group.functional_group_id,
                    )
                    continue

                matched_traces.append(outbound_msg.trace_id)
                matched_controls.append(ctrl_no)

                receipt = AckReceipt.create_inbound_reconciled(
                    tenant_id=tenant_id,
                    outbound_trace_id=outbound_msg.trace_id,
                    ack_trace_id=inbound_trace_id,
                    ack_type=group.ack_type,
                    control_number=ctrl_no,
                    status=group.receipt_status,
                    raw_content=edi_msg.edi_data,
                )
                inserted = await uow.ack_receipts.save_inbound_idempotent(receipt)
                if not inserted:
                    continue

                outbound_msg.record_outbound_ack_reconciled(
                    ack_trace_id=inbound_trace_id,
                    control_number=ctrl_no,
                    ack_status=group.ack_status_code or group.receipt_status.value,
                )
                await uow.edi_messages.flush_events(outbound_msg)
                logger.info(
                    "functional_ack_reconciliation.matched",
                    tenant_id=tenant_id,
                    inbound_trace_id=inbound_trace_id,
                    outbound_trace_id=outbound_msg.trace_id,
                    control_number=ctrl_no,
                    ack_status=group.receipt_status.value,
                )

        return ReconcileFunctionalAckResult(
            reconciled_outbound_trace_ids=tuple(matched_traces),
            matched_control_numbers=tuple(matched_controls),
            unmatched_control_numbers=tuple(unmatched_controls),
        )


class ReconcileInboundFunctionalAckUseCase:
    """Use case for standalone reconciliation of an inbound 997/999/CONTRL trace."""

    def __init__(
        self,
        uow_factory: Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        reconciler: InboundFunctionalAckReconciler | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._reconciler = reconciler or InboundFunctionalAckReconciler()

    async def execute(
        self, command: ReconcileFunctionalAckCommand
    ) -> Result[ReconcileFunctionalAckResult, EdiError]:
        """Load the inbound trace and reconcile within a dedicated unit of work."""
        async with self._uow_factory() as uow, uow:
            edi_msg = await uow.edi_messages.get_edi_message(
                command.inbound_trace_id, tenant_id=command.tenant_id
            )
            if edi_msg is None:
                return Result.fail(TraceNotFoundEdiError.for_trace_id(command.inbound_trace_id))
            edi_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(
                command.inbound_trace_id, command.tenant_id
            )
            result = await self._reconciler.reconcile_in_uow(
                uow,
                tenant_id=command.tenant_id,
                inbound_trace_id=command.inbound_trace_id,
                edi_msg=edi_msg,
                edi_jsons=edi_jsons,
            )
            await uow.commit()
            return Result.ok(result)
