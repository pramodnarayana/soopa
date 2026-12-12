"""Pure domain parser and outbound correlation matchers for inbound functional ACKs."""

from __future__ import annotations

from dataclasses import dataclass

from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.transaction.ack_receipt import AckReceiptStatus, AckReceiptType
from edi.domain.transaction.edifact_wire import parse_edifact_wire_envelope
from edi.domain.transaction.enums import EdiStandard, EdiTransactionType
from edi.domain.transaction.x12_wire import X12RawGroupHeader, parse_x12_wire_envelope

_X12_ACCEPTED_AK9_CODES: frozenset[str] = frozenset({"A", "E", "P"})
_EDIFACT_REJECTED_UCI_CODES: frozenset[str] = frozenset({"4"})

__all__ = [
    "InboundFunctionalAckGroup",
    "build_control_number_candidates",
    "control_numbers_match",
    "extract_all_x12_gs_headers",
    "extract_edi_control_numbers",
    "extract_inbound_functional_ack_groups",
    "extract_x12_gs_headers",
    "outbound_message_matches_ack",
]


@dataclass(frozen=True, kw_only=True)
class InboundFunctionalAckGroup:
    """Normalized functional acknowledgment decision parsed from an inbound 997/999/CONTRL payload."""

    ack_type: AckReceiptType
    functional_group_id: str | None = None
    group_control_number: str | None = None
    ack_status_code: str | None = None
    error_codes: tuple[str, ...] = ()
    accepted: bool = True

    @property
    def receipt_status(self) -> AckReceiptStatus:
        return AckReceiptStatus.RECEIVED if self.accepted else AckReceiptStatus.FAILED


def _clean_str(value: object) -> str | None:
    if isinstance(value, str) and not isinstance(value, bool):
        stripped = value.strip()
        return stripped if stripped else None
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _normalize_numeric_control(value: str | None) -> str | None:
    cleaned = _clean_str(value)
    if cleaned is None:
        return None
    if cleaned.isdigit():
        return cleaned.lstrip("0") or "0"
    return cleaned


def control_numbers_match(left: str | None, right: str | None) -> bool:
    """Compare EDI control numbers tolerating X12 ISA13 zero-padding vs GS06/AK102 strings."""
    clean_left = _clean_str(left)
    clean_right = _clean_str(right)
    if clean_left is None or clean_right is None:
        return False
    if clean_left == clean_right:
        return True
    return _normalize_numeric_control(clean_left) == _normalize_numeric_control(clean_right)


def build_control_number_candidates(control_number: str) -> tuple[str, ...]:
    """Return likely string representations (raw, unpadded, 9-digit padded) for DB lookup."""
    cleaned = _clean_str(control_number)
    if cleaned is None:
        return ()
    candidates = [cleaned]
    unpadded = _normalize_numeric_control(cleaned)
    if unpadded and unpadded not in candidates:
        candidates.append(unpadded)
    if cleaned.isdigit():
        padded_9 = cleaned.lstrip("0").zfill(9)
        if len(padded_9) == 9 and padded_9 not in candidates:
            candidates.append(padded_9)
    return tuple(candidates)


def extract_all_x12_gs_headers(raw_edi: str) -> tuple[X12RawGroupHeader, ...]:
    """Extract all X12 GS headers (GS01/GS02/GS03/GS06) from raw X12 wire text."""
    return parse_x12_wire_envelope(raw_edi).raw_groups


def extract_x12_gs_headers(raw_edi: str) -> tuple[str | None, str | None, str | None, str | None]:
    """Extract first (gs01_functional_id, gs02_sender, gs03_receiver, gs06_control_no) from X12."""
    raw_groups = extract_all_x12_gs_headers(raw_edi)
    if not raw_groups:
        return None, None, None, None
    first = raw_groups[0]
    return first.functional_id, first.sender_id, first.receiver_id, first.control_number


def extract_edi_control_numbers(raw_edi: str) -> tuple[str | None, str | None]:
    """Extract (interchange_control_no, functional_group_control_no) from X12 or EDIFACT wire bytes."""
    trimmed = raw_edi.lstrip()
    if trimmed.startswith("ISA"):
        x12_env = parse_x12_wire_envelope(trimmed)
        first_gs_ctrl = x12_env.raw_groups[0].control_number if x12_env.raw_groups else None
        return x12_env.isa_control_number, first_gs_ctrl

    if trimmed.startswith(("UNA", "UNB")):
        edifact_env = parse_edifact_wire_envelope(trimmed)
        return edifact_env.interchange_control_no, edifact_env.group_control_number

    return None, None


