"""Pure X12 wire interchange header and GS/ST control-structure parser."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from edi.domain.routing.edi_envelope import DEFAULT_X12_VERSION
from edi.domain.routing.enums import X12SegmentTerminator

_SUPPORTED_X12_VERSIONS = frozenset({"004010", "005010"})
_ISA_PREFIX_VERSIONS: dict[str, str] = {
    "00401": "004010",
    "00501": "005010",
}


@dataclass(frozen=True, kw_only=True)
class X12TransactionRef:
    """Extracted X12 ST transaction set type and control number."""

    transaction_type: str
    control_number: str


@dataclass(frozen=True, kw_only=True)
class X12GroupRef:
    """Extracted X12 GS functional group headers and child transaction sets."""

    functional_id: str
    control_number: str
    version: str
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    transactions: tuple[X12TransactionRef, ...] = ()


@dataclass(frozen=True, kw_only=True)
class X12RawGroupHeader:
    """Lossless raw X12 GS header tuple without synthetic fallback defaults."""

    functional_id: str | None = None
    sender_id: str | None = None
    receiver_id: str | None = None
    control_number: str | None = None


@dataclass(frozen=True, kw_only=True)
class ParsedX12WireEnvelope:
    """Lossless X12 wire-header metadata and group/transaction control structure."""

    isa_control_number: str | None = None
    isa_sender_qualifier: str | None = None
    isa_sender_id: str | None = None
    isa_receiver_qualifier: str | None = None
    isa_receiver_id: str | None = None
    gs_functional_id: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    x12_version: str | None = None
    usage_indicator: str | None = None
    transaction_types: tuple[str, ...] = ()
    groups: tuple[X12GroupRef, ...] = ()
    raw_groups: tuple[X12RawGroupHeader, ...] = ()
    segment_terminator: str | None = None
    element_separator: str | None = None
    subelement_separator: str | None = None


def normalize_x12_version(raw_version: str | None) -> str:
    """Normalize 5-char ISA12 or 6-char GS08 X12 version identifiers."""
    cleaned = (raw_version or "").strip()
    if cleaned in _SUPPORTED_X12_VERSIONS:
        return cleaned
    if cleaned in _ISA_PREFIX_VERSIONS:
        return _ISA_PREFIX_VERSIONS[cleaned]
    if cleaned.startswith("00401"):
        return "004010"
    return DEFAULT_X12_VERSION


def detect_x12_wire_terminator(text: str) -> tuple[str, str]:
    """Detect segment split delimiter and canonical X12 terminator token from ISA106."""
    if len(text) < 106:
        return "~", X12SegmentTerminator.TILDE.value
    seg_char = text[105]
    if seg_char == "\n":
        return "\n", X12SegmentTerminator.NEWLINE.value
    if seg_char == "~":
        after = text[106:108]
        if after == "\r\n":
            return "~", X12SegmentTerminator.TILDE_CRLF.value
        if after.startswith("\n"):
            return "~", X12SegmentTerminator.TILDE_NEWLINE.value
        return "~", X12SegmentTerminator.TILDE.value
    return seg_char, X12SegmentTerminator.TILDE.value


def _part(parts: Sequence[str], index: int) -> str | None:
    if len(parts) > index:
        val = parts[index].strip()
        return val or None
    return None


def _decode_wire_text(raw_edi: str | bytes | None) -> str:
    if not raw_edi:
        return ""
    if isinstance(raw_edi, (bytes, bytearray)):
        return raw_edi.decode("ascii", errors="ignore").lstrip()
    return raw_edi.lstrip()


def _scan_wire_segments(
    segments: Sequence[str],
    elem_sep: str,
) -> tuple[
    list[str],
    list[str],
    tuple[X12GroupRef, ...],
    tuple[X12RawGroupHeader, ...],
    tuple[str, ...],
]:
    isa_parts: list[str] = []
    first_gs_parts: list[str] = []
    groups: list[X12GroupRef] = []
    raw_groups: list[X12RawGroupHeader] = []
    txn_types: list[str] = []
    current_gs: tuple[str, str | None, str | None, str, str] | None = None
    current_txns: list[X12TransactionRef] = []

    def _flush_group() -> None:
        nonlocal current_gs, current_txns
        if current_gs is None:
            return
        groups.append(
            X12GroupRef(
                functional_id=current_gs[0],
                gs_sender_id=current_gs[1],
                gs_receiver_id=current_gs[2],
                control_number=current_gs[3],
                version=current_gs[4],
                transactions=tuple(current_txns),
            )
        )
        current_gs = None
        current_txns = []

    for seg in segments:
        parts = seg.split(elem_sep)
        tag = parts[0].strip() if parts else ""
        if tag == "ISA" and not isa_parts:
            isa_parts = parts
        elif tag == "GS":
            _flush_group()
            if not first_gs_parts:
                first_gs_parts = parts
            raw_groups.append(
                X12RawGroupHeader(
                    functional_id=_part(parts, 1),
                    sender_id=_part(parts, 2),
                    receiver_id=_part(parts, 3),
                    control_number=_part(parts, 6),
                )
            )
            current_gs = (
                _part(parts, 1) or "PO",
                _part(parts, 2),
                _part(parts, 3),
                _part(parts, 6) or "1",
                _part(parts, 8) or DEFAULT_X12_VERSION,
            )
        elif tag == "ST":
            st01 = (_part(parts, 1) or "850").upper()
            txn_types.append(st01)
            if current_gs is not None:
                st02 = _part(parts, 2) or f"{len(current_txns) + 1:04d}"
                current_txns.append(X12TransactionRef(transaction_type=st01, control_number=st02))
        elif tag == "GE":
            _flush_group()

    _flush_group()
    return isa_parts, first_gs_parts, tuple(groups), tuple(raw_groups), tuple(txn_types)


def parse_x12_wire_envelope(raw_edi: str | bytes | None) -> ParsedX12WireEnvelope:
    """Scan raw ANSI X12 wire bytes/text for ISA/GS/ST headers and delimiters."""
    text = _decode_wire_text(raw_edi)
    if not text.startswith("ISA") or len(text) < 106:
        return ParsedX12WireEnvelope()

    elem_sep = text[3]
    sub_sep = text[104]
    split_sep, canonical_term = detect_x12_wire_terminator(text)
    segments = [s.strip("\r\n ") for s in text.split(split_sep) if s.strip("\r\n ")]
    isa_parts, first_gs_parts, groups, raw_groups, txn_types = _scan_wire_segments(
        segments, elem_sep
    )

    raw_ver = _part(first_gs_parts, 8) or _part(isa_parts, 12)
    return ParsedX12WireEnvelope(
        isa_control_number=_part(isa_parts, 13),
        isa_sender_qualifier=_part(isa_parts, 5),
        isa_sender_id=_part(isa_parts, 6),
        isa_receiver_qualifier=_part(isa_parts, 7),
        isa_receiver_id=_part(isa_parts, 8),
        gs_functional_id=_part(first_gs_parts, 1),
        gs_sender_id=_part(first_gs_parts, 2),
        gs_receiver_id=_part(first_gs_parts, 3),
        x12_version=normalize_x12_version(raw_ver),
        usage_indicator=_part(isa_parts, 15),
        transaction_types=txn_types,
        groups=groups,
        raw_groups=raw_groups,
        segment_terminator=canonical_term,
        element_separator=elem_sep,
        subelement_separator=sub_sep,
    )


__all__ = [
    "ParsedX12WireEnvelope",
    "X12GroupRef",
    "X12RawGroupHeader",
    "X12TransactionRef",
    "detect_x12_wire_terminator",
    "normalize_x12_version",
    "parse_x12_wire_envelope",
]
