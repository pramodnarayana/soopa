"""Unit tests for IssueFunctionalAckUseCase & PipelineLifecycleUseCase Auto-997 wiring."""

from __future__ import annotations

import contextlib
import typing

import pytest
from seedwork.utils import generate_id

from edi.adapters.outbound.transformer.x12_functional_ack_adapter import X12FunctionalAckAdapter
from edi.application.use_cases.pipeline.issue_functional_ack_use_case import (
    FunctionalAckDataPlaneUoWPort,
    IssueFunctionalAckCommand,
    IssueFunctionalAckUseCase,
    functional_ack_command_from_transform_event,
)
from edi.application.use_cases.pipeline.pipeline_lifecycle_use_case import PipelineLifecycleUseCase
from edi.domain.constants import EdiIdPrefix
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.enums import (
    EdiConnectionType,
    EdiDirection,
    FunctionalAckMode,
    ProcessingMode,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.transaction.ack_receipt import AckReceiptStatus, AckReceiptType
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork, FakeOutboxPublisher

pytestmark = pytest.mark.asyncio

_SAMPLE_990 = (
    b"ISA*00*          *00*          *ZZ*PARTNER123     *ZZ*SOOPA456       *261201*1200*U*00401*000000101*0*P*>~\n"
    b"GS*GF*PARTNER123*SOOPA456*20261201*1200*101*X*004010~\n"
    b"ST*990*0001~\nB1*SCAC*12345*20261201*A~\nSE*3*0001~\nGE*1*101~\nIEA*1*000000101~\n"
)


def _uow_factory(
    uow: FakeDataPlaneUnitOfWork,
) -> typing.Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]]:
    casted = typing.cast(DataPlaneUnitOfWorkPort, uow)

    @contextlib.asynccontextmanager
    async def _factory():
        yield casted

    return _factory


def _ack_uow_factory(
    uow: FakeDataPlaneUnitOfWork,
) -> typing.Callable[[], contextlib.AbstractAsyncContextManager[FunctionalAckDataPlaneUoWPort]]:
    casted = typing.cast(FunctionalAckDataPlaneUoWPort, uow)

    @contextlib.asynccontextmanager
    async def _factory():
        yield casted

    return _factory


async def _seed_inbound_route_and_message(
    uow: FakeDataPlaneUnitOfWork,
    *,
    tenant_id: str,
    partner_id: str,
    trace_id: str,
    ack_mode: FunctionalAckMode | None = None,
    partner_ack_mode: FunctionalAckMode = FunctionalAckMode.NONE,
    raw_edi: bytes = _SAMPLE_990,
    txn_type: str = "990",
    as2_connection_id: str | None = "as2c_inbound",
    seed_route: bool = True,
    content_match_rule: dict[str, str] | None = None,
) -> InboundRoute | None:
    partner_res = TradingPartner.create(
        id=partner_id,
        tenant_id=tenant_id,
        name="Test Partner",
        functional_ack_mode=partner_ack_mode,
    )
    assert partner_res.is_ok
    await uow.trading_partners.save(partner_res.unwrap())

    route: InboundRoute | None = None
    if seed_route:
        route_res = InboundRoute.create(
            tenant_id=tenant_id,
            trading_partner_id=partner_id,
            isa_sender_id="PARTNER123",
            isa_receiver_id="SOOPA456",
            transaction_type=txn_type,
            content_match_rule=content_match_rule,
            processing_mode=ProcessingMode.TRANSFORM,
            webhook_id="wh_1",
            functional_ack_mode=ack_mode,
            active=True,
        )
        assert route_res.is_ok
        route = route_res.unwrap()
        await uow.inbound_routes.save(route)

    msg = EdiMessage.create_inbound(
        id=generate_id(EdiIdPrefix.EDI_MESSAGE),
        trace_id=trace_id,
        tenant_id=tenant_id,
        edi_data=raw_edi.decode("utf-8"),
        status=MessageStatus.TRANSFORMED.value,
        trading_partner_id=partner_id,
        sender_id="PARTNER123",
        receiver_id="SOOPA456",
        connection_type=EdiConnectionType.AS2.value,
    )
    msg.format_standard = "x12"
    msg.transaction_type = txn_type
    msg.as2_connection_id = as2_connection_id
    await uow.edi_messages.save(msg)
    return route


