"""Bidirectional Canonical Mappers for ANSI X12 997 & 999 Acknowledgments."""

from __future__ import annotations

from dataclasses import dataclass

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict

from edi.domain.canonical.envelope import (
    opt_dict,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
)
from edi.domain.canonical.mappers._x12_common import put_if, resolve_x12_version_family
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.functional_ack import (
    AckDataElementError,
    AckSegmentError,
    AckTransactionResponse,
    FunctionalAck,
    is_ack_accepted,
)
from edi.domain.canonical.x12_codes import ACK_STATUS_CODES
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "X12Ack997Mapper",
    "X12Ack999Mapper",
]


@dataclass(frozen=True)
class _X12AckProfile:
    """Tag profile parameterizing X12 997 (`AK3`/`AK4`/`AK5`) vs X12 999 (`IK3`/`IK4`/`IK5`)."""

    transaction_type: str
    seg_tag: str
    elem_tag: str
    tx_ack_tag: str


_PROFILE_997 = _X12AckProfile(
    transaction_type="997",
    seg_tag="AK3",
    elem_tag="AK4",
    tx_ack_tag="AK5",
)
_PROFILE_999 = _X12AckProfile(
    transaction_type="999",
    seg_tag="IK3",
    elem_tag="IK4",
    tx_ack_tag="IK5",
)


def _collect_ctx_strings(container: JsonDict) -> tuple[str, ...]:
    values: list[str] = []
    for ctx_item in opt_loop_or_segment_list(container, "CTX"):
        ctx = opt_dict(ctx_item, "CTX")
        ctx_id = opt_str(ctx, "CTX01")
        if ctx_id:
            values.append(ctx_id)
    return tuple(values)


def _parse_elem_error(
    elem_item: JsonDict,
    *,
    tag: str,
    document_type: str,
    field_path: str,
) -> Result[AckDataElementError, CanonicalMappingError]:
    seg = opt_dict(elem_item, tag)
    err_code = opt_str(seg, f"{tag}03")
    if err_code is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.{tag}03",
                document_type=document_type,
            )
        )
    return Result.ok(
        AckDataElementError(
            element_position=opt_int(seg, f"{tag}01"),
            element_reference=opt_str(seg, f"{tag}02"),
            error_code=err_code,
            bad_value=opt_str(seg, f"{tag}04"),
            contexts=_collect_ctx_strings(elem_item),
        )
    )


def _parse_segment_errors(
    ak2_item: JsonDict,
    *,
    profile: _X12AckProfile,
    document_type: str,
    field_prefix: str,
) -> Result[tuple[AckSegmentError, ...], CanonicalMappingError]:
    items: list[AckSegmentError] = []
    for s_idx, seg_item in enumerate(opt_loop_or_segment_list(ak2_item, profile.seg_tag)):
        seg = opt_dict(seg_item, profile.seg_tag)
        elem_errors: list[AckDataElementError] = []
        for e_idx, el_item in enumerate(opt_loop_or_segment_list(seg_item, profile.elem_tag)):
            el_res = _parse_elem_error(
                el_item,
                tag=profile.elem_tag,
                document_type=document_type,
                field_path=f"{field_prefix}.{profile.seg_tag}[{s_idx}].{profile.elem_tag}[{e_idx}]",
            )
            if el_res.is_err:
                return Result.fail(el_res.unwrap_err())
            elem_errors.append(el_res.unwrap())
        items.append(
            AckSegmentError(
                segment_id=opt_str(seg, f"{profile.seg_tag}01"),
                position=opt_int(seg, f"{profile.seg_tag}02"),
                loop_id=opt_str(seg, f"{profile.seg_tag}03"),
                error_code=opt_str(seg, f"{profile.seg_tag}04"),
                contexts=_collect_ctx_strings(seg_item),
                element_errors=tuple(elem_errors),
            )
        )
    return Result.ok(tuple(items))


