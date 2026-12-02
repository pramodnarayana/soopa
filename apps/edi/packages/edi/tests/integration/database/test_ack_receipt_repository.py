"""Narrow PostgreSQL integration tests for SqlAlchemyAckReceiptRepository."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from database.exceptions import DuplicateEntityError
from database.types import TenantSession
from seedwork.utils import generate_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from edi.adapters.outbound.database.data_plane.ack_receipt_repository import (
    SqlAlchemyAckReceiptRepository,
)
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.ack_receipt import AckReceipt, AckReceiptStatus, AckReceiptType

pytestmark = pytest.mark.integration


async def _bind_tenant_rls(session: AsyncSession, tenant_id: str) -> None:
    """Scope PostgreSQL transaction-local RLS GUC to the isolated test tenant."""
    await session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )


async def test_save_inserts_new_ack_receipt(tenant_db_session: AsyncSession) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    ack_trace_id = generate_id("test_ack_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    receipt = AckReceipt.create_outbound_pending(
        tenant_id=tenant_id,
        inbound_trace_id=trace_id,
        ack_trace_id=ack_trace_id,
        ack_type=AckReceiptType.X12_997,
        control_number="0001",
        raw_content="ISA*00*...",
    )

    saved = await repo.save(receipt)
    loaded = await repo.get_by_ack_trace_id(tenant_id, ack_trace_id)

    assert loaded is not None
    assert loaded.id == saved.id
    assert loaded.tenant_id == tenant_id
    assert loaded.trace_id == trace_id
    assert loaded.ack_trace_id == ack_trace_id
    assert loaded.type == AckReceiptType.X12_997
    assert loaded.direction == EdiDirection.OUTBOUND
    assert loaded.control_number == "0001"
    assert loaded.status == AckReceiptStatus.PENDING
    assert loaded.raw_content == "ISA*00*..."


async def test_save_updates_existing_ack_receipt(tenant_db_session: AsyncSession) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    ack_trace_id = generate_id("test_ack_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    receipt = AckReceipt.create_outbound_pending(
        tenant_id=tenant_id,
        inbound_trace_id=trace_id,
        ack_trace_id=ack_trace_id,
    )
    await repo.save(receipt)

    receipt.mark_sent()
    await repo.save(receipt)

    loaded = await repo.get_by_ack_trace_id(tenant_id, ack_trace_id)
    all_for_trace = await repo.get_by_trace_id(tenant_id, trace_id)
    assert loaded is not None
    assert loaded.status == AckReceiptStatus.SENT
    assert len(all_for_trace) == 1


async def test_get_by_trace_id_orders_receipts_chronologically(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    later_time = datetime.now(UTC)
    earlier_time = later_time - timedelta(seconds=30)

    later_receipt = AckReceipt(
        id=AckReceipt.new_id(),
        tenant_id=tenant_id,
        trace_id=trace_id,
        ack_trace_id=generate_id("test_ack_trace"),
        type=AckReceiptType.X12_997,
        direction=EdiDirection.OUTBOUND,
        status=AckReceiptStatus.SENT,
        received_at=later_time,
        updated_at=later_time,
    )
    earlier_receipt = AckReceipt(
        id=AckReceipt.new_id(),
        tenant_id=tenant_id,
        trace_id=trace_id,
        ack_trace_id=generate_id("test_ack_trace"),
        type=AckReceiptType.MDN,
        direction=EdiDirection.INBOUND,
        status=AckReceiptStatus.RECEIVED,
        received_at=earlier_time,
        updated_at=earlier_time,
    )

    await repo.save(later_receipt)
    await repo.save(earlier_receipt)

    ordered = await repo.get_by_trace_id(tenant_id, trace_id)
    assert [item.id for item in ordered] == [earlier_receipt.id, later_receipt.id]


async def test_update_status_by_ack_trace_id_transitions_status(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    ack_trace_id = generate_id("test_ack_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    receipt = AckReceipt.create_outbound_pending(
        tenant_id=tenant_id,
        inbound_trace_id=trace_id,
        ack_trace_id=ack_trace_id,
    )
    await repo.save(receipt)

    await repo.update_status_by_ack_trace_id(tenant_id, ack_trace_id, AckReceiptStatus.FAILED)

    loaded = await repo.get_by_ack_trace_id(tenant_id, ack_trace_id)
    assert loaded is not None
    assert loaded.status == AckReceiptStatus.FAILED


async def test_save_rejects_duplicate_outbound_ack_per_trace(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    first = AckReceipt.create_outbound_pending(
        tenant_id=tenant_id,
        inbound_trace_id=trace_id,
        ack_trace_id=generate_id("test_ack_trace"),
        ack_type=AckReceiptType.X12_997,
    )
    await repo.save(first)

    duplicate = AckReceipt.create_outbound_pending(
        tenant_id=tenant_id,
        inbound_trace_id=trace_id,
        ack_trace_id=generate_id("test_ack_trace"),
        ack_type=AckReceiptType.X12_997,
    )
    with pytest.raises(DuplicateEntityError):
        await repo.save(duplicate)
