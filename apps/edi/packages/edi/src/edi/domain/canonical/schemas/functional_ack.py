"""Canonical Functional Acknowledgment (X12 997/999 & EDIFACT CONTRL) Business JSON schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.edifact_codes import EDIFACT_CONTROL_ACK_CODES
from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    opt_int,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_str_list,
    put_list,
    put_str,
    req_str,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import ACK_STATUS_CODES
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "AckDataElementError",
    "AckSegmentError",
    "AckTransactionResponse",
    "FunctionalAck",
]

_ACCEPTED_LABELS: frozenset[str] = frozenset(
    {"Accepted", "Accepted with Errors", "Partially Accepted"}
)


def is_ack_accepted(ack_status_label: str) -> bool:
    """Return True when normalized canonical ack_status indicates acceptance."""
    return ack_status_label in _ACCEPTED_LABELS


def _normalize_ack_status(
    raw_status: str,
    *,
    standard: EdiStandard,
    document_type: str,
    field_path: str,
) -> Result[str, CanonicalMappingError]:
    lookup = EDIFACT_CONTROL_ACK_CODES if standard == EdiStandard.EDIFACT else ACK_STATUS_CODES
    if not lookup.is_known(raw_status):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Unsupported acknowledgment status '{raw_status}' for '{standard.value}'.",
                details={"field_path": field_path, "document_type": document_type},
            )
        )
    return Result.ok(lookup.to_label(lookup.to_code(raw_status)))


def _parse_optional_bool(
    raw: JsonDict,
    key: str,
    *,
    default: bool,
    document_type: str,
) -> Result[bool, CanonicalMappingError]:
    if key not in raw or raw[key] is None:
        return Result.ok(default)
    val = raw[key]
    if not isinstance(val, bool):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Expected boolean for '{key}' in '{document_type}'.",
                details={"field_path": key, "document_type": document_type},
            )
        )
    return Result.ok(val)


@dataclass(frozen=True, kw_only=True)
class AckDataElementError:
    """Syntax / implementation data element error (`AK4` / `IK4` / `UCD`)."""

    element_position: int | None = None
    composite_position: int | None = None
    component_position: int | None = None
    element_reference: str | None = None
    error_code: str
    bad_value: str | None = None
    contexts: tuple[str, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.element_position is not None:
            out["element_position"] = self.element_position
        if self.composite_position is not None:
            out["composite_position"] = self.composite_position
        if self.component_position is not None:
            out["component_position"] = self.component_position
        put_str(out, "element_reference", self.element_reference)
        out["error_code"] = self.error_code
        put_str(out, "bad_value", self.bad_value)
        if self.contexts:
            out["contexts"] = list(self.contexts)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[AckDataElementError, CanonicalMappingError]:
        err_res = req_str(
            raw,
            "error_code",
            document_type=document_type,
            field_path=f"{field_path}.error_code",
        )
        if err_res.is_err:
            return Result.fail(err_res.unwrap_err())
        ctx_res = parse_optional_str_list(
            raw,
            "contexts",
            document_type=document_type,
            field_path=f"{field_path}.contexts",
        )
        if ctx_res.is_err:
            return Result.fail(ctx_res.unwrap_err())
        return Result.ok(
            cls(
                element_position=opt_int(raw, "element_position"),
                composite_position=opt_int(raw, "composite_position"),
                component_position=opt_int(raw, "component_position"),
                element_reference=opt_str(raw, "element_reference"),
                error_code=err_res.unwrap(),
                bad_value=opt_str(raw, "bad_value"),
                contexts=ctx_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class AckSegmentError:
    """Segment-level syntax error (`AK3` / `IK3` / `UCS`)."""

    segment_id: str | None = None
    position: int | None = None
    loop_id: str | None = None
    error_code: str | None = None
    contexts: tuple[str, ...] = ()
    element_errors: tuple[AckDataElementError, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        put_str(out, "segment_id", self.segment_id)
        if self.position is not None:
            out["position"] = self.position
        put_str(out, "loop_id", self.loop_id)
        put_str(out, "error_code", self.error_code)
        if self.contexts:
            out["contexts"] = list(self.contexts)
        put_list(out, "element_errors", [el.to_dict() for el in self.element_errors])
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[AckSegmentError, CanonicalMappingError]:
        ctx_res = parse_optional_str_list(
            raw,
            "contexts",
            document_type=document_type,
            field_path=f"{field_path}.contexts",
        )
        if ctx_res.is_err:
            return Result.fail(ctx_res.unwrap_err())
        el_res = parse_dict_list(
            raw,
            "element_errors",
            document_type=document_type,
            parser=lambda item, idx: AckDataElementError.from_dict(
                item, document_type=document_type, field_path=f"{field_path}.element_errors[{idx}]"
            ),
        )
        if el_res.is_err:
            return Result.fail(el_res.unwrap_err())
        return Result.ok(
            cls(
                segment_id=opt_str(raw, "segment_id"),
                position=opt_int(raw, "position"),
                loop_id=opt_str(raw, "loop_id"),
                error_code=opt_str(raw, "error_code"),
                contexts=ctx_res.unwrap(),
                element_errors=el_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class AckTransactionResponse:
    """Transaction-level acknowledgment response (`AK2/AK5`, `AK2/IK5`, `UCM`)."""

    transaction_type: str | None = None
    control_number: str
    implementation_guide: str | None = None
    ack_status: str
    accepted: bool
    error_codes: tuple[str, ...] = ()
    segment_errors: tuple[AckSegmentError, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        put_str(out, "transaction_type", self.transaction_type)
        out["control_number"] = self.control_number
        put_str(out, "implementation_guide", self.implementation_guide)
        out["ack_status"] = self.ack_status
        out["accepted"] = self.accepted
        if self.error_codes:
            out["error_codes"] = list(self.error_codes)
        put_list(out, "segment_errors", [seg.to_dict() for seg in self.segment_errors])
        return out

    @classmethod
    def from_dict(
        cls,
        raw: JsonDict,
        *,
        standard: EdiStandard,
        document_type: str,
        field_path: str,
    ) -> Result[AckTransactionResponse, CanonicalMappingError]:
        ctrl_res = req_str(
            raw,
            "control_number",
            document_type=document_type,
            field_path=f"{field_path}.control_number",
        )
        if ctrl_res.is_err:
            return Result.fail(ctrl_res.unwrap_err())
        raw_status_res = req_str(
            raw,
            "ack_status",
            document_type=document_type,
            field_path=f"{field_path}.ack_status",
        )
        if raw_status_res.is_err:
            return Result.fail(raw_status_res.unwrap_err())
        norm_status_res = _normalize_ack_status(
            raw_status_res.unwrap(),
            standard=standard,
            document_type=document_type,
            field_path=f"{field_path}.ack_status",
        )
        if norm_status_res.is_err:
            return Result.fail(norm_status_res.unwrap_err())
        norm_status = norm_status_res.unwrap()
        accepted_res = _parse_optional_bool(
            raw, "accepted", default=is_ack_accepted(norm_status), document_type=document_type
        )
        if accepted_res.is_err:
            return Result.fail(accepted_res.unwrap_err())

        errs_res = parse_optional_str_list(
            raw, "error_codes", document_type=document_type, field_path=f"{field_path}.error_codes"
        )
        if errs_res.is_err:
            return Result.fail(errs_res.unwrap_err())
        seg_res = parse_dict_list(
            raw,
            "segment_errors",
            document_type=document_type,
            parser=lambda item, idx: AckSegmentError.from_dict(
                item, document_type=document_type, field_path=f"{field_path}.segment_errors[{idx}]"
            ),
        )
        if seg_res.is_err:
            return Result.fail(seg_res.unwrap_err())
        return Result.ok(
            cls(
                transaction_type=opt_str(raw, "transaction_type"),
                control_number=ctrl_res.unwrap(),
                implementation_guide=opt_str(raw, "implementation_guide"),
                ack_status=norm_status,
                accepted=accepted_res.unwrap(),
                error_codes=errs_res.unwrap(),
                segment_errors=seg_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class FunctionalAck:
    """Canonical Business JSON root document for `997`, `999`, and `CONTRL`."""

    DOCUMENT_TYPE: ClassVar[str] = "functional_acknowledgment"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str
    standard: str
    standard_version: str | None = None

    group_code: str | None = None
    group_control_number: str | None = None
    interchange_control_number: str | None = None
    implementation_guide: str | None = None
    ack_status: str
    accepted: bool
    included_transactions: int | None = None
    received_transactions: int | None = None
    accepted_transactions: int | None = None
    error_codes: tuple[str, ...] = ()
    interchange_sender_id: str | None = None
    interchange_receiver_id: str | None = None
    transactions: tuple[AckTransactionResponse, ...] = ()

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields aligned with 997/999/CONTRL extractors."""
        meta: dict[str, JsonValue] = {"ack_status": self.ack_status}
        if self.standard == EdiStandard.EDIFACT.value:
            ctrl = self.interchange_control_number or self.group_control_number
            if ctrl:
                meta["control_number"] = ctrl
                meta["business_reference"] = ctrl
            return meta
        if self.group_control_number:
            meta["group_control_number"] = self.group_control_number
            meta["business_reference"] = self.group_control_number
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        put_str(out, "group_code", self.group_code)
        put_str(out, "group_control_number", self.group_control_number)
        put_str(out, "interchange_control_number", self.interchange_control_number)
        put_str(out, "implementation_guide", self.implementation_guide)
        out["ack_status"] = self.ack_status
        out["accepted"] = self.accepted
        if self.included_transactions is not None:
            out["included_transactions"] = self.included_transactions
        if self.received_transactions is not None:
            out["received_transactions"] = self.received_transactions
        if self.accepted_transactions is not None:
            out["accepted_transactions"] = self.accepted_transactions
        if self.error_codes:
            out["error_codes"] = list(self.error_codes)
        put_str(out, "interchange_sender_id", self.interchange_sender_id)
        put_str(out, "interchange_receiver_id", self.interchange_receiver_id)
        put_list(out, "transactions", [tx.to_dict() for tx in self.transactions])
        return out

    @classmethod
    def from_dict(
        cls,
        raw: JsonDict,
        *,
        expected_standard: EdiStandard,
        expected_transaction_type: str,
    ) -> Result[FunctionalAck, CanonicalMappingError]:
        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=expected_standard,
            expected_transaction_type=expected_transaction_type,
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        gcn = opt_str(raw, "group_control_number")
        icn = opt_str(raw, "interchange_control_number")
        if expected_standard == EdiStandard.X12 and gcn is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="group_control_number", document_type=cls.DOCUMENT_TYPE
                )
            )
        if expected_standard == EdiStandard.EDIFACT and icn is None and gcn is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="interchange_control_number", document_type=cls.DOCUMENT_TYPE
                )
            )

        raw_status_res = req_str(
            raw,
            "ack_status",
            document_type=cls.DOCUMENT_TYPE,
            field_path="ack_status",
        )
        if raw_status_res.is_err:
            return Result.fail(raw_status_res.unwrap_err())
        status_res = _normalize_ack_status(
            raw_status_res.unwrap(),
            standard=expected_standard,
            document_type=cls.DOCUMENT_TYPE,
            field_path="ack_status",
        )
        if status_res.is_err:
            return Result.fail(status_res.unwrap_err())
        norm_status = status_res.unwrap()
        accepted_res = _parse_optional_bool(
            raw, "accepted", default=is_ack_accepted(norm_status), document_type=cls.DOCUMENT_TYPE
        )
        if accepted_res.is_err:
            return Result.fail(accepted_res.unwrap_err())

        errs_res = parse_optional_str_list(
            raw, "error_codes", document_type=cls.DOCUMENT_TYPE, field_path="error_codes"
        )
        if errs_res.is_err:
            return Result.fail(errs_res.unwrap_err())
        txs_res = parse_dict_list(
            raw,
            "transactions",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: AckTransactionResponse.from_dict(
                item,
                standard=expected_standard,
                document_type=cls.DOCUMENT_TYPE,
                field_path=f"transactions[{idx}]",
            ),
        )
        if txs_res.is_err:
            return Result.fail(txs_res.unwrap_err())

        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                group_code=opt_str(raw, "group_code"),
                group_control_number=gcn,
                interchange_control_number=icn,
                implementation_guide=opt_str(raw, "implementation_guide"),
                ack_status=norm_status,
                accepted=accepted_res.unwrap(),
                included_transactions=opt_int(raw, "included_transactions"),
                received_transactions=opt_int(raw, "received_transactions"),
                accepted_transactions=opt_int(raw, "accepted_transactions"),
                error_codes=errs_res.unwrap(),
                interchange_sender_id=opt_str(raw, "interchange_sender_id"),
                interchange_receiver_id=opt_str(raw, "interchange_receiver_id"),
                transactions=txs_res.unwrap(),
            )
        )
