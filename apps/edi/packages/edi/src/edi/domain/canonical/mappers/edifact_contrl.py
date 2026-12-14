"""Bidirectional Canonical Mapper for EDIFACT CONTRL (Syntax & Service Report)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.edifact_codes import EDIFACT_CONTROL_ACK_CODES
from edi.domain.canonical.envelope import (
    opt_dict,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
)
from edi.domain.canonical.mappers._edifact_common import resolve_edifact_version_family
from edi.domain.canonical.mappers._x12_common import put_if
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.functional_ack import (
    AckDataElementError,
    AckSegmentError,
    AckTransactionResponse,
    FunctionalAck,
    is_ack_accepted,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["EdifactContrlMapper"]


def _parse_ucs_errors(ucm_loop: JsonDict) -> list[AckSegmentError]:
    errors: list[AckSegmentError] = []
    for ucs_loop in opt_loop_or_segment_list(ucm_loop, "UCS"):
        ucs = opt_dict(ucs_loop, "UCS")
        elem_errors: list[AckDataElementError] = []
        for ucd_loop in opt_loop_or_segment_list(ucs_loop, "UCD"):
            ucd = opt_dict(ucd_loop, "UCD")
            code = opt_str(ucd, "0085")
            if code:
                elem_errors.append(
                    AckDataElementError(
                        element_position=opt_int(ucd, "S011.0098"),
                        error_code=code,
                    )
                )
        errors.append(
            AckSegmentError(
                position=opt_int(ucs, "0096"),
                error_code=opt_str(ucs, "0085"),
                element_errors=tuple(elem_errors),
            )
        )
    return errors


def _ucs_to_bots(seg_err: AckSegmentError) -> JsonDict:
    ucs: JsonDict = {}
    if seg_err.position is not None:
        ucs["0096"] = str(seg_err.position)
    put_if(ucs, "0085", seg_err.error_code)
    out: JsonDict = {"UCS": ucs}
    if seg_err.element_errors:
        ucd_rows: list[JsonValue] = []
        for elem in seg_err.element_errors:
            ucd: JsonDict = {"0085": elem.error_code}
            if elem.element_position is not None:
                ucd["S011.0098"] = str(elem.element_position)
            ucd_rows.append(ucd)
        out["UCD"] = ucd_rows
    return out


class EdifactContrlMapper:
    """Bidirectional pure domain mapper for EDIFACT CONTRL <-> FunctionalAck."""

    standard: EdiStandard = EdiStandard.EDIFACT
    transaction_type: str = "CONTRL"
    document_type: str = FunctionalAck.DOCUMENT_TYPE
    schema_version: str = FunctionalAck.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots EDIFACT CONTRL AST dict into canonical FunctionalAck."""
        uci = opt_dict(ast_dict, "UCI")
        ichg_ctrl = opt_str(uci, "0020") or opt_str(uci, "UCI01")
        if ichg_ctrl is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="UCI.0020", document_type=self.document_type
                )
            )
        ack_code = opt_str(uci, "0083")
        if ack_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="UCI.0083", document_type=self.document_type
                )
            )
        if not EDIFACT_CONTROL_ACK_CODES.is_known(ack_code):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported CONTRL UCI.0083 code '{ack_code}'.",
                    details={"field_path": "UCI.0083", "document_type": self.document_type},
                )
            )

        ucf_items = opt_loop_or_segment_list(ast_dict, "UCF")
        first_ucf = opt_dict(ucf_items[0], "UCF") if ucf_items else {}
        group_ctrl = opt_str(first_ucf, "0048")

        txns: list[AckTransactionResponse] = []
        ucm_sources: list[JsonDict] = list(opt_loop_or_segment_list(ast_dict, "UCM"))
        for ucf_loop in ucf_items:
            ucm_sources.extend(opt_loop_or_segment_list(ucf_loop, "UCM"))
        for idx, ucm_loop in enumerate(ucm_sources):
            ucm = opt_dict(ucm_loop, "UCM")
            msg_ctrl = opt_str(ucm, "0062")
            msg_status = opt_str(ucm, "0083")
            if msg_ctrl is None or msg_status is None:
                return Result.fail(
                    CanonicalMappingError.missing_field(
                        field_path=f"loop_UCM[{idx}].UCM",
                        document_type=self.document_type,
                    )
                )
            err_code = opt_str(ucm, "0085")
            msg_label = EDIFACT_CONTROL_ACK_CODES.to_label(msg_status)
            txns.append(
                AckTransactionResponse(
                    transaction_type=opt_str(ucm, "S009.0065"),
                    control_number=msg_ctrl,
                    ack_status=msg_label,
                    accepted=is_ack_accepted(msg_label),
                    error_codes=(err_code,) if err_code else (),
                    segment_errors=tuple(_parse_ucs_errors(ucm_loop)),
                )
            )

        top_err = opt_str(uci, "0085")
        top_label = EDIFACT_CONTROL_ACK_CODES.to_label(ack_code)
        doc = FunctionalAck(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            interchange_control_number=ichg_ctrl,
            group_control_number=group_ctrl,
            interchange_sender_id=opt_str(uci, "S002.0004"),
            interchange_receiver_id=opt_str(uci, "S003.0010"),
            ack_status=top_label,
            accepted=is_ack_accepted(top_label),
            error_codes=(top_err,) if top_err else (),
            transactions=tuple(txns),
        )
        return Result.ok(
            CanonicalMappedDocument(
                document_type=doc.document_type,
                schema_version=doc.schema_version,
                standard=self.standard,
                transaction_type=self.transaction_type,
                payload=doc.to_dict(),
                search_metadata=doc.extract_search_metadata(),
            )
        )

    def validate_payload(
        self, business_payload: JsonDict
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Validate a Business JSON payload dict against EDIFACT CONTRL FunctionalAck rules."""
        doc_res = FunctionalAck.from_dict(
            business_payload,
            expected_standard=self.standard,
            expected_transaction_type=self.transaction_type,
        )
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()
        return Result.ok(
            CanonicalMappedDocument(
                document_type=doc.document_type,
                schema_version=doc.schema_version,
                standard=self.standard,
                transaction_type=self.transaction_type,
                payload=doc.to_dict(),
                search_metadata=doc.extract_search_metadata(),
            )
        )

    def to_bots_ast(
        self,
        business_payload: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[JsonDict, CanonicalMappingError]:
        """Convert a canonical FunctionalAck payload back into Bots EDIFACT CONTRL AST."""
        doc_res = FunctionalAck.from_dict(
            business_payload,
            expected_standard=self.standard,
            expected_transaction_type=self.transaction_type,
        )
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_edifact_version_family(
            effective_version, document_type=self.document_type
        )
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        control_num = doc.interchange_control_number or doc.group_control_number
        if not control_num:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="interchange_control_number",
                    document_type=self.document_type,
                )
            )
        uci: JsonDict = {
            "0020": control_num,
            "0083": EDIFACT_CONTROL_ACK_CODES.to_code(doc.ack_status),
        }
        put_if(uci, "S002.0004", doc.interchange_sender_id)
        put_if(uci, "S003.0010", doc.interchange_receiver_id)
        if doc.error_codes:
            uci["0085"] = doc.error_codes[0]

        ast_out: JsonDict = {"UCI": uci}
        if doc.transactions:
            ucm_loops: list[JsonValue] = []
            for txn in doc.transactions:
                ucm: JsonDict = {
                    "0062": txn.control_number,
                    "0083": EDIFACT_CONTROL_ACK_CODES.to_code(txn.ack_status),
                }
                put_if(ucm, "S009.0065", txn.transaction_type)
                if txn.error_codes:
                    ucm["0085"] = txn.error_codes[0]
                entry: JsonDict = {"UCM": ucm}
                if txn.segment_errors:
                    entry["loop_UCS"] = [_ucs_to_bots(seg) for seg in txn.segment_errors]
                ucm_loops.append(entry)
            ast_out["loop_UCM"] = ucm_loops
        return Result.ok(ast_out)