async def test_issue_997_via_as2_fallback_swaps_interchange_headers() -> None:
    uow = FakeDataPlaneUnitOfWork()
    publisher = FakeOutboxPublisher()
    tenant_id = "ten_1"
    partner_id = "tp_1"
    inbound_trace = "trc_inbound_990"

    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id=partner_id,
        trace_id=inbound_trace,
        ack_mode=FunctionalAckMode.ON_ACCEPT,
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
        publisher=publisher,
    )
    outcome = await use_case.execute(
        IssueFunctionalAckCommand(
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace,
            transform_succeeded=True,
            transaction_types=("990",),
        )
    )

    assert outcome.issued is True
    assert outcome.ack_trace_id is not None

    ack_msg = await uow.edi_messages.get_edi_message(outcome.ack_trace_id, tenant_id=tenant_id)
    assert ack_msg is not None
    assert ack_msg.direction == EdiDirection.OUTBOUND
    assert ack_msg.parent_trace_id == inbound_trace
    assert ack_msg.original_trace_id == inbound_trace
    assert ack_msg.transaction_type == "997"
    assert ack_msg.sender_id == "SOOPA456"
    assert ack_msg.receiver_id == "PARTNER123"
    assert ack_msg.edi_data is not None
    assert "AK1*GF*101~\n" in ack_msg.edi_data
    assert "AK2*990*0001~\n" in ack_msg.edi_data
    assert "AK5*A~\n" in ack_msg.edi_data
    assert "AK9*A*1*1*1~\n" in ack_msg.edi_data

    receipts = await uow.ack_receipts.get_by_trace_id(tenant_id, inbound_trace)
    assert len(receipts) == 1
    assert receipts[0].status == AckReceiptStatus.PENDING
    assert receipts[0].type == AckReceiptType.X12_997
    assert receipts[0].ack_trace_id == outcome.ack_trace_id

    deliver_events = [
        ev
        for ev in publisher.published_events
        if ev.event_type == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    ]
    assert len(deliver_events) == 1
    assert deliver_events[0].payload["trace_id"] == outcome.ack_trace_id
    assert deliver_events[0].payload["partner_id"] == "as2c_inbound"
    assert deliver_events[0].payload["strategy_type"] == "as2_connection_id"


async def test_issue_997_always_mode_emits_rejected_ack_when_transform_fails() -> None:
    uow = FakeDataPlaneUnitOfWork()
    tenant_id = "ten_1"
    inbound_trace = "trc_failed_850"
    malformed_edi = (
        b"ISA*00*          *00*          *ZZ*PARTNER123     *ZZ*SOOPA456       *261201*1200*U*00501*000000202*0*P*>~"
        b"GS*PO*PARTNER123*SOOPA456*20261201*1200*202*X*005010~"
        b"ST*850*0007~BAD*SEG~SE*3*0007~GE*1*202~IEA*1*000000202~"
    )
    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id="tp_1",
        trace_id=inbound_trace,
        ack_mode=FunctionalAckMode.ALWAYS,
        raw_edi=malformed_edi,
        txn_type="850",
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
    )
    outcome = await use_case.execute(
        IssueFunctionalAckCommand(
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace,
            transform_succeeded=False,
            failure_reason="Invalid segment BAD",
        )
    )

    assert outcome.issued is True
    assert outcome.ack_trace_id is not None
    ack_msg = await uow.edi_messages.get_edi_message(outcome.ack_trace_id, tenant_id=tenant_id)
    assert ack_msg is not None and ack_msg.edi_data is not None
    assert "AK1*PO*202~" in ack_msg.edi_data
    assert "AK5*R~" in ack_msg.edi_data
    assert "AK9*R*1*1*0~" in ack_msg.edi_data