def _elem_error_to_bots(el: AckDataElementError, *, tag: str) -> JsonDict:
    row: JsonDict = {f"{tag}03": el.error_code}
    if el.element_position is not None:
        row[f"{tag}01"] = str(el.element_position)
    put_if(row, f"{tag}02", el.element_reference)
    put_if(row, f"{tag}04", el.bad_value)
    if el.contexts:
        return {tag: row, "CTX": [{"CTX01": ctx} for ctx in el.contexts]}
    return row


def _seg_error_to_bots(seg_err: AckSegmentError, *, profile: _X12AckProfile) -> JsonDict:
    stag = profile.seg_tag
    seg: JsonDict = {}
    put_if(seg, f"{stag}01", seg_err.segment_id)
    if seg_err.position is not None:
        seg[f"{stag}02"] = str(seg_err.position)
    put_if(seg, f"{stag}03", seg_err.loop_id)
    put_if(seg, f"{stag}04", seg_err.error_code)
    out: JsonDict = {stag: seg}
    if seg_err.contexts:
        out["CTX"] = [{"CTX01": ctx} for ctx in seg_err.contexts]
    if seg_err.element_errors:
        etag = profile.elem_tag
        if etag == "IK4":
            out["loop_IK4"] = [
                el if etag in el else {etag: el}
                for el in (_elem_error_to_bots(e, tag=etag) for e in seg_err.element_errors)
            ]
        else:
            out[etag] = [_elem_error_to_bots(e, tag=etag) for e in seg_err.element_errors]
    return out


