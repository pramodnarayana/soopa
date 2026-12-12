"""Pure EDIFACT wire interchange header (UNA/UNB/UNG/UNH) parser."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class ParsedEdifactWireEnvelope:
    """Lossless EDIFACT wire-header metadata extracted from UNA/UNB/UNG/UNH segments."""

    sender_id: str | None = None
    receiver_id: str | None = None
    interchange_control_no: str | None = None
    group_control_number: str | None = None
    transaction_type: str | None = None
    syntax_identifier: str | None = None


def _decode_edifact_text(raw_edi: str | bytes | None) -> str:
    if not raw_edi:
        return ""
    if isinstance(raw_edi, (bytes, bytearray)):
        try:
            return raw_edi.decode("utf-8").lstrip()
        except UnicodeDecodeError:
            return raw_edi.decode("latin-1").lstrip()
    return raw_edi.lstrip()


def _clean_part(value: str | None) -> str | None:
    if not value:
        return None
    stripped = value.strip()
    return stripped or None


def _split_escaped(text: str, sep: str, rel_char: str) -> list[str]:
    return re.split(rf"(?<!{re.escape(rel_char)}){re.escape(sep)}", text)


def parse_edifact_wire_envelope(raw_edi: str | bytes | None) -> ParsedEdifactWireEnvelope:
    """Scan raw UN/EDIFACT wire bytes/text for UNB/UNG/UNH routing and control metadata."""
    trimmed = _decode_edifact_text(raw_edi)
    if not trimmed.startswith(("UNA", "UNB")):
        return ParsedEdifactWireEnvelope()

    comp_sep = ":"
    elem_sep = "+"
    rel_char = "?"
    seg_term = "'"
    body = trimmed
    if trimmed.startswith("UNA") and len(trimmed) >= 9:
        comp_sep = trimmed[3]
        elem_sep = trimmed[4]
        rel_char = trimmed[6]
        seg_term = trimmed[8]
        body = trimmed[9:].lstrip()

    if not body.startswith("UNB" + elem_sep):
        return ParsedEdifactWireEnvelope()

    segments = [
        s.strip("\r\n ") for s in _split_escaped(body, seg_term, rel_char) if s.strip("\r\n ")
    ]
    sender_id: str | None = None
    receiver_id: str | None = None
    interchange_control_no: str | None = None
    group_control_no: str | None = None
    transaction_type: str | None = None
    syntax_identifier: str | None = None

    for seg in segments:
        parts = _split_escaped(seg, elem_sep, rel_char)
        tag = parts[0].strip() if parts else ""
        if tag == "UNB" and interchange_control_no is None and sender_id is None:
            syntax_identifier = (
                _clean_part(_split_escaped(parts[1], comp_sep, rel_char)[0])
                if len(parts) > 1
                else None
            )
            sender_id = (
                _clean_part(_split_escaped(parts[2], comp_sep, rel_char)[0])
                if len(parts) > 2
                else None
            )
            receiver_id = (
                _clean_part(_split_escaped(parts[3], comp_sep, rel_char)[0])
                if len(parts) > 3
                else None
            )
            interchange_control_no = (
                _clean_part(_split_escaped(parts[5], comp_sep, rel_char)[0])
                if len(parts) > 5
                else None
            )
        elif tag == "UNG" and group_control_no is None:
            group_control_no = _clean_part(parts[5]) if len(parts) > 5 else None
        elif tag == "UNH" and transaction_type is None:
            msg_id_part = parts[2] if len(parts) > 2 else ""
            raw_tx = _split_escaped(msg_id_part, comp_sep, rel_char)[0] if msg_id_part else None
            cleaned_tx = _clean_part(raw_tx)
            transaction_type = cleaned_tx.upper() if cleaned_tx else None

    return ParsedEdifactWireEnvelope(
        sender_id=sender_id,
        receiver_id=receiver_id,
        interchange_control_no=interchange_control_no,
        group_control_number=group_control_no,
        transaction_type=transaction_type,
        syntax_identifier=syntax_identifier,
    )


__all__ = ["ParsedEdifactWireEnvelope", "parse_edifact_wire_envelope"]