async def test_issue_997_via_explicit_sftp_outbound_route_envelope() -> None:
    uow = FakeDataPlaneUnitOfWork()
    publisher = FakeOutboxPublisher()
    tenant_id = "ten_1"
    partner_id = "tp_1"

    env_res = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=partner_id,
        name="LF Return Envelope",
        standard="X12",
        version="004010",
        interchange_sender_id="CUSTOM_SOOPA",
        interchange_receiver_id="CUSTOM_PARTNER",
        gs_sender_id="CUSTOM_SOOPA",
        gs_receiver_id="CUSTOM_PARTNER",
        segment_terminator="\n",
    )
    assert env_res.is_ok
    env = env_res.unwrap()
    await uow.edi_envelopes.save(env)

    outbound_res = OutboundRoute.create(
        tenant_id=tenant_id,
        trading_partner_id=partner_id,
        name="997 via SFTP",
        transaction_type="997",
        edi_envelope_id=env.id,
        sftp_connection_id="sftpc_return_997",
        active=True,
    )
    assert outbound_res.is_ok
    await uow.outbound_routes.save(outbound_res.unwrap())

    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id=partner_id,
        trace_id="trc_inb_sftp",
        ack_mode=FunctionalAckMode.ON_ACCEPT,
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
        publisher=publisher,
    )
    outcome = await use_case.execute(
        IssueFunctionalAckCommand(
            tenant_id=tenant_id,
            inbound_trace_id="trc_inb_sftp",
            transform_succeeded=True,
        )
    )

    assert outcome.issued is True
    assert outcome.ack_trace_id is not None
    ack_msg = await uow.edi_messages.get_edi_message(outcome.ack_trace_id, tenant_id=tenant_id)
    assert ack_msg is not None and ack_msg.edi_data is not None
    assert "~" not in ack_msg.edi_data
    assert "\nGS*FA*CUSTOM_SOOPA*CUSTOM_PARTNER*" in ack_msg.edi_data

    deliver_ev = next(
        ev
        for ev in publisher.published_events
        if ev.event_type == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    )
    assert deliver_ev.payload["partner_id"] == "sftpc_return_997"
    assert deliver_ev.payload["strategy_type"] == "sftp_connection_id"


async def test_pipeline_lifecycle_updates_ack_receipt_status_on_delivery_completion() -> None:
    uow = FakeDataPlaneUnitOfWork()
    publisher = FakeOutboxPublisher()
    tenant_id = "ten_1"
    inbound_trace = "trc_inbound_full"

    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id="tp_1",
        trace_id=inbound_trace,
        ack_mode=FunctionalAckMode.ON_ACCEPT,
    )

    lifecycle = PipelineLifecycleUseCase(
        _uow_factory(uow),
        publisher=publisher,
    )
    transform_payload: dict[str, object] = {
        "trace_id": inbound_trace,
        "direction": EdiDirection.INBOUND.value,
        "transaction_type": "990",
    }
    await lifecycle.handle_transform_successful(tenant_id, "idem_t1", transform_payload)

    # Simulate crash-recovery retry: replay same idempotency_key after commit before 997 runs
    await lifecycle.handle_transform_successful(tenant_id, "idem_t1", transform_payload)
    assert [ev["event_type"] for ev in uow.outbox.events] == [
        PipelineEventType.DELIVERY_REQUESTED.value
    ]

    ack_cmd = functional_ack_command_from_transform_event(
        tenant_id=tenant_id,
        trace_id=inbound_trace,
        payload=transform_payload,
        transform_succeeded=True,
    )
    assert ack_cmd is not None
    await IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
        publisher=publisher,
    ).execute(ack_cmd)

    assert (
        functional_ack_command_from_transform_event(
            tenant_id=tenant_id,
            trace_id="trc_outbound",
            payload={"direction": EdiDirection.OUTBOUND.value},
            transform_succeeded=True,
        )
        is None
    )

    receipts = await uow.ack_receipts.get_by_trace_id(tenant_id, inbound_trace)
    assert len(receipts) == 1
    ack_trace_id = receipts[0].ack_trace_id
    assert ack_trace_id is not None
    assert receipts[0].status == AckReceiptStatus.PENDING

    await lifecycle.handle_delivery_successful(
        tenant_id,
        "idem_d1",
        {"trace_id": ack_trace_id, "direction": EdiDirection.OUTBOUND.value},
    )
    updated_receipts = await uow.ack_receipts.get_by_trace_id(tenant_id, inbound_trace)
    assert updated_receipts[0].status == AckReceiptStatus.SENT


