"""SQLAlchemy Data Plane Repository for tenant-scoped AckReceipt records."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select

from database.types import TenantSession
from edi.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from edi.adapters.outbound.database.models.data_plane import AckReceipt as OrmAckReceipt
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.ack_receipt import (
    AckReceipt,
    AckReceiptStatus,
    AckReceiptType,
)
from edi.ports.outbound.ack_receipt_repository import AckReceiptRepositoryPort


class SqlAlchemyAckReceiptRepository(TenantSqlAlchemyRepository, AckReceiptRepositoryPort):
    """Explicit Data-Mapper repository for tenant-scoped ack_receipts."""

    def __init__(self, session: TenantSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(record: OrmAckReceipt) -> AckReceipt:
        return AckReceipt(
            id=record.id,
            tenant_id=record.tenant_id,
            trace_id=record.trace_id,
            ack_trace_id=record.ack_trace_id,
            type=AckReceiptType(record.type),
            direction=EdiDirection(record.direction),
            control_number=record.control_number,
            status=AckReceiptStatus(record.status),
            raw_content=record.raw_content,
            received_at=record.received_at,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _update_record_from_domain(record: OrmAckReceipt, entity: AckReceipt) -> None:
        record.tenant_id = entity.tenant_id
        record.trace_id = entity.trace_id
        record.ack_trace_id = entity.ack_trace_id
        record.type = entity.type.value
        record.direction = entity.direction.value
        record.control_number = entity.control_number
        record.status = entity.status.value
        record.raw_content = entity.raw_content
        record.received_at = entity.received_at
        record.updated_at = entity.updated_at

    async def save(self, receipt: AckReceipt) -> AckReceipt:
        async with self.session.begin_nested():
            stmt = select(OrmAckReceipt).where(
                OrmAckReceipt.id == receipt.id,
                OrmAckReceipt.tenant_id == receipt.tenant_id,
            )
            record = (await self.session.execute(stmt)).scalar_one_or_none()
            if record is None:
                record = OrmAckReceipt(id=receipt.id)
                self.session.add(record)
            self._update_record_from_domain(record, receipt)
            await self.flush()
            return self._to_domain_model(record)

    async def get_by_trace_id(self, tenant_id: str, trace_id: str) -> Sequence[AckReceipt]:
        stmt = (
            select(OrmAckReceipt)
            .where(
                OrmAckReceipt.tenant_id == tenant_id,
                OrmAckReceipt.trace_id == trace_id,
            )
            .order_by(OrmAckReceipt.received_at.asc())
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(r) for r in rows]

    async def get_by_ack_trace_id(self, tenant_id: str, ack_trace_id: str) -> AckReceipt | None:
        stmt = select(OrmAckReceipt).where(
            OrmAckReceipt.tenant_id == tenant_id,
            OrmAckReceipt.ack_trace_id == ack_trace_id,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        return self._to_domain_model(record) if record else None

    async def update_status_by_ack_trace_id(
        self,
        tenant_id: str,
        ack_trace_id: str,
        status: AckReceiptStatus,
    ) -> None:
        stmt = select(OrmAckReceipt).where(
            OrmAckReceipt.tenant_id == tenant_id,
            OrmAckReceipt.ack_trace_id == ack_trace_id,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        if record is None:
            return
        record.status = status.value
        record.updated_at = datetime.now(UTC)
        await self.flush()


__all__ = ["SqlAlchemyAckReceiptRepository"]