def outbound_message_matches_ack(
    msg_edi_data: str | None,
    msg_interchange_control_no: str | None,
    *,
    control_number: str,
    functional_group_id: str | None = None,
) -> bool:
    """Verify whether an outbound EdiMessage corresponds to an inbound 997/999/CONTRL control number."""
    if msg_edi_data:
        raw_groups = extract_all_x12_gs_headers(msg_edi_data)
        if raw_groups:
            target_group_id = functional_group_id.strip().upper() if functional_group_id else None
            for grp in raw_groups:
                if not control_numbers_match(grp.control_number, control_number):
                    continue
                if target_group_id is not None:
                    if grp.functional_id and grp.functional_id.upper() == target_group_id:
                        return True
                else:
                    return True
            return False

        interchange_no, group_no = extract_edi_control_numbers(msg_edi_data)
        matched_ctrl = group_no or interchange_no
        if matched_ctrl is not None:
            if not control_numbers_match(matched_ctrl, control_number):
                return False
            return functional_group_id is None

    return control_numbers_match(msg_interchange_control_no, control_number)


def _iter_dict_nodes(payload: JsonValue) -> list[JsonDict]:
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), (dict, list)) and "meta" in payload:
            return _iter_dict_nodes(payload["data"])
        return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _extract_x12_ack_from_node(
    node: JsonDict,
    *,
    ack_type: AckReceiptType = AckReceiptType.X12_997,
) -> InboundFunctionalAckGroup | None:
    ak1 = node.get("AK1")
    ak9 = node.get("AK9")
    if not isinstance(ak1, dict) and not isinstance(ak9, dict):
        return None

    ak1_dict = ak1 if isinstance(ak1, dict) else {}
    ak9_dict = ak9 if isinstance(ak9, dict) else {}

    group_id = _clean_str(ak1_dict.get("AK101"))
    ctrl_no = _clean_str(ak1_dict.get("AK102"))
    ack_code_raw = _clean_str(ak9_dict.get("AK901"))
    ack_code = ack_code_raw.upper() if ack_code_raw else None

    errors: list[str] = []
    for key in ("AK905", "AK906", "AK907", "AK908", "AK909"):
        err_val = _clean_str(ak9_dict.get(key))
        if err_val is not None:
            errors.append(err_val)

    accepted = True if ack_code is None else ack_code in _X12_ACCEPTED_AK9_CODES
    return InboundFunctionalAckGroup(
        ack_type=ack_type,
        functional_group_id=group_id,
        group_control_number=ctrl_no,
        ack_status_code=ack_code,
        error_codes=tuple(errors),
        accepted=accepted,
    )


def _build_contrl_group(segment: JsonDict, *, control_key: str) -> InboundFunctionalAckGroup:
    ctrl_no = _clean_str(segment.get(control_key))
    action_raw = _clean_str(segment.get("0083"))
    err_code = _clean_str(segment.get("0085"))
    accepted = action_raw not in _EDIFACT_REJECTED_UCI_CODES if action_raw else True
    return InboundFunctionalAckGroup(
        ack_type=AckReceiptType.CONTRL,
        functional_group_id=None,
        group_control_number=ctrl_no,
        ack_status_code=action_raw,
        error_codes=(err_code,) if err_code else (),
        accepted=accepted,
    )


def _extract_contrl_ack_from_node(node: JsonDict) -> list[InboundFunctionalAckGroup]:
    groups: list[InboundFunctionalAckGroup] = []
    ucf_raw = node.get("UCF")
    ucf_list: list[JsonDict] = []
    if isinstance(ucf_raw, dict):
        ucf_list = [ucf_raw]
    elif isinstance(ucf_raw, list):
        ucf_list = [item for item in ucf_raw if isinstance(item, dict)]

    for ucf_seg in ucf_list:
        groups.append(_build_contrl_group(ucf_seg, control_key="0048"))

    if not groups and isinstance(node.get("UCI"), dict):
        uci_dict = node["UCI"]
        if isinstance(uci_dict, dict):
            groups.append(_build_contrl_group(uci_dict, control_key="0020"))

    return groups


def extract_inbound_functional_ack_groups(
    payload: JsonValue,
    *,
    standard: str | None = None,
    transaction_type: str | None = None,
) -> tuple[InboundFunctionalAckGroup, ...]:
    """Extract functional ACK groups (AK1/AK9 or UCI/UCF) from parsed EdiJson payload."""
    results: list[InboundFunctionalAckGroup] = []
    norm_std = (standard or "").strip().lower()
    norm_tx = (transaction_type or "").strip()
    x12_ack_type = (
        AckReceiptType.X12_999
        if norm_tx == EdiTransactionType.X12_999.value
        else AckReceiptType.X12_997
    )

    for node in _iter_dict_nodes(payload):
        if norm_std == EdiStandard.EDIFACT.value or "UCI" in node or "UCF" in node:
            contrl_groups = _extract_contrl_ack_from_node(node)
            if contrl_groups:
                results.extend(contrl_groups)
                continue

        x12_group = _extract_x12_ack_from_node(node, ack_type=x12_ack_type)
        if x12_group is not None:
            results.append(x12_group)

    return tuple(results)
