"""Canonical Load Tender Response (X12 990) Business JSON domain schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    EquipmentRef,
    MoneyAmount,
    Note,
    Reference,
    format_iso_date,
    opt_int,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_dict,
    put_list,
    put_str,
    req_str,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import (
    DECLINE_REASONS,
    SPECIAL_CHARGE_CODES,
    STOP_TYPES,
    TENDER_ACTIONS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "LoadTenderResponse990",
    "StopResponse990",
    "TenderChargeDetail990",
    "TenderResponseEvent990",
]


def _normalize_date_field(
    raw: JsonDict, key: str, *, document_type: str, field_path: str
) -> Result[str | None, CanonicalMappingError]:
    if key not in raw or raw[key] is None:
        return Result.ok(None)
    raw_val = opt_str(raw, key)
    if raw_val is None:
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Invalid date at '{field_path}'; expected YYYY-MM-DD or YYYYMMDD.",
                details={"field_path": field_path, "document_type": document_type},
            )
        )
    formatted = format_iso_date(raw_val)
    if formatted is None:
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Invalid date '{raw_val}' at '{field_path}'.",
                details={"field_path": field_path, "document_type": document_type},
            )
        )
    return Result.ok(formatted)


@dataclass(frozen=True, kw_only=True)
class TenderChargeDetail990:
    """Special charge or allowance line item from X12 990 `L9`."""

    charge_type: str
    amount: MoneyAmount

    def to_dict(self) -> JsonDict:
        return {
            "charge_type": self.charge_type,
            "amount": self.amount.to_dict(),
        }

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[TenderChargeDetail990, CanonicalMappingError]:
        doc_type = LoadTenderResponse990.DOCUMENT_TYPE
        charge_res = req_str(
            raw,
            "charge_type",
            document_type=doc_type,
            field_path=f"{field_path}.charge_type",
        )
        if charge_res.is_err:
            return Result.fail(charge_res.unwrap_err())
        raw_charge = charge_res.unwrap()
        charge_label = (
            SPECIAL_CHARGE_CODES.to_label(SPECIAL_CHARGE_CODES.to_code(raw_charge))
            if SPECIAL_CHARGE_CODES.is_known(raw_charge)
            else raw_charge
        )
        raw_amt = raw.get("amount")
        if not isinstance(raw_amt, dict):
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.amount",
                    document_type=doc_type,
                )
            )
        amt_res = MoneyAmount.from_dict(
            raw_amt,
            document_type=doc_type,
            field_path=f"{field_path}.amount",
        )
        if amt_res.is_err:
            return Result.fail(amt_res.unwrap_err())
        return Result.ok(cls(charge_type=charge_label, amount=amt_res.unwrap()))


@dataclass(frozen=True, kw_only=True)
class TenderResponseEvent990:
    """Detailed event or decline reason from X12 990 `V9`."""

    reason: str
    description: str | None = None
    date: str | None = None
    time: str | None = None
    city: str | None = None
    state: str | None = None
    country: str | None = None
    scac: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"reason": self.reason}
        for key, val in (
            ("description", self.description),
            ("date", self.date),
            ("time", self.time),
            ("city", self.city),
            ("state", self.state),
            ("country", self.country),
            ("scac", self.scac),
        ):
            put_str(out, key, val)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[TenderResponseEvent990, CanonicalMappingError]:
        doc_type = LoadTenderResponse990.DOCUMENT_TYPE
        reason_res = req_str(
            raw,
            "reason",
            document_type=doc_type,
            field_path=f"{field_path}.reason",
        )
        if reason_res.is_err:
            return Result.fail(reason_res.unwrap_err())
        raw_reason = reason_res.unwrap()
        reason_label = (
            DECLINE_REASONS.to_label(DECLINE_REASONS.to_code(raw_reason))
            if DECLINE_REASONS.is_known(raw_reason)
            else raw_reason
        )
        date_res = _normalize_date_field(
            raw, "date", document_type=doc_type, field_path=f"{field_path}.date"
        )
        if date_res.is_err:
            return Result.fail(date_res.unwrap_err())
        return Result.ok(
            cls(
                reason=reason_label,
                description=opt_str(raw, "description"),
                date=date_res.value,
                time=opt_str(raw, "time"),
                city=opt_str(raw, "city"),
                state=opt_str(raw, "state"),
                country=opt_str(raw, "country"),
                scac=opt_str(raw, "scac"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class StopResponse990:
    """Stop-level confirmation details from X12 990 `S5` loop."""

    sequence: int
    stop_type: str
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    notes: tuple[Note, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "sequence": self.sequence,
            "stop_type": self.stop_type,
        }
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, index: int
    ) -> Result[StopResponse990, CanonicalMappingError]:
        doc_type = LoadTenderResponse990.DOCUMENT_TYPE
        seq = opt_int(raw, "sequence")
        if seq is None or seq <= 0:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"stop_responses[{index}].sequence",
                    document_type=doc_type,
                )
            )
        stop_type_res = req_str(
            raw,
            "stop_type",
            document_type=doc_type,
            field_path=f"stop_responses[{index}].stop_type",
        )
        if stop_type_res.is_err:
            return Result.fail(stop_type_res.unwrap_err())
        raw_stop_type = stop_type_res.unwrap()
        if not STOP_TYPES.is_known(raw_stop_type):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported stop_type '{raw_stop_type}' at "
                        f"stop_responses[{index}].stop_type."
                    ),
                    details={
                        "field_path": f"stop_responses[{index}].stop_type",
                        "document_type": doc_type,
                    },
                )
            )
        normalized_stop_type = STOP_TYPES.to_label(STOP_TYPES.to_code(raw_stop_type))

        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=doc_type,
            parser=lambda item, idx: Reference.from_dict(
                item,
                document_type=doc_type,
                field_path=f"stop_responses[{index}].references[{idx}]",
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())

        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=doc_type,
            parser=lambda item, idx: DateEvent.from_dict(
                item,
                document_type=doc_type,
                field_path=f"stop_responses[{index}].dates[{idx}]",
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())

        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=doc_type,
            parser=lambda item, idx: Note.from_dict(
                item,
                document_type=doc_type,
                field_path=f"stop_responses[{index}].notes[{idx}]",
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())

        return Result.ok(
            cls(
                sequence=seq,
                stop_type=normalized_stop_type,
                references=refs_res.unwrap(),
                dates=dates_res.unwrap(),
                notes=notes_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class LoadTenderResponse990:
    """Canonical Business JSON root document for Motor Carrier Load Tender Response (X12 990)."""

    DOCUMENT_TYPE: ClassVar[str] = "load_tender_response"
    TRANSACTION_TYPE: ClassVar[str] = "990"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION
    STANDARD: ClassVar[EdiStandard] = EdiStandard.X12

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str = TRANSACTION_TYPE
    standard: str = STANDARD.value
    standard_version: str | None = None

    shipment_id: str
    carrier_scac: str
    action: str
    response_date: str | None = None

    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    equipment: EquipmentRef | None = None
    charges: tuple[TenderChargeDetail990, ...] = ()
    events: tuple[TenderResponseEvent990, ...] = ()
    notes: tuple[Note, ...] = ()
    stop_responses: tuple[StopResponse990, ...] = ()

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields aligned with X12_990_MAPPING."""
        return {
            "load_number": self.shipment_id,
            "business_reference": self.shipment_id,
            "carrier_scac": self.carrier_scac,
            "tender_decision": TENDER_ACTIONS.to_code(self.action),
        }

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["shipment_id"] = self.shipment_id
        out["carrier_scac"] = self.carrier_scac
        out["action"] = self.action
        put_str(out, "response_date", self.response_date)

        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        if self.equipment is not None:
            out["equipment"] = self.equipment.to_dict()
        put_list(out, "charges", [c.to_dict() for c in self.charges])
        put_list(out, "events", [e.to_dict() for e in self.events])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        put_list(out, "stop_responses", [sr.to_dict() for sr in self.stop_responses])
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[LoadTenderResponse990, CanonicalMappingError]:
        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=cls.STANDARD,
            expected_transaction_type=cls.TRANSACTION_TYPE,
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        shipment_id_res = req_str(
            raw, "shipment_id", document_type=cls.DOCUMENT_TYPE, field_path="shipment_id"
        )
        if shipment_id_res.is_err:
            return Result.fail(shipment_id_res.unwrap_err())

        scac_res = req_str(
            raw, "carrier_scac", document_type=cls.DOCUMENT_TYPE, field_path="carrier_scac"
        )
        if scac_res.is_err:
            return Result.fail(scac_res.unwrap_err())

        action_res = cls._parse_action(raw)
        if action_res.is_err:
            return Result.fail(action_res.unwrap_err())

        resp_date_res = _normalize_date_field(
            raw, "response_date", document_type=cls.DOCUMENT_TYPE, field_path="response_date"
        )
        if resp_date_res.is_err:
            return Result.fail(resp_date_res.unwrap_err())

        children_res = cls._parse_children(raw)
        if children_res.is_err:
            return Result.fail(children_res.unwrap_err())
        refs, dates, equipment, charges, events, notes, stop_responses = children_res.unwrap()

        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                shipment_id=shipment_id_res.unwrap(),
                carrier_scac=scac_res.unwrap(),
                action=action_res.unwrap(),
                response_date=resp_date_res.value,
                references=refs,
                dates=dates,
                equipment=equipment,
                charges=charges,
                events=events,
                notes=notes,
                stop_responses=stop_responses,
            )
        )

    @classmethod
    def _parse_action(cls, raw: JsonDict) -> Result[str, CanonicalMappingError]:
        action_res = req_str(raw, "action", document_type=cls.DOCUMENT_TYPE, field_path="action")
        if action_res.is_err:
            return Result.fail(action_res.unwrap_err())
        raw_action = action_res.unwrap()
        if not TENDER_ACTIONS.is_known(raw_action):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported tender action '{raw_action}' for '{cls.DOCUMENT_TYPE}'.",
                    details={"field_path": "action", "document_type": cls.DOCUMENT_TYPE},
                )
            )
        return Result.ok(TENDER_ACTIONS.to_label(TENDER_ACTIONS.to_code(raw_action)))

    @classmethod
    def _parse_children(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            EquipmentRef | None,
            tuple[TenderChargeDetail990, ...],
            tuple[TenderResponseEvent990, ...],
            tuple[Note, ...],
            tuple[StopResponse990, ...],
        ],
        CanonicalMappingError,
    ]:
        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: Reference.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"references[{idx}]"
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())
        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: DateEvent.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"dates[{idx}]"
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())
        equip_res = parse_optional_dict(
            raw,
            "equipment",
            parser=lambda item: EquipmentRef.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path="equipment"
            ),
            document_type=cls.DOCUMENT_TYPE,
            field_path="equipment",
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        charges_res = parse_dict_list(
            raw,
            "charges",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: TenderChargeDetail990.from_dict(
                item, field_path=f"charges[{idx}]"
            ),
        )
        if charges_res.is_err:
            return Result.fail(charges_res.unwrap_err())
        events_res = parse_dict_list(
            raw,
            "events",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: TenderResponseEvent990.from_dict(
                item, field_path=f"events[{idx}]"
            ),
        )
        if events_res.is_err:
            return Result.fail(events_res.unwrap_err())
        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: Note.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"notes[{idx}]"
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())
        stops_res = parse_dict_list(
            raw,
            "stop_responses",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: StopResponse990.from_dict(item, index=idx),
        )
        if stops_res.is_err:
            return Result.fail(stops_res.unwrap_err())
        return Result.ok(
            (
                refs_res.unwrap(),
                dates_res.unwrap(),
                equip_res.value,
                charges_res.unwrap(),
                events_res.unwrap(),
                notes_res.unwrap(),
                stops_res.unwrap(),
            )
        )
