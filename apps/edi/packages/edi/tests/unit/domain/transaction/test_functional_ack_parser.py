"""Pure unit tests for functional acknowledgment detection and control-number correlation."""

from __future__ import annotations

from seedwork.domain.types import JsonValue

from edi.domain.enums import EdiTraceEventType
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.ack_policy import is_functional_acknowledgment
from edi.domain.transaction.ack_receipt import AckReceiptStatus, AckReceiptType
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.functional_ack_parser import (
    build_control_number_candidates,
    control_numbers_match,
    extract_edi_control_numbers,
    extract_inbound_functional_ack_groups,
    outbound_message_matches_ack,
)


def test_is_functional_acknowledgment_matches_standard_ack_types() -> None:
    assert is_functional_acknowledgment("997")
    assert is_functional_acknowledgment("999")
    assert is_functional_acknowledgment("CONTRL")
    assert is_functional_acknowledgment("204", gs_functional_id="FA")
    assert not is_functional_acknowledgment("204", gs_functional_id="SM")
    assert not is_functional_acknowledgment("850")


def test_extract_edi_control_numbers_reads_x12_isa13_and_gs06() -> None:
    x12 = (
        "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
        "*260101*1200*U*00401*081065060*0*P*>~"
        "GS*SM*SENDER*RECEIVER*20260101*1200*81065060*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*81065060~IEA*1*081065060~"
    )
    isa13, gs06 = extract_edi_control_numbers(x12)
    assert isa13 == "081065060"
    assert gs06 == "81065060"


def test_extract_edi_control_numbers_reads_edifact_unb_reference() -> None:
    edifact = (
        "UNA:+.? 'UNB+UNOA:2+SEND+RECV+260101:1200+CTRL7788'UNH+1+CONTRL:D:96A:UN'UNZ+1+CTRL7788'"
    )
    interchange_ref, group_ref = extract_edi_control_numbers(edifact)
    assert interchange_ref == "CTRL7788"
    assert group_ref is None


def test_control_numbers_match_ignores_x12_zero_padding() -> None:
    assert control_numbers_match("000000101", "101")
    assert control_numbers_match("081065060", "81065060")
    assert not control_numbers_match("101", "102")
    assert "000000101" in build_control_number_candidates("101")


def test_extract_inbound_functional_ack_groups_parses_accepted_x12_997() -> None:
    payload: JsonValue = [
        {
            "AK1": {"AK101": "SM", "AK102": "81065060"},
            "AK9": {"AK901": "A", "AK902": "1", "AK903": "1", "AK904": "1"},
        }
    ]
    groups = extract_inbound_functional_ack_groups(payload, standard="x12")
    assert len(groups) == 1
    assert groups[0].ack_type == AckReceiptType.X12_997
    assert groups[0].functional_group_id == "SM"
    assert groups[0].group_control_number == "81065060"
    assert groups[0].accepted is True
    assert groups[0].receipt_status == AckReceiptStatus.RECEIVED


def test_extract_inbound_functional_ack_groups_parses_rejected_x12_997() -> None:
    payload: JsonValue = {
        "meta": {"transaction_type": "997"},
        "data": {
            "AK1": {"AK101": "PO", "AK102": "42"},
            "AK9": {"AK901": "R", "AK902": "1", "AK903": "1", "AK904": "0", "AK905": "5"},
        },
    }
    groups = extract_inbound_functional_ack_groups(payload, standard="x12")
    assert len(groups) == 1
    assert groups[0].accepted is False
    assert groups[0].receipt_status == AckReceiptStatus.FAILED
    assert groups[0].error_codes == ("5",)


def test_extract_inbound_functional_ack_groups_parses_edifact_contrl() -> None:
    payload: JsonValue = [
        {
            "UCI": {"0020": "REF99", "0083": "4", "0085": "12"},
        }
    ]
    groups = extract_inbound_functional_ack_groups(payload, standard="edifact")
    assert len(groups) == 1
    assert groups[0].ack_type == AckReceiptType.CONTRL
    assert groups[0].group_control_number == "REF99"
    assert groups[0].accepted is False
    assert groups[0].receipt_status == AckReceiptStatus.FAILED
    assert groups[0].error_codes == ("12",)


def test_outbound_message_matches_ack_correlates_padded_gs06_with_functional_id() -> None:
    raw_204 = (
        "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
        "*260101*1200*U*00401*081065060*0*P*>~"
        "GS*SM*SENDER*RECEIVER*20260101*1200*081065060*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*081065060~IEA*1*081065060~"
    )
    assert outbound_message_matches_ack(
        raw_204,
        "081065060",
        control_number="81065060",
        functional_group_id="SM",
    )
    assert not outbound_message_matches_ack(
        raw_204,
        "081065060",
        control_number="81065060",
        functional_group_id="PO",
    )


