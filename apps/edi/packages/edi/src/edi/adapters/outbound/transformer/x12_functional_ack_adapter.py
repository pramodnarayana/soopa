"""Bots-backed X12 997 Functional Acknowledgment Generator Adapter."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from seedwork.domain.types import JsonDict, JsonValue

from edi.adapters.outbound.transformer.domain.envelope.x12 import X12EnvelopeBuilder
from edi.adapters.outbound.transformer.domain.exceptions import TransformationError
from edi.adapters.outbound.transformer.infrastructure.adapters.bots_adapter import BotsEDIAdapter
from edi.domain.transaction.enums import EdiStandard, EdiTransactionType
from edi.domain.transaction.x12_wire import (
    X12GroupRef,
    X12TransactionRef,
    parse_x12_wire_envelope,
)
from edi.domain.types import AstNode
from edi.ports.outbound.functional_ack_generator_port import (
    FunctionalAckGeneratorPort,
    FunctionalAckRequest,
    GeneratedFunctionalAck,
)

_DEFAULT_X12_VERSION = "005010"
_ACK_ACCEPTED = "A"
_ACK_REJECTED = "R"


def _extract_groups_from_ast(ast_dict: JsonDict) -> list[X12GroupRef]:
    groups: list[X12GroupRef] = []
    isa_list = ast_dict.get("interchange_ISA")
    if not isinstance(isa_list, list):
        return groups

    for isa_node in isa_list:
        if not isinstance(isa_node, dict):
            continue
        gs_list = isa_node.get("group_GS")
        if not isinstance(gs_list, list):
            continue
        for gs_node in gs_list:
            if not isinstance(gs_node, dict):
                continue
            gs_rec = gs_node.get("GS")
            if not isinstance(gs_rec, dict):
                continue
            gs01 = str(gs_rec.get("GS01") or "PO").strip()
            gs06 = str(gs_rec.get("GS06") or "1").strip()
            gs08 = str(gs_rec.get("GS08") or _DEFAULT_X12_VERSION).strip()

            txns: list[X12TransactionRef] = []
            st_list = gs_node.get("transaction_ST")
            if isinstance(st_list, list):
                for idx, st_node in enumerate(st_list, start=1):
                    if not isinstance(st_node, dict):
                        continue
                    st_rec = st_node.get("ST")
                    if not isinstance(st_rec, dict):
                        continue
                    txns.append(
                        X12TransactionRef(
                            transaction_type=str(st_rec.get("ST01") or "850").strip(),
                            control_number=str(st_rec.get("ST02") or f"{idx:04d}").strip(),
                        )
                    )
            groups.append(
                X12GroupRef(
                    functional_id=gs01,
                    control_number=gs06,
                    version=gs08,
                    transactions=tuple(txns),
                )
            )
    return groups


def _build_997_txn_body(group: X12GroupRef, ack_code: str) -> AstNode:
    st_count = len(group.transactions) if group.transactions else 1
    accepted_count = str(st_count) if ack_code == _ACK_ACCEPTED else "0"

    ak2_loops: list[JsonValue] = [
        {
            "AK2": {
                "AK201": txn.transaction_type,
                "AK202": txn.control_number,
            },
            "AK5": {
                "AK501": ack_code,
            },
        }
        for txn in group.transactions
    ]

    payload: JsonDict = {
        "AK1": {
            "AK101": group.functional_id,
            "AK102": group.control_number,
        },
    }
    if ak2_loops:
        payload["loop_AK2"] = ak2_loops
    payload["AK9"] = {
        "AK901": ack_code,
        "AK902": str(st_count),
        "AK903": str(st_count),
        "AK904": accepted_count,
    }
    return payload


def _extract_isa_control_number(ast_dict: AstNode) -> str:
    isa_list = ast_dict.get("interchange_ISA")
    if isinstance(isa_list, list) and isa_list:
        first_isa = isa_list[0]
        if isinstance(first_isa, dict):
            isa_seg = first_isa.get("ISA")
            if isinstance(isa_seg, dict) and isa_seg.get("ISA13"):
                return str(isa_seg["ISA13"])
    return "000000001"


class X12FunctionalAckAdapter(FunctionalAckGeneratorPort):
    """Generates enveloped X12 997 EDI payloads using Bots parser + X12EnvelopeBuilder."""

    def __init__(self, bots_adapter: BotsEDIAdapter | None = None) -> None:
        self._bots = bots_adapter or BotsEDIAdapter()

    async def generate_997(self, request: FunctionalAckRequest) -> GeneratedFunctionalAck:
        def _run_sync() -> GeneratedFunctionalAck:
            groups: Sequence[X12GroupRef] = ()
            try:
                ast_dict, _errors = self._bots.get_raw_ast(
                    request.raw_edi,
                    editype=EdiStandard.X12.value,
                    messagetype=EdiTransactionType.ENVELOPE.value,
                )
                groups = _extract_groups_from_ast(ast_dict)
            except TransformationError:
                groups = ()

            if not groups:
                groups = parse_x12_wire_envelope(request.raw_edi).groups

            if not groups:
                raise TransformationError(
                    "Cannot generate X12 997: inbound EDI lacks parseable ISA/GS headers."
                )

            ack_code = _ACK_ACCEPTED if request.is_accepted else _ACK_REJECTED
            txn_bodies = [_build_997_txn_body(group, ack_code) for group in groups]
            enveloped_ast = X12EnvelopeBuilder.build(request.edi_headers, txn_bodies)

            edi_str, ser_errors = self._bots.serialize_to_edi(
                enveloped_ast,
                standard=EdiStandard.X12.value,
                segment_terminator=request.edi_headers.segment_terminator,
                element_separator=request.edi_headers.element_separator,
                subelement_separator=request.edi_headers.subelement_separator,
            )
            fatal_errors = [err for err in ser_errors if not err.startswith("[W")]
            if fatal_errors:
                raise TransformationError(
                    message="\n".join(fatal_errors),
                    errors=fatal_errors,
                )

            total_txns = sum(max(1, len(g.transactions)) for g in groups)
            return GeneratedFunctionalAck(
                edi_bytes=edi_str.encode("utf-8"),
                control_number=_extract_isa_control_number(enveloped_ast),
                group_functional_id=groups[0].functional_id,
                transaction_count=total_txns,
                ack_code=ack_code,
            )

        return await asyncio.to_thread(_run_sync)


__all__ = ["X12FunctionalAckAdapter"]
