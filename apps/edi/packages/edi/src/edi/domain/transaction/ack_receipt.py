"""Pure Domain Entity for EDI Acknowledgment Receipts (997, MDN, CONTRL)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from seedwork.utils import generate_id, trim

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.routing.enums import EdiDirection


class AckReceiptType(StrEnum):
    """Canonical EDI acknowledgment protocol types."""

    X12_997 = "997"
    X12_999 = "999"
    MDN = "MDN"
    CONTRL = "CONTRL"


class AckReceiptStatus(StrEnum):
    """Lifecycle status of an outbound or inbound acknowledgment receipt."""

    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    RECEIVED = "RECEIVED"


@dataclass(kw_only=True)
class AckReceipt:
    """Domain entity linking an EDI interchange trace to its generated or received acknowledgment."""

    ID_PREFIX = DomainIdPrefix.EDI_ACK.value

    id: str
    tenant_id: str
    trace_id: str
    ack_trace_id: str | None = None
    type: AckReceiptType = AckReceiptType.X12_997
    direction: EdiDirection = EdiDirection.OUTBOUND
    control_number: str | None = None
    status: AckReceiptStatus = AckReceiptStatus.PENDING
    raw_content: str | None = None
    received_at: datetime
    updated_at: datetime

    @classmethod
    def new_id(cls) -> str:
        return generate_id(cls.ID_PREFIX)

    @classmethod
    def create_outbound_pending(
        cls,
        *,
        tenant_id: str,
        inbound_trace_id: str,
        ack_trace_id: str,
        ack_type: AckReceiptType = AckReceiptType.X12_997,
        control_number: str | None = None,
        raw_content: str | None = None,
    ) -> AckReceipt:
        """Create a pending outbound acknowledgment receipt correlated to the inbound trace."""
        now = datetime.now(UTC)
        return cls(
            id=cls.new_id(),
            tenant_id=tenant_id,
            trace_id=inbound_trace_id,
            ack_trace_id=ack_trace_id,
            type=ack_type,
            direction=EdiDirection.OUTBOUND,
            control_number=trim(control_number),
            status=AckReceiptStatus.PENDING,
            raw_content=raw_content,
            received_at=now,
            updated_at=now,
        )

    @classmethod
    def create_outbound_failed(
        cls,
        *,
        tenant_id: str,
        inbound_trace_id: str,
        ack_type: AckReceiptType = AckReceiptType.X12_997,
        raw_content: str | None = None,
    ) -> AckReceipt:
        """Create a failed outbound acknowledgment receipt without fabricating an ACK trace ID."""
        now = datetime.now(UTC)
        return cls(
            id=cls.new_id(),
            tenant_id=tenant_id,
            trace_id=inbound_trace_id,
            ack_trace_id=None,
            type=ack_type,
            direction=EdiDirection.OUTBOUND,
            control_number=None,
            status=AckReceiptStatus.FAILED,
            raw_content=raw_content,
            received_at=now,
            updated_at=now,
        )

    @classmethod
    def create_inbound_reconciled(
        cls,
        *,
        tenant_id: str,
        outbound_trace_id: str,
        ack_trace_id: str,
        ack_type: AckReceiptType,
        control_number: str | None,
        status: AckReceiptStatus,
        raw_content: str | None = None,
    ) -> AckReceipt:
        """Create an inbound functional acknowledgment receipt linked to its original outbound trace."""
        now = datetime.now(UTC)
        return cls(
            id=cls.new_id(),
            tenant_id=tenant_id,
            trace_id=outbound_trace_id,
            ack_trace_id=ack_trace_id,
            type=ack_type,
            direction=EdiDirection.INBOUND,
            control_number=trim(control_number),
            status=status,
            raw_content=raw_content,
            received_at=now,
            updated_at=now,
        )

    def mark_sent(self) -> None:
        self.status = AckReceiptStatus.SENT
        self.updated_at = datetime.now(UTC)

    def mark_failed(self) -> None:
        self.status = AckReceiptStatus.FAILED
        self.updated_at = datetime.now(UTC)


__all__ = [
    "AckReceipt",
    "AckReceiptStatus",
    "AckReceiptType",
]
