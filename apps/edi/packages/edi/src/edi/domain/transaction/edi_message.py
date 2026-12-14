"""EDI Raw Wire Message Transaction Aggregate Root."""

from __future__ import annotations

from dataclasses import dataclass, replace

from edi.domain.enums import EdiTraceEventType
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.enums import MessageStatus, ReplayCheckpoint, ReplayMode
from edi.domain.transaction.events import TransformRequestedEvent
from edi.domain.transaction.record_base import EdiRecordBase
from edi.domain.types import JsonValue

__all__ = ["EdiMessage"]


@dataclass(kw_only=True)
class EdiMessage(EdiRecordBase):
    format_standard: str | None = None
    transaction_type: str | None = None
    connection_type: str | None = None
    sender_id: str | None = None
    receiver_id: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    trading_partner_id: str | None = None
    as2_connection_id: str | None = None
    as2_sender_id: str | None = None
    as2_receiver_id: str | None = None
    message_id: str | None = None
    mdn_id: str | None = None
    mdn_mode: str | None = None
    mdn_response: str | None = None
    file_name: str | None = None
    content_type: str | None = None
    signature_algorithm: str | None = None
    encryption_algorithm: str | None = None
    state: str | None = None
    msg_headers: str | None = None
    edi_data: str | None = None
    response: str | None = None
    headers: dict[str, JsonValue] | None = None
    storage_uri: str | None = None
    interchange_control_no: str | None = None
    envelope_version: str | None = None
    usage_indicator: str | None = None
    file_size_bytes: int | None = None

    def clone_for_transform_retry(self, new_id: str, new_trace_id: str) -> EdiMessage:
        cloned = replace(
            self,
            id=new_id,
            trace_id=new_trace_id,
            parent_trace_id=self.trace_id,
            original_trace_id=self.original_trace_id or self.trace_id,
            replay_count=self.replay_count + 1,
            status=MessageStatus.RECEIVED,
            error_code=None,
            error_details=None,
            status_message=None,
        )
        cloned.clear_domain_events()
        cloned.clear_trace_events()
        return cloned

    def clone_for_delivery_retry(self, new_id: str, new_trace_id: str) -> EdiMessage:
        cloned = replace(
            self,
            id=new_id,
            trace_id=new_trace_id,
            parent_trace_id=self.trace_id,
            original_trace_id=self.original_trace_id or self.trace_id,
            replay_count=self.replay_count + 1,
            status=MessageStatus.PENDING_DELIVERY,
            error_code=None,
            error_details=None,
            status_message=None,
        )
        cloned.clear_domain_events()
        cloned.clear_trace_events()
        return cloned

    def clone_with_modified_payload(
        self,
        *,
        new_id: str,
        new_trace_id: str,
        modified_payload: str,
        actor: str,
        anchor_record: EdiRecordBase | None = None,
    ) -> EdiMessage:
        """Clone with operator-corrected raw EDI payload and record audit traces on both records."""
        anchor = anchor_record or self
        root_trace_id = anchor.original_trace_id or self.original_trace_id or anchor.trace_id
        is_inbound = self.direction == EdiDirection.INBOUND
        new_msg = EdiMessage(
            id=new_id,
            tenant_id=self.tenant_id,
            trace_id=new_trace_id,
            parent_trace_id=anchor.trace_id,
            original_trace_id=root_trace_id,
            replay_count=anchor.replay_count + 1,
            direction=self.direction,
            status=MessageStatus.RECEIVED if is_inbound else MessageStatus.TRANSFORMED,
            format_standard=self.format_standard,
            transaction_type=self.transaction_type,
            connection_type=self.connection_type,
            sender_id=self.sender_id,
            receiver_id=self.receiver_id,
            gs_sender_id=self.gs_sender_id,
            gs_receiver_id=self.gs_receiver_id,
            trading_partner_id=self.trading_partner_id,
            as2_connection_id=self.as2_connection_id,
            envelope_version=self.envelope_version,
            usage_indicator=self.usage_indicator,
            edi_data=modified_payload,
        )

        if is_inbound:
            new_msg.request_transformation(
                trading_partner_id=new_msg.trading_partner_id,
                sender_id=new_msg.sender_id,
                receiver_id=new_msg.receiver_id,
                edi_message_id=new_msg.id,
            )
            checkpoint = ReplayCheckpoint.TRANSFORM
        else:
            new_msg.request_delivery(
                trading_partner_id=new_msg.trading_partner_id,
                transaction_type=new_msg.transaction_type,
            )
            checkpoint = ReplayCheckpoint.DELIVERY

        anchor.record_replay_requested(
            checkpoint=checkpoint,
            mode=ReplayMode.MODIFIED,
            new_trace_id=new_trace_id,
            actor=actor,
        )
        new_msg.record_received(
            actor=actor,
            replay_mode=ReplayMode.MODIFIED.value,
            checkpoint=checkpoint.value,
            parent_trace_id=anchor.trace_id,
            original_trace_id=root_trace_id,
        )
        return new_msg

    def prepare_bulk_transform_replay(self, *, actor: str, idempotency_key: str) -> None:
        if self.direction == EdiDirection.INBOUND:
            self.request_transformation(
                trading_partner_id=self.trading_partner_id,
                sender_id=self.sender_id,
                receiver_id=self.receiver_id,
                edi_message_id=self.id,
                idempotency_key=idempotency_key,
            )
        self.record_replay_requested(
            checkpoint=ReplayCheckpoint.TRANSFORM,
            mode=ReplayMode.BULK,
            actor=actor,
        )

    def prepare_bulk_delivery_replay(self, *, actor: str, idempotency_key: str) -> None:
        self.request_delivery(
            trading_partner_id=self.trading_partner_id,
            transaction_type=self.transaction_type,
            idempotency_key=idempotency_key,
        )
        self.record_replay_requested(
            checkpoint=ReplayCheckpoint.DELIVERY,
            mode=ReplayMode.BULK,
            actor=actor,
        )

    def mark_outbound_pending_delivery(
        self,
        *,
        edi_data: str,
        format_standard: str,
        transaction_type: str,
        sender_id: str,
        receiver_id: str,
        gs_sender_id: str | None,
        gs_receiver_id: str | None,
        trading_partner_id: str | None,
        envelope_version: str | None = None,
        usage_indicator: str | None = None,
        interchange_control_no: str | None = None,
    ) -> None:
        self.edi_data = edi_data
        self.format_standard = format_standard
        self.transaction_type = transaction_type
        self.status = MessageStatus.PENDING_DELIVERY
        self.sender_id = sender_id
        self.receiver_id = receiver_id
        self.gs_sender_id = gs_sender_id
        self.gs_receiver_id = gs_receiver_id
        self.trading_partner_id = trading_partner_id
        if envelope_version is not None:
            self.envelope_version = envelope_version
        if usage_indicator is not None:
            self.usage_indicator = usage_indicator
        if interchange_control_no is not None:
            self.interchange_control_no = interchange_control_no

    @classmethod
    def create_outbound(
        cls,
        *,
        id: str,
        trace_id: str,
        tenant_id: str,
        replay_count: int = 0,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        edi_data: str,
        format_standard: str,
        transaction_type: str,
        sender_id: str,
        receiver_id: str,
        gs_sender_id: str | None,
        gs_receiver_id: str | None,
        trading_partner_id: str | None,
        envelope_version: str | None = None,
        usage_indicator: str | None = None,
        interchange_control_no: str | None = None,
    ) -> EdiMessage:
        instance = cls(
            id=id,
            trace_id=trace_id,
            tenant_id=tenant_id,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.PENDING_DELIVERY,
            replay_count=replay_count,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
        )
        instance.mark_outbound_pending_delivery(
            edi_data=edi_data,
            format_standard=format_standard,
            transaction_type=transaction_type,
            sender_id=sender_id,
            receiver_id=receiver_id,
            gs_sender_id=gs_sender_id,
            gs_receiver_id=gs_receiver_id,
            trading_partner_id=trading_partner_id,
            envelope_version=envelope_version,
            usage_indicator=usage_indicator,
            interchange_control_no=interchange_control_no,
        )
        return instance

    def mark_inbound_ack_completed(
        self,
        *,
        outbound_trace_id: str | None = None,
        control_number: str | None = None,
        reconciled: bool = True,
    ) -> None:
        """Complete an inbound functional ACK stored/reconciled without a delivery route."""
        self.status = MessageStatus.SUCCESS
        self.status_message = None
        self.error_code = None
        self.error_details = None
        event_type = (
            EdiTraceEventType.ACK_RECONCILED
            if reconciled
            else EdiTraceEventType.ACK_STORED_UNMATCHED
        )
        self._append_trace(
            event_type,
            outbound_trace_id=outbound_trace_id,
            control_number=control_number,
        )

    def record_transform_succeeded(self) -> None:
        """Record a successful transformation trace event on this EDI wire message."""
        self._append_trace(EdiTraceEventType.TRANSFORMATION_SUCCESSFUL)

    def record_outbound_ack_reconciled(
        self,
        *,
        ack_trace_id: str,
        control_number: str | None = None,
        ack_status: str | None = None,
    ) -> None:
        """Record an audit trace event when a partner's inbound 997/CONTRL reconciles this outbound trace."""
        self._append_trace(
            EdiTraceEventType.ACK_RECONCILED,
            ack_trace_id=ack_trace_id,
            control_number=control_number,
            ack_status=ack_status,
        )

    @classmethod
    def create_inbound(
        cls,
        *,
        id: str,
        trace_id: str,
        tenant_id: str,
        edi_data: str,
        status: str,
        trading_partner_id: str,
        sender_id: str,
        receiver_id: str,
        connection_type: str,
        as2_message_id: str | None = None,
    ) -> EdiMessage:
        instance = cls(
            id=id,
            trace_id=trace_id,
            tenant_id=tenant_id,
            direction=EdiDirection.INBOUND,
            status=MessageStatus(status),
            edi_data=edi_data,
            trading_partner_id=trading_partner_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            connection_type=connection_type,
            message_id=as2_message_id,
        )
        if status == MessageStatus.RECEIVED.value:
            instance.add_domain_event(
                TransformRequestedEvent(
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    sender_id=sender_id,
                    receiver_id=receiver_id,
                    direction="INBOUND",
                    edi_message_id=as2_message_id,
                )
            )
        return instance