class _X12AckMapperBase:
    """Shared pure domain mapper for X12 997 and X12 999 acknowledgments."""

    standard: EdiStandard = EdiStandard.X12
    document_type: str = FunctionalAck.DOCUMENT_TYPE
    schema_version: str = FunctionalAck.SCHEMA_VERSION
    _profile: _X12AckProfile

    @property
    def transaction_type(self) -> str:
        return self._profile.transaction_type

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 997/999 AST dict into canonical FunctionalAck."""
        ak1 = opt_dict(ast_dict, "AK1")
        ak9 = opt_dict(ast_dict, "AK9")
        gcn = opt_str(ak1, "AK102")
        if gcn is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="AK1.AK102", document_type=self.document_type
                )
            )
        ack_code = opt_str(ak9, "AK901")
        if ack_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="AK9.AK901", document_type=self.document_type
                )
            )

        tx_responses: list[AckTransactionResponse] = []
        for idx, ak2_item in enumerate(opt_loop_or_segment_list(ast_dict, "AK2")):
            ak2 = opt_dict(ak2_item, "AK2")
            tx_ctrl = opt_str(ak2, "AK202")
            if tx_ctrl is None:
                return Result.fail(
                    CanonicalMappingError.missing_field(
                        field_path=f"loop_AK2[{idx}].AK2.AK202",
                        document_type=self.document_type,
                    )
                )
            ack_seg = opt_dict(ak2_item, self._profile.tx_ack_tag)
            tx_status_code = opt_str(ack_seg, f"{self._profile.tx_ack_tag}01")
            if tx_status_code is None:
                return Result.fail(
                    CanonicalMappingError.missing_field(
                        field_path=f"loop_AK2[{idx}].{self._profile.tx_ack_tag}.{self._profile.tx_ack_tag}01",
                        document_type=self.document_type,
                    )
                )
            tx_errors = tuple(
                val
                for pos in range(2, 7)
                if (val := opt_str(ack_seg, f"{self._profile.tx_ack_tag}{pos:02d}")) is not None
            )
            seg_errs_res = _parse_segment_errors(
                ak2_item,
                profile=self._profile,
                document_type=self.document_type,
                field_prefix=f"loop_AK2[{idx}]",
            )
            if seg_errs_res.is_err:
                return Result.fail(seg_errs_res.unwrap_err())
            tx_status_label = ACK_STATUS_CODES.to_label(tx_status_code)
            tx_responses.append(
                AckTransactionResponse(
                    transaction_type=opt_str(ak2, "AK201"),
                    control_number=tx_ctrl,
                    implementation_guide=opt_str(ak2, "AK203"),
                    ack_status=tx_status_label,
                    accepted=is_ack_accepted(tx_status_label),
                    error_codes=tx_errors,
                    segment_errors=seg_errs_res.unwrap(),
                )
            )

        group_errors = tuple(
            val for pos in range(5, 10) if (val := opt_str(ak9, f"AK9{pos:02d}")) is not None
        )
        group_status_label = ACK_STATUS_CODES.to_label(ack_code)
        doc = FunctionalAck(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            group_code=opt_str(ak1, "AK101"),
            group_control_number=gcn,
            implementation_guide=opt_str(ak1, "AK103"),
            ack_status=group_status_label,
            accepted=is_ack_accepted(group_status_label),
            included_transactions=opt_int(ak9, "AK902"),
            received_transactions=opt_int(ak9, "AK903"),
            accepted_transactions=opt_int(ak9, "AK904"),
            error_codes=group_errors,
            transactions=tuple(tx_responses),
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
        """Validate a Business JSON payload dict against X12 997/999 FunctionalAck rules."""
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
        """Convert canonical FunctionalAck back into Bots X12 997/999 AST."""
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
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        ctrl_res = _require_x12_ack_controls(doc, document_type=self.document_type)
        if ctrl_res.is_err:
            return Result.fail(ctrl_res.unwrap_err())

        ak1: JsonDict = {"AK102": ctrl_res.unwrap()}
        put_if(ak1, "AK101", doc.group_code)
        put_if(ak1, "AK103", doc.implementation_guide)

        ast_out: JsonDict = {"AK1": ak1, "AK9": _build_ak9_segment(doc)}
        if doc.transactions:
            ast_out["loop_AK2"] = [
                _tx_response_to_ak2_bots(tx, profile=self._profile) for tx in doc.transactions
            ]
        return Result.ok(ast_out)


def _require_x12_ack_controls(
    doc: FunctionalAck, *, document_type: str
) -> Result[str, CanonicalMappingError]:
    for field_name, field_val in (
        ("group_code", doc.group_code),
        ("included_transactions", doc.included_transactions),
        ("received_transactions", doc.received_transactions),
        ("accepted_transactions", doc.accepted_transactions),
    ):
        if field_val is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=field_name, document_type=document_type
                )
            )
    if doc.group_control_number is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path="group_control_number", document_type=document_type
            )
        )
    return Result.ok(doc.group_control_number)


def _build_ak9_segment(doc: FunctionalAck) -> JsonDict:
    ak9: JsonDict = {"AK901": ACK_STATUS_CODES.to_code(doc.ack_status)}
    if doc.included_transactions is not None:
        ak9["AK902"] = str(doc.included_transactions)
    if doc.received_transactions is not None:
        ak9["AK903"] = str(doc.received_transactions)
    if doc.accepted_transactions is not None:
        ak9["AK904"] = str(doc.accepted_transactions)
    for idx, code in enumerate(doc.error_codes[:5], start=5):
        ak9[f"AK9{idx:02d}"] = code
    return ak9


def _tx_response_to_ak2_bots(tx: AckTransactionResponse, *, profile: _X12AckProfile) -> JsonDict:
    ak2: JsonDict = {"AK202": tx.control_number}
    put_if(ak2, "AK201", tx.transaction_type)
    put_if(ak2, "AK203", tx.implementation_guide)
    ack_tag = profile.tx_ack_tag
    ack_seg: JsonDict = {f"{ack_tag}01": ACK_STATUS_CODES.to_code(tx.ack_status)}
    for pos, err_code in enumerate(tx.error_codes[:5], start=2):
        ack_seg[f"{ack_tag}{pos:02d}"] = err_code
    entry: JsonDict = {"AK2": ak2, ack_tag: ack_seg}
    if tx.segment_errors:
        entry[f"loop_{profile.seg_tag}"] = [
            _seg_error_to_bots(se, profile=profile) for se in tx.segment_errors
        ]
    return entry


class X12Ack997Mapper(_X12AckMapperBase):
    """Bidirectional mapper for X12 997 <-> FunctionalAck."""

    _profile = _PROFILE_997


class X12Ack999Mapper(_X12AckMapperBase):
    """Bidirectional mapper for X12 999 <-> FunctionalAck."""

    _profile = _PROFILE_999
