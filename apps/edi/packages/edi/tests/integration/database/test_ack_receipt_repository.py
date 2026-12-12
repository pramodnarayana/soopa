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
from edi.adapters.outbound.database.data_plane.edi_json_repository import (
    SqlAlchemyEdiJsonRepository,
)
from edi.adapters.outbound.database.data_plane.edi_message_repository import (
    SqlAlchemyEdiMessageRepository,
)
from edi.adapters.outbound.database.data_plane.transaction_query_repository import (
    SqlAlchemyTransactionQueryRepository,
)
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.ack_receipt import AckReceipt, AckReceiptStatus, AckReceiptType
from edi.domain.transaction.dashboard import (
    DashboardTimeWindow,
    TransactionDashboardCriteria,
    resolve_dashboard_window_bounds,
)
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.summary import (
    TransactionListCriteria,
    TransactionOverallStatus,
    TransactionStageState,
)
from edi.testing.fakes.pipeline_fakes import InMemoryStorageAdapter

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


async def test_save_inbound_idempotent_deduplicates_on_partial_unique_index(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    outbound_trace_id = generate_id("test_trace")
    ack_trace_id = generate_id("test_ack_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    first = AckReceipt.create_inbound_reconciled(
        tenant_id=tenant_id,
        outbound_trace_id=outbound_trace_id,
        ack_trace_id=ack_trace_id,
        ack_type=AckReceiptType.X12_997,
        control_number="81065060",
        status=AckReceiptStatus.RECEIVED,
    )
    duplicate = AckReceipt.create_inbound_reconciled(
        tenant_id=tenant_id,
        outbound_trace_id=outbound_trace_id,
        ack_trace_id=ack_trace_id,
        ack_type=AckReceiptType.X12_997,
        control_number="81065060",
        status=AckReceiptStatus.RECEIVED,
    )
    null_ctrl_first = AckReceipt.create_inbound_reconciled(
        tenant_id=tenant_id,
        outbound_trace_id=outbound_trace_id,
        ack_trace_id=ack_trace_id,
        ack_type=AckReceiptType.X12_997,
        control_number=None,
        status=AckReceiptStatus.RECEIVED,
    )
    null_ctrl_dup = AckReceipt.create_inbound_reconciled(
        tenant_id=tenant_id,
        outbound_trace_id=outbound_trace_id,
        ack_trace_id=ack_trace_id,
        ack_type=AckReceiptType.X12_997,
        control_number=None,
        status=AckReceiptStatus.RECEIVED,
    )

    assert await repo.save_inbound_idempotent(first) is True
    assert await repo.save_inbound_idempotent(duplicate) is False
    assert await repo.save_inbound_idempotent(null_ctrl_first) is True
    assert await repo.save_inbound_idempotent(null_ctrl_dup) is False

    all_for_ack = await repo.get_all_by_ack_trace_id(tenant_id, ack_trace_id)
    assert len(all_for_ack) == 2


async def test_update_status_by_ack_trace_id_ignores_inbound_receipts(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    outbound_trace_id = generate_id("test_trace")
    ack_trace_id = generate_id("test_ack_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyAckReceiptRepository(TenantSession(tenant_db_session))
    inbound = AckReceipt.create_inbound_reconciled(
        tenant_id=tenant_id,
        outbound_trace_id=outbound_trace_id,
        ack_trace_id=ack_trace_id,
        ack_type=AckReceiptType.X12_997,
        control_number="501",
        status=AckReceiptStatus.RECEIVED,
    )
    await repo.save_inbound_idempotent(inbound)

    await repo.update_status_by_ack_trace_id(tenant_id, ack_trace_id, AckReceiptStatus.FAILED)

    loaded = await repo.get_by_ack_trace_id(tenant_id, ack_trace_id)
    assert loaded is not None
    assert loaded.status == AckReceiptStatus.RECEIVED


async def test_find_outbound_for_ack_reconciliation_matches_gs06_different_from_isa13(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    partner_id = generate_id("test_tp")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    msg_repo = SqlAlchemyEdiMessageRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    raw_edi = (
        "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
        "*260101*1200*U*00401*000000001*0*P*>~"
        "GS*SM*SENDER*RECEIVER*20260101*1200*81065060*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*81065060~IEA*1*000000001~"
    )
    outbound = EdiMessage.create_outbound(
        id=generate_id("edi_msg"),
        trace_id=trace_id,
        tenant_id=tenant_id,
        edi_data=raw_edi,
        format_standard="X12",
        transaction_type="204",
        sender_id="SENDER",
        receiver_id="RECEIVER",
        gs_sender_id="SENDER",
        gs_receiver_id="RECEIVER",
        trading_partner_id=partner_id,
        interchange_control_no="000000001",
    )
    outbound.status = MessageStatus.DELIVERED
    await msg_repo.save(outbound)

    found = await msg_repo.find_outbound_for_ack_reconciliation(
        tenant_id=tenant_id,
        control_number="81065060",
        trading_partner_id=partner_id,
        functional_group_id="SM",
    )
    assert found is not None
    assert found.trace_id == outbound.trace_id


async def test_find_outbound_for_ack_reconciliation_excludes_error_status(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    partner_id = generate_id("test_tp")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    msg_repo = SqlAlchemyEdiMessageRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    raw_edi = (
        "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
        "*260101*1200*U*00401*000000999*0*P*>~"
        "GS*SM*SENDER*RECEIVER*20260101*1200*999*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*999~IEA*1*000000999~"
    )
    errored = EdiMessage.create_outbound(
        id=generate_id("edi_msg"),
        trace_id=generate_id("test_trace"),
        tenant_id=tenant_id,
        edi_data=raw_edi,
        format_standard="X12",
        transaction_type="204",
        sender_id="SENDER",
        receiver_id="RECEIVER",
        gs_sender_id="SENDER",
        gs_receiver_id="RECEIVER",
        trading_partner_id=partner_id,
        interchange_control_no="000000999",
    )
    errored.status = MessageStatus.ERROR
    await msg_repo.save(errored)

    found = await msg_repo.find_outbound_for_ack_reconciliation(
        tenant_id=tenant_id,
        control_number="999",
        trading_partner_id=partner_id,
        functional_group_id="SM",
    )
    assert found is None


async def test_transaction_query_projects_unrouted_inbound_ack_as_completed(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    storage = InMemoryStorageAdapter()
    msg_repo = SqlAlchemyEdiMessageRepository(TenantSession(tenant_db_session), storage)
    json_repo = SqlAlchemyEdiJsonRepository(TenantSession(tenant_db_session), storage)
    query_repo = SqlAlchemyTransactionQueryRepository(TenantSession(tenant_db_session))

    await msg_repo.save(
        EdiMessage(
            id=generate_id("edi_msg"),
            trace_id=trace_id,
            tenant_id=tenant_id,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.SUCCESS,
            format_standard="X12",
            transaction_type="997",
            edi_data="ISA*00*...~GS*FA*...~ST*997*0001~AK1*SM*888~AK9*A*1*1*1~",
        )
    )
    await json_repo.save(
        EdiJson(
            id=generate_id("edi_json"),
            trace_id=trace_id,
            tenant_id=tenant_id,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.SUCCESS,
            standard="x12",
            transaction_type="997",
            payload=[{"AK1": {"AK101": "SM", "AK102": "888"}, "AK9": {"AK901": "A"}}],
        )
    )

    page = await query_repo.list_transactions(TransactionListCriteria(tenant_id=tenant_id))
    assert len(page.items) == 1
    assert page.items[0].overall_status == TransactionOverallStatus.COMPLETED
    assert page.items[0].delivery_status == TransactionStageState.COMPLETED

    now = datetime.now(UTC) + timedelta(minutes=1)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.HOURS_6, now=now)
    dashboard = await query_repo.get_dashboard_summary(
        TransactionDashboardCriteria(
            tenant_id=tenant_id,
            window=DashboardTimeWindow.HOURS_6,
            granularity=bounds.granularity,
            created_after=bounds.start_at,
            created_before=bounds.end_at,
            stalled_cutoff=now - timedelta(minutes=15),
            bucket_starts=bounds.bucket_starts,
        )
    )
    assert dashboard.kpis.delivered_count == 1
    assert dashboard.kpis.success_rate_pct == 100.0