async def test_issue_997_inherits_trading_partner_default_when_route_mode_is_none() -> None:
    uow = FakeDataPlaneUnitOfWork()
    publisher = FakeOutboxPublisher()
    tenant_id = "ten_1"
    inbound_trace = "trc_inherit_tp"

    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id="tp_inherit",
        trace_id=inbound_trace,
        ack_mode=None,
        partner_ack_mode=FunctionalAckMode.ON_ACCEPT,
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
        publisher=publisher,
    )
    outcome = await use_case.execute(
        IssueFunctionalAckCommand(
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace,
            transform_succeeded=True,
            transaction_types=("990",),
        )
    )
    assert outcome.issued is True
    assert outcome.ack_trace_id is not None


async def test_issue_997_route_override_none_suppresses_partner_always_policy() -> None:
    uow = FakeDataPlaneUnitOfWork()
    tenant_id = "ten_1"
    inbound_trace = "trc_route_suppress"

    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id="tp_always",
        trace_id=inbound_trace,
        ack_mode=FunctionalAckMode.NONE,
        partner_ack_mode=FunctionalAckMode.ALWAYS,
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
    )
    outcome = await use_case.execute(
        IssueFunctionalAckCommand(
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace,
            transform_succeeded=True,
            transaction_types=("990",),
        )
    )
    assert outcome.issued is False
    assert outcome.skip_reason == "ack_mode_disabled"


async def test_issue_997_falls_back_to_partner_always_when_route_unresolved_on_parse_error() -> (
    None
):
    uow = FakeDataPlaneUnitOfWork()
    tenant_id = "ten_1"
    inbound_trace = "trc_preparse_fail"
    malformed_204 = (
        b"ISA*00*          *00*          *ZZ*PARTNER123     *ZZ*SOOPA456       *261201*1200*U*00401*000000303*0*P*>~"
        b"GS*SM*PARTNER123*SOOPA456*20261201*1200*303*X*004010~"
        b"ST*204*0001~BAD*SEG~SE*3*0001~GE*1*303~IEA*1*000000303~"
    )
    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id="tp_ambiguous",
        trace_id=inbound_trace,
        ack_mode=None,
        partner_ack_mode=FunctionalAckMode.ALWAYS,
        raw_edi=malformed_204,
        txn_type="204",
        seed_route=False,
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
    )
    outcome = await use_case.execute(
        IssueFunctionalAckCommand(
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace,
            transform_succeeded=False,
            failure_reason="Invalid segment BAD",
        )
    )
    assert outcome.issued is True
    assert outcome.ack_trace_id is not None
    ack_msg = await uow.edi_messages.get_edi_message(outcome.ack_trace_id, tenant_id=tenant_id)
    assert ack_msg is not None and ack_msg.edi_data is not None
    assert "AK1*SM*303~" in ack_msg.edi_data
    assert "AK9*R*1*1*0~" in ack_msg.edi_data


async def test_issue_997_deduplicates_duplicate_redelivery_atomically() -> None:
    uow = FakeDataPlaneUnitOfWork()
    publisher = FakeOutboxPublisher()
    tenant_id = "ten_1"
    inbound_trace = "trc_dedup_990"

    await _seed_inbound_route_and_message(
        uow,
        tenant_id=tenant_id,
        partner_id="tp_1",
        trace_id=inbound_trace,
        ack_mode=FunctionalAckMode.ON_ACCEPT,
    )

    use_case = IssueFunctionalAckUseCase(
        _ack_uow_factory(uow),
        ack_generator=X12FunctionalAckAdapter(),
        publisher=publisher,
    )
    cmd = IssueFunctionalAckCommand(
        tenant_id=tenant_id,
        inbound_trace_id=inbound_trace,
        transform_succeeded=True,
        transaction_types=("990",),
    )

    first = await use_case.execute(cmd)
    second = await use_case.execute(cmd)

    assert first.issued is True
    assert second.issued is False
    assert second.skip_reason == "ack_already_issued"
    assert len(await uow.ack_receipts.get_by_trace_id(tenant_id, inbound_trace)) == 1
    assert len(publisher.published_events) == 1
