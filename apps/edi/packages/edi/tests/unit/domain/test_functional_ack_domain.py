"""Pure Domain unit tests for X12 997 Functional Acknowledgment Policy and Entity."""

from __future__ import annotations

from seedwork.utils import generate_id

from edi.domain.constants import EdiIdPrefix
from edi.domain.exceptions import EdiErrorCode
from edi.domain.routing.enums import EdiDirection, FunctionalAckMode
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.transaction.ack_policy import (
    resolve_effective_functional_ack_mode,
    should_issue_x12_997,
)
from edi.domain.transaction.ack_receipt import AckReceipt, AckReceiptStatus, AckReceiptType
from edi.domain.transaction.x12_wire import parse_x12_wire_envelope


def test_policy_skips_when_mode_is_none() -> None:
    decision = should_issue_x12_997(
        ack_mode=FunctionalAckMode.NONE,
        standard="x12",
        transaction_types=["850"],
        transform_succeeded=True,
    )
    assert not decision.should_issue
    assert decision.skip_reason == "ack_mode_disabled"


def test_policy_on_accept_issues_when_transform_succeeds() -> None:
    ok_decision = should_issue_x12_997(
        ack_mode=FunctionalAckMode.ON_ACCEPT,
        standard="X12",
        transaction_types=["204"],
        transform_succeeded=True,
    )
    assert ok_decision.should_issue
    assert not ok_decision.is_rejection


def test_policy_on_accept_skips_when_transform_fails() -> None:
    fail_decision = should_issue_x12_997(
        ack_mode=FunctionalAckMode.ON_ACCEPT,
        standard="x12",
        transaction_types=["204"],
        transform_succeeded=False,
    )
    assert not fail_decision.should_issue
    assert fail_decision.skip_reason == "transform_failed_under_on_accept_policy"


def test_policy_always_issues_rejection_997_on_failure() -> None:
    decision = should_issue_x12_997(
        ack_mode=FunctionalAckMode.ALWAYS,
        standard="x12",
        transaction_types=["850"],
        transform_succeeded=False,
    )
    assert decision.should_issue
    assert decision.is_rejection


def test_policy_prevents_997_acknowledging_997_loops() -> None:
    by_txn = should_issue_x12_997(
        ack_mode=FunctionalAckMode.ALWAYS,
        standard="x12",
        transaction_types=["997"],
        transform_succeeded=True,
    )
    assert not by_txn.should_issue
    assert by_txn.skip_reason == "inbound_is_already_997"

    by_fa = should_issue_x12_997(
        ack_mode=FunctionalAckMode.ALWAYS,
        standard="x12",
        transaction_types=[],
        transform_succeeded=True,
        gs_functional_id="FA",
    )
    assert not by_fa.should_issue
    assert by_fa.skip_reason == "inbound_is_already_997"


def test_policy_skips_non_x12_standards_such_as_edifact() -> None:
    decision = should_issue_x12_997(
        ack_mode=FunctionalAckMode.ALWAYS,
        standard="edifact",
        transaction_types=["ORDERS"],
        transform_succeeded=True,
    )
    assert not decision.should_issue
    assert decision.skip_reason == "non_x12_standard"


def test_inbound_route_rejects_invalid_functional_ack_mode() -> None:
    res = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="PARTNER",
        isa_receiver_id="SOOPA",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
        functional_ack_mode="INVALID_MODE",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED


def test_inbound_route_updates_functional_ack_mode() -> None:
    created = InboundRoute.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        isa_sender_id="PARTNER",
        isa_receiver_id="SOOPA",
        webhook_id=generate_id(EdiIdPrefix.EDI_WEBHOOK),
    )
    assert created.is_ok
    route = created.unwrap()
    assert route.functional_ack_mode is None

    updated = route.update(functional_ack_mode=FunctionalAckMode.ON_ACCEPT)
    assert updated.is_ok
    assert route.functional_ack_mode == FunctionalAckMode.ON_ACCEPT

    reset = route.update(functional_ack_mode=None)
    assert reset.is_ok
    assert route.functional_ack_mode is None


def test_resolve_effective_functional_ack_mode_hierarchy() -> None:
    assert (
        resolve_effective_functional_ack_mode(
            route_mode=None, partner_mode=FunctionalAckMode.ON_ACCEPT
        )
        == FunctionalAckMode.ON_ACCEPT
    )
    assert (
        resolve_effective_functional_ack_mode(
            route_mode=FunctionalAckMode.NONE, partner_mode=FunctionalAckMode.ALWAYS
        )
        == FunctionalAckMode.NONE
    )
    assert (
        resolve_effective_functional_ack_mode(
            route_mode=FunctionalAckMode.ALWAYS, partner_mode=FunctionalAckMode.NONE
        )
        == FunctionalAckMode.ALWAYS
    )


def test_ack_receipt_lifecycle_transitions() -> None:
    receipt = AckReceipt.create_outbound_pending(
        tenant_id="ten_1",
        inbound_trace_id="trc_in",
        ack_trace_id="trc_ack",
        control_number="000000123",
        raw_content="ISA*...~",
    )
    assert receipt.type == AckReceiptType.X12_997
    assert receipt.direction == EdiDirection.OUTBOUND
    assert receipt.status == AckReceiptStatus.PENDING

    receipt.mark_sent()
    assert receipt.status == AckReceiptStatus.SENT

    receipt.mark_failed()
    assert receipt.status == AckReceiptStatus.FAILED


def test_ack_receipt_create_outbound_failed_has_no_ack_trace_id() -> None:
    failed = AckReceipt.create_outbound_failed(
        tenant_id="ten_1",
        inbound_trace_id="trc_in",
        raw_content="No return channel available",
    )
    assert failed.ack_trace_id is None
    assert failed.status == AckReceiptStatus.FAILED
    assert failed.control_number is None


def test_parse_x12_wire_envelope_extracts_structure() -> None:
    raw = (
        "ISA*00*          *00*          *ZZ*SENDER1        *01*RECEIVER2      "
        "*261201*1200*U*00401*000000101*0*P*>~\n"
        "GS*SM*GSEND*GRECV*20261201*1200*101*X*004010~\n"
        "ST*204*0001~\nSE*2*0001~\nGE*1*101~\nIEA*1*000000101~\n"
    )
    wire = parse_x12_wire_envelope(raw)
    assert wire.isa_sender_qualifier == "ZZ"
    assert wire.isa_sender_id == "SENDER1"
    assert wire.isa_receiver_qualifier == "01"
    assert wire.isa_receiver_id == "RECEIVER2"
    assert wire.gs_functional_id == "SM"
    assert wire.gs_sender_id == "GSEND"
    assert wire.gs_receiver_id == "GRECV"
    assert wire.segment_terminator == "~\n"
    assert wire.element_separator == "*"
    assert wire.subelement_separator == ">"
    assert wire.transaction_types == ("204",)
    assert len(wire.groups) == 1
    assert wire.groups[0].control_number == "101"
    assert len(wire.groups[0].transactions) == 1
    assert wire.groups[0].transactions[0].control_number == "0001"
