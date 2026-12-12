"""Unit tests for inbound 997/999/CONTRL reconciliation and optional routing."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Callable
from typing import cast

import pytest

from edi.application.use_cases.pipeline.delivery_router_use_case import DeliveryRouterUseCase
from edi.application.use_cases.pipeline.reconcile_inbound_functional_ack_use_case import (
    ReconcileFunctionalAckCommand,
    ReconcileInboundFunctionalAckUseCase,
)
from edi.domain.enums import EdiTraceEventType
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.routing.enums import EdiConnectionType, EdiDirection
from edi.domain.transaction.ack_receipt import AckReceiptStatus, AckReceiptType
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.domain.transaction.summary import (
    TransactionOverallStatus,
    TransactionStageState,
    derive_transaction_pipeline_state,
)
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork

TENANT_ID = "ten_ack"
PARTNER_ID = "edi_tp_chrobinson"


def _uow_factory(
    uow: FakeDataPlaneUnitOfWork,
) -> Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]]:
    @contextlib.asynccontextmanager
    async def _ctx() -> AsyncIterator[DataPlaneUnitOfWorkPort]:
        yield cast(DataPlaneUnitOfWorkPort, uow)

    return _ctx


def _seed_partner(uow: FakeDataPlaneUnitOfWork) -> None:
    uow.repository.trading_partners[PARTNER_ID] = {
        "id": PARTNER_ID,
        "tenant_id": TENANT_ID,
        "name": "C.H. Robinson",
        "status": TradingPartnerStatus.ACTIVE.value,
    }


@pytest.mark.asyncio
async def test_reconcile_997_attaches_received_ack_receipt_to_outbound_trace() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)

    outbound_trace = "11111111-1111-1111-1111-111111111001"
    outbound_edi = (
        "ISA*00*          *00*          *ZZ*GREATLAKES_AS2 *ZZ*CHROBINSON_AS2 "
        "*260101*1200*U*00401*081065060*0*P*>~"
        "GS*SM*GREATLAKES*CHROBINSON*20260101*1200*81065060*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*81065060~IEA*1*081065060~"
    )
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_1",
            trace_id=outbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            format_standard="X12",
            transaction_type="204",
            sender_id="GREATLAKES_AS2",
            receiver_id="CHROBINSON_AS2",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="081065060",
            edi_data=outbound_edi,
        )
    )

    inbound_trace = "22222222-2222-2222-2222-222222222001"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_997",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type="997",
            sender_id="CHROBINSON_AS2",
            receiver_id="GREATLAKES_AS2",
            trading_partner_id=PARTNER_ID,
            edi_data="ISA*...*000000009*0*P*>~GS*FA*...~",
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_997",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            payload=[
                {
                    "AK1": {"AK101": "SM", "AK102": "81065060"},
                    "AK9": {"AK901": "A", "AK902": "1", "AK903": "1", "AK904": "1"},
                }
            ],
        )
    )

    use_case = ReconcileInboundFunctionalAckUseCase(_uow_factory(uow))
    result = await use_case.execute(
        ReconcileFunctionalAckCommand(tenant_id=TENANT_ID, inbound_trace_id=inbound_trace)
    )
    # Re-run to verify idempotency.
    await use_case.execute(
        ReconcileFunctionalAckCommand(tenant_id=TENANT_ID, inbound_trace_id=inbound_trace)
    )

    assert result.is_ok
    unwrapped = result.unwrap()
    assert unwrapped.reconciled_outbound_trace_ids == (outbound_trace,)
    assert unwrapped.matched_control_numbers == ("81065060",)
    receipts = await uow.ack_receipts.get_by_trace_id(TENANT_ID, outbound_trace)
    assert len(receipts) == 1
    assert receipts[0].direction == EdiDirection.INBOUND
    assert receipts[0].type == AckReceiptType.X12_997
    assert receipts[0].ack_trace_id == inbound_trace
    assert receipts[0].status == AckReceiptStatus.RECEIVED
    assert receipts[0].control_number == "81065060"


@pytest.mark.asyncio
async def test_reconcile_rejected_997_marks_ack_receipt_failed_via_edi_data_fallback() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)

    outbound_trace = "11111111-1111-1111-1111-111111111002"
    outbound_edi = (
        "ISA*00*          *00*          *ZZ*GREATLAKES_AS2 *ZZ*CHROBINSON_AS2 "
        "*260101*1200*U*00401*000000105*0*P*>~"
        "GS*SM*GREATLAKES*CHROBINSON*20260101*1200*000000105*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*000000105~IEA*1*000000105~"
    )
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_legacy",
            trace_id=outbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no=None,
            edi_data=outbound_edi,
        )
    )

    inbound_trace = "22222222-2222-2222-2222-222222222002"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_997_rej",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            edi_data="ISA*997~",
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_997_rej",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            payload=[{"AK1": {"AK101": "SM", "AK102": "105"}, "AK9": {"AK901": "R", "AK905": "5"}}],
        )
    )

    result = await ReconcileInboundFunctionalAckUseCase(_uow_factory(uow)).execute(
        ReconcileFunctionalAckCommand(tenant_id=TENANT_ID, inbound_trace_id=inbound_trace)
    )

    assert result.is_ok
    assert result.unwrap().reconciled_outbound_trace_ids == (outbound_trace,)
    receipt = await uow.ack_receipts.get_by_ack_trace_id(TENANT_ID, inbound_trace)
    assert receipt is not None
    assert receipt.status == AckReceiptStatus.FAILED


@pytest.mark.asyncio
async def test_delivery_router_completes_inbound_997_without_route() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)

    outbound_trace = "11111111-1111-1111-1111-111111111003"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_ok",
            trace_id=outbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000321",
        )
    )

    inbound_trace = "22222222-2222-2222-2222-222222222003"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_997_nr",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type="997",
            sender_id="CHROBINSON_AS2",
            receiver_id="GREATLAKES_AS2",
            trading_partner_id=PARTNER_ID,
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_997_nr",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            payload=[{"AK1": {"AK101": "SM", "AK102": "321"}, "AK9": {"AK901": "A"}}],
        )
    )

    await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
        inbound_trace, idempotency_key="idem_997_noroute"
    )

    assert not any(
        e.get("event_type") == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
        for e in uow.outbox.events
    )
    saved_msg = await uow.edi_messages.get_edi_message(inbound_trace, tenant_id=TENANT_ID)
    saved_json = await uow.edi_jsons.get_edi_json(inbound_trace, tenant_id=TENANT_ID)
    assert saved_msg is not None and saved_msg.status == MessageStatus.SUCCESS
    assert saved_json is not None and saved_json.status == MessageStatus.SUCCESS

    pipeline_state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status=saved_msg.status.value,
        json_status=saved_json.status.value,
        gw_status=None,
    )
    assert pipeline_state.overall_status == TransactionOverallStatus.COMPLETED
    assert pipeline_state.delivery == TransactionStageState.COMPLETED
    receipt = await uow.ack_receipts.get_by_ack_trace_id(TENANT_ID, inbound_trace)
    assert receipt is not None
    assert receipt.trace_id == outbound_trace
    assert receipt.status == AckReceiptStatus.RECEIVED


@pytest.mark.asyncio
async def test_delivery_router_routes_inbound_997_when_explicit_route_exists() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)
    uow.repository.webhooks["wh_997"] = {
        "id": "wh_997",
        "tenant_id": TENANT_ID,
        "name": "ERP 997 Webhook",
        "url": "https://erp.example.com/acks",
        "active": True,
    }
    uow.repository.routes.append(
        {
            "id": "rt_997_in",
            "tenant_id": TENANT_ID,
            "direction": "INBOUND",
            "trading_partner_id": PARTNER_ID,
            "isa_sender_id": "CHROBINSON_AS2",
            "isa_receiver_id": "GREATLAKES_AS2",
            "transaction_type": "997",
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "webhook_id": "wh_997",
            "active": True,
        }
    )

    outbound_trace = "11111111-1111-1111-1111-111111111004"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_routed",
            trace_id=outbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000555",
        )
    )

    inbound_trace = "22222222-2222-2222-2222-222222222004"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_997_rt",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type="997",
            sender_id="CHROBINSON_AS2",
            receiver_id="GREATLAKES_AS2",
            trading_partner_id=PARTNER_ID,
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_997_rt",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            payload=[{"AK1": {"AK101": "SM", "AK102": "555"}, "AK9": {"AK901": "A"}}],
        )
    )

    await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
        inbound_trace, idempotency_key="idem_997_routed"
    )

    assert any(
        e.get("event_type") == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
        for e in uow.outbox.events
    )
    receipt = await uow.ack_receipts.get_by_ack_trace_id(TENANT_ID, inbound_trace)
    assert receipt is not None
    assert receipt.trace_id == outbound_trace


@pytest.mark.asyncio
async def test_reconcile_skips_failed_outbound_messages() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)

    failed_trace = "11111111-1111-1111-1111-111111111010"
    error_trace = "11111111-1111-1111-1111-111111111012"
    delivered_trace = "11111111-1111-1111-1111-111111111011"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_delivered",
            trace_id=delivered_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000777",
        )
    )
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_failed",
            trace_id=failed_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.FAILED,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000777",
        )
    )
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_error",
            trace_id=error_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.ERROR,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000777",
        )
    )

    inbound_trace = "22222222-2222-2222-2222-222222222010"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_997_skip",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_997_skip",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            payload=[{"AK1": {"AK101": "SM", "AK102": "777"}, "AK9": {"AK901": "A"}}],
        )
    )

    res = await ReconcileInboundFunctionalAckUseCase(_uow_factory(uow)).execute(
        ReconcileFunctionalAckCommand(tenant_id=TENANT_ID, inbound_trace_id=inbound_trace)
    )
    assert res.is_ok
    receipt = await uow.ack_receipts.get_by_ack_trace_id(TENANT_ID, inbound_trace)
    assert receipt is not None
    assert receipt.trace_id == delivered_trace


@pytest.mark.asyncio
async def test_reconcile_is_idempotent_on_duplicate_execution() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)

    delivered_trace = "11111111-1111-1111-1111-111111111013"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_out_dup",
            trace_id=delivered_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.DELIVERED,
            format_standard="X12",
            transaction_type="204",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000778",
        )
    )
    inbound_trace = "22222222-2222-2222-2222-222222222013"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_997_dup",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_997_dup",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="997",
            trading_partner_id=PARTNER_ID,
            payload=[{"AK1": {"AK101": "SM", "AK102": "778"}, "AK9": {"AK901": "A"}}],
        )
    )

    use_case = ReconcileInboundFunctionalAckUseCase(_uow_factory(uow))
    assert (
        await use_case.execute(
            ReconcileFunctionalAckCommand(tenant_id=TENANT_ID, inbound_trace_id=inbound_trace)
        )
    ).is_ok
    assert (
        await use_case.execute(
            ReconcileFunctionalAckCommand(tenant_id=TENANT_ID, inbound_trace_id=inbound_trace)
        )
    ).is_ok

    receipts = await uow.ack_receipts.get_by_trace_id(TENANT_ID, delivered_trace)
    assert len(receipts) == 1
    reconciled_events = [
        ev
        for ev in uow.traces.events
        if ev.trace_id == delivered_trace
        and ev.event_type == EdiTraceEventType.ACK_RECONCILED.value
    ]
    assert len(reconciled_events) == 1


@pytest.mark.asyncio
async def test_reconcile_execute_returns_err_when_inbound_trace_missing() -> None:
    uow = FakeDataPlaneUnitOfWork()
    res = await ReconcileInboundFunctionalAckUseCase(_uow_factory(uow)).execute(
        ReconcileFunctionalAckCommand(
            tenant_id=TENANT_ID,
            inbound_trace_id="99999999-9999-9999-9999-999999999999",
        )
    )
    assert res.is_err


@pytest.mark.asyncio
async def test_delivery_router_clears_error_fields_for_fa_functional_ack() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow)

    inbound_trace = "22222222-2222-2222-2222-222222222011"
    fa_edi = (
        "ISA*00*          *00*          *ZZ*CHROBINSON_AS2 *ZZ*GREATLAKES_AS2 "
        "*260101*1200*U*00401*000000012*0*P*>~"
        "GS*FA*CHROBINSON*GREATLAKES*20260101*1200*12*X*004010~"
        "ST*999*0001~AK1*HC*888~AK9*A*1*1*1~SE*4*0001~GE*1*12~IEA*1*000000012~"
    )
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_fa_stale",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            format_standard="X12",
            transaction_type=None,
            trading_partner_id=PARTNER_ID,
            error_code="STALE_ERR",
            status_message="stale failure",
            edi_data=fa_edi,
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="json_in_fa_stale",
            trace_id=inbound_trace,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.TRANSFORMED,
            standard="x12",
            transaction_type="999",
            trading_partner_id=PARTNER_ID,
            payload=[{"AK1": {"AK101": "HC", "AK102": "888"}, "AK9": {"AK901": "A"}}],
        )
    )

    await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
        inbound_trace, idempotency_key="idem_fa_clear"
    )

    saved_msg = await uow.edi_messages.get_edi_message(inbound_trace, tenant_id=TENANT_ID)
    assert saved_msg is not None
    assert saved_msg.status == MessageStatus.SUCCESS
    assert saved_msg.error_code is None
    assert saved_msg.status_message is None
    assert any(
        ev.trace_id == inbound_trace
        and ev.event_type == EdiTraceEventType.ACK_STORED_UNMATCHED.value
        for ev in uow.traces.events
    )