def test_edi_message_mark_inbound_ack_completed_records_reconciled_event() -> None:
    msg = EdiMessage(
        id="msg_ack_1",
        trace_id="11111111-1111-1111-1111-111111111199",
        tenant_id="ten_1",
        direction=EdiDirection.INBOUND,
        status=MessageStatus.TRANSFORMED,
        error_code="STALE_ERR",
        status_message="old",
    )
    msg.mark_inbound_ack_completed(
        outbound_trace_id="22222222-2222-2222-2222-222222222299",
        control_number="81065060",
    )
    assert msg.status == MessageStatus.SUCCESS
    assert msg.error_code is None
    assert msg.status_message is None
    assert msg.trace_events[-1].event_type == EdiTraceEventType.ACK_RECONCILED


def test_edi_message_record_outbound_ack_reconciled_appends_trace_event() -> None:
    msg = EdiMessage(
        id="msg_out_1",
        trace_id="22222222-2222-2222-2222-222222222299",
        tenant_id="ten_1",
        direction=EdiDirection.OUTBOUND,
        status=MessageStatus.DELIVERED,
    )
    msg.record_outbound_ack_reconciled(
        ack_trace_id="11111111-1111-1111-1111-111111111199",
        control_number="81065060",
        ack_status="A",
    )
    assert msg.trace_events[-1].event_type == EdiTraceEventType.ACK_RECONCILED


def test_outbound_message_matches_ack_rejects_mismatched_gs06_despite_isa13_match() -> None:
    raw_204 = (
        "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
        "*260101*1200*U*00401*000000001*0*P*>~"
        "GS*SM*SENDER*RECEIVER*20260101*1200*999*X*004010~"
        "ST*204*0001~SE*2*0001~GE*1*999~IEA*1*000000001~"
    )
    assert not outbound_message_matches_ack(
        raw_204,
        "000000001",
        control_number="1",
        functional_group_id="PO",
    )


def test_outbound_message_matches_ack_supports_edifact_fallback_without_column() -> None:
    raw_edifact = (
        "UNA:+.? 'UNB+UNOA:2+SEND+RECV+260101:1200+CTRL7788'UNH+1+ORDERS:D:96A:UN'UNZ+1+CTRL7788'"
    )
    assert outbound_message_matches_ack(
        raw_edifact,
        None,
        control_number="CTRL7788",
        functional_group_id=None,
    )


def test_extract_inbound_functional_ack_groups_preserves_999_ack_type() -> None:
    payload: JsonValue = [
        {
            "AK1": {"AK101": "HC", "AK102": "77"},
            "AK9": {"AK901": "A"},
        }
    ]
    groups = extract_inbound_functional_ack_groups(payload, standard="x12", transaction_type="999")
    assert len(groups) == 1
    assert groups[0].ack_type == AckReceiptType.X12_999


def test_outbound_message_matches_ack_correlates_second_gs_group_in_multi_group_interchange() -> (
    None
):
    multi_group_x12 = (
        "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
        "*260101*1200*U*00401*000000001*0*P*>~"
        "GS*PO*SENDER*RECEIVER*20260101*1200*101*X*004010~"
        "ST*850*0001~SE*2*0001~GE*1*101~"
        "GS*IN*SENDER*RECEIVER*20260101*1200*81065060*X*004010~"
        "ST*810*0002~SE*2*0002~GE*1*81065060~"
        "IEA*2*000000001~"
    )
    assert outbound_message_matches_ack(
        multi_group_x12,
        "000000001",
        control_number="81065060",
        functional_group_id="IN",
    )
    assert not outbound_message_matches_ack(
        multi_group_x12,
        "000000001",
        control_number="81065060",
        functional_group_id="SM",
    )


def test_extract_inbound_functional_ack_groups_parses_repeating_ucf_list() -> None:
    payload: JsonValue = [
        {
            "UCI": {"0020": "IC1", "0083": "7"},
            "UCF": [
                {"0048": "GRP1", "0083": "7"},
                {"0048": "GRP2", "0083": "4", "0085": "13"},
            ],
        }
    ]
    groups = extract_inbound_functional_ack_groups(payload, standard="edifact")
    assert len(groups) == 2
    assert groups[0].group_control_number == "GRP1"
    assert groups[0].accepted is True
    assert groups[1].group_control_number == "GRP2"
    assert groups[1].accepted is False
    assert groups[1].error_codes == ("13",)


def test_edi_message_mark_inbound_ack_completed_records_unmatched_when_not_reconciled() -> None:
    msg = EdiMessage(
        id="msg_ack_unmatched",
        trace_id="11111111-1111-1111-1111-111111111198",
        tenant_id="ten_1",
        direction=EdiDirection.INBOUND,
        status=MessageStatus.TRANSFORMED,
    )
    msg.mark_inbound_ack_completed(reconciled=False)
    assert msg.status == MessageStatus.SUCCESS
    assert msg.trace_events[-1].event_type == EdiTraceEventType.ACK_STORED_UNMATCHED
