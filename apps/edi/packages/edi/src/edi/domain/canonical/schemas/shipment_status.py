"""Canonical Shipment Status (X12 214 & EDIFACT IFTSTA) Business JSON domain schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    EquipmentRef,
    Note,
    Party,
    Reference,
    TransportRouteLeg,
    VolumeQuantity,
    WeightQuantity,
    format_iso_date,
    opt_float,
    opt_int,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_dict,
    parse_optional_str_list,
    parse_volume_field,
    parse_weight_field,
    put_list,
    put_str,
    req_str,
    resolve_multi_standard,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import (
    PACKAGING_TYPES,
    SHIPMENT_STATUS_EVENTS,
    SHIPMENT_STATUS_REASONS,
    TIMEZONES,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "LadingException",
    "ShipmentStatus",
    "ShipmentStatusEvent",
]

_STANDARD_TO_TXN: dict[EdiStandard, str] = {
    EdiStandard.X12: "214",
    EdiStandard.EDIFACT: "IFTSTA",
}


@dataclass(frozen=True, kw_only=True)
class LadingException:
    """Lading exception / over-short-damaged quantity record from X12 `Q7`."""

    exception_type: str
    packaging: str | None = None
    quantity: float | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"exception_type": self.exception_type}
        put_str(out, "packaging", self.packaging)
        if self.quantity is not None:
            out["quantity"] = self.quantity
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[LadingException, CanonicalMappingError]:
        exc_res = req_str(
            raw,
            "exception_type",
            document_type=document_type,
            field_path=f"{field_path}.exception_type",
        )
        if exc_res.is_err:
            return Result.fail(exc_res.unwrap_err())
        pkg_raw = opt_str(raw, "packaging")
        pkg_label = (
            PACKAGING_TYPES.to_label(PACKAGING_TYPES.to_code(pkg_raw))
            if pkg_raw and PACKAGING_TYPES.is_known(pkg_raw)
            else pkg_raw
        )
        return Result.ok(
            cls(
                exception_type=exc_res.unwrap(),
                packaging=pkg_label,
                quantity=opt_float(raw, "quantity"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class ShipmentStatusEvent:
    """Single shipment tracking / milestone status event (`AT7` / `STS`)."""

    sequence: int | None = None
    status: str
    reason: str | None = None
    status_category: str | None = None
    date: str | None = None
    time: str | None = None
    timezone: str | None = None
    city: str | None = None
    state: str | None = None
    country: str | None = None
    latitude: str | None = None
    longitude: str | None = None
    location_id: str | None = None
    equipment: EquipmentRef | None = None
    weight: WeightQuantity | None = None
    quantity: float | None = None
    volume: VolumeQuantity | None = None
    references: tuple[Reference, ...] = ()
    notes: tuple[Note, ...] = ()
    marks: tuple[str, ...] = ()
    exceptions: tuple[LadingException, ...] = ()
    purchase_orders: tuple[str, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.sequence is not None:
            out["sequence"] = self.sequence
        out["status"] = self.status
        for key, val in (
            ("reason", self.reason),
            ("status_category", self.status_category),
            ("date", self.date),
            ("time", self.time),
            ("timezone", self.timezone),
            ("city", self.city),
            ("state", self.state),
            ("country", self.country),
            ("latitude", self.latitude),
            ("longitude", self.longitude),
            ("location_id", self.location_id),
        ):
            put_str(out, key, val)
        if self.equipment is not None:
            out["equipment"] = self.equipment.to_dict()
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.quantity is not None:
            out["quantity"] = self.quantity
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        if self.marks:
            out["marks"] = list(self.marks)
        put_list(out, "exceptions", [e.to_dict() for e in self.exceptions])
        if self.purchase_orders:
            out["purchase_orders"] = list(self.purchase_orders)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, index: int
    ) -> Result[ShipmentStatusEvent, CanonicalMappingError]:
        doc_type = ShipmentStatus.DOCUMENT_TYPE
        field_prefix = f"events[{index}]"
        status_res = req_str(
            raw,
            "status",
            document_type=doc_type,
            field_path=f"{field_prefix}.status",
        )
        if status_res.is_err:
            return Result.fail(status_res.unwrap_err())
        raw_status = status_res.unwrap()
        status_val = (
            SHIPMENT_STATUS_EVENTS.to_label(SHIPMENT_STATUS_EVENTS.to_code(raw_status))
            if SHIPMENT_STATUS_EVENTS.is_known(raw_status)
            else raw_status
        )
        raw_reason = opt_str(raw, "reason")
        reason_val = (
            SHIPMENT_STATUS_REASONS.to_label(SHIPMENT_STATUS_REASONS.to_code(raw_reason))
            if raw_reason and SHIPMENT_STATUS_REASONS.is_known(raw_reason)
            else raw_reason
        )
        raw_tz = opt_str(raw, "timezone")
        tz_val = (
            TIMEZONES.to_label(TIMEZONES.to_code(raw_tz))
            if raw_tz and TIMEZONES.is_known(raw_tz)
            else raw_tz
        )
        date_raw = opt_str(raw, "date")
        date_val = format_iso_date(date_raw) if date_raw else None
        if date_raw and date_val is None:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Invalid date '{date_raw}' at '{field_prefix}.date'.",
                    details={"field_path": f"{field_prefix}.date", "document_type": doc_type},
                )
            )
        seq = opt_int(raw, "sequence")
        if "sequence" in raw and raw["sequence"] is not None and (seq is None or seq <= 0):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Invalid sequence at '{field_prefix}.sequence'; expected positive integer.",
                    details={"field_path": f"{field_prefix}.sequence", "document_type": doc_type},
                )
            )

        extra_res = cls._parse_collections(raw, field_prefix=field_prefix)
        if extra_res.is_err:
            return Result.fail(extra_res.unwrap_err())
        equip, weight, vol, refs, notes, exc, marks, pos = extra_res.unwrap()

        return Result.ok(
            cls(
                sequence=seq,
                status=status_val,
                reason=reason_val,
                status_category=opt_str(raw, "status_category"),
                date=date_val,
                time=opt_str(raw, "time"),
                timezone=tz_val,
                city=opt_str(raw, "city"),
                state=opt_str(raw, "state"),
                country=opt_str(raw, "country"),
                latitude=opt_str(raw, "latitude"),
                longitude=opt_str(raw, "longitude"),
                location_id=opt_str(raw, "location_id"),
                equipment=equip,
                weight=weight,
                quantity=opt_float(raw, "quantity"),
                volume=vol,
                references=refs,
                notes=notes,
                marks=marks,
                exceptions=exc,
                purchase_orders=pos,
            )
        )

    @classmethod
    def _parse_collections(
        cls, raw: JsonDict, *, field_prefix: str
    ) -> Result[
        tuple[
            EquipmentRef | None,
            WeightQuantity | None,
            VolumeQuantity | None,
            tuple[Reference, ...],
            tuple[Note, ...],
            tuple[LadingException, ...],
            tuple[str, ...],
            tuple[str, ...],
        ],
        CanonicalMappingError,
    ]:
        doc_type = ShipmentStatus.DOCUMENT_TYPE
        equip_res = parse_optional_dict(
            raw,
            "equipment",
            parser=lambda item: EquipmentRef.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.equipment"
            ),
            document_type=doc_type,
            field_path=f"{field_prefix}.equipment",
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        weight_res = parse_weight_field(
            raw, "weight", document_type=doc_type, field_path=f"{field_prefix}.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = parse_volume_field(
            raw, key="volume", document_type=doc_type, field_path=f"{field_prefix}.volume"
        )
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=doc_type,
            parser=lambda item, r_idx: Reference.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.references[{r_idx}]"
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())
        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=doc_type,
            parser=lambda item, n_idx: Note.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.notes[{n_idx}]"
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())
        exc_res = parse_dict_list(
            raw,
            "exceptions",
            document_type=doc_type,
            parser=lambda item, e_idx: LadingException.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.exceptions[{e_idx}]"
            ),
        )
        if exc_res.is_err:
            return Result.fail(exc_res.unwrap_err())
        marks_res = parse_optional_str_list(
            raw, "marks", document_type=doc_type, field_path=f"{field_prefix}.marks"
        )
        if marks_res.is_err:
            return Result.fail(marks_res.unwrap_err())
        pos_res = parse_optional_str_list(
            raw,
            "purchase_orders",
            document_type=doc_type,
            field_path=f"{field_prefix}.purchase_orders",
        )
        if pos_res.is_err:
            return Result.fail(pos_res.unwrap_err())
        return Result.ok(
            (
                equip_res.value,
                weight_res.value,
                vol_res.value,
                refs_res.unwrap(),
                notes_res.unwrap(),
                exc_res.unwrap(),
                marks_res.unwrap(),
                pos_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class ShipmentStatus:
    """Canonical Business JSON root document for Shipment Status (`214` / `IFTSTA`)."""

    DOCUMENT_TYPE: ClassVar[str] = "shipment_status"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str
    standard: str
    standard_version: str | None = None

    shipment_id: str
    reference_id: str | None = None
    carrier_scac: str | None = None
    message_function: str | None = None
    document_number: str | None = None

    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    notes: tuple[Note, ...] = ()
    marks: tuple[str, ...] = ()
    parties: tuple[Party, ...] = ()
    transport_legs: tuple[TransportRouteLeg, ...] = ()
    equipment: tuple[EquipmentRef, ...] = ()
    events: tuple[ShipmentStatusEvent, ...]

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields for X12 214 / EDIFACT IFTSTA."""
        meta: dict[str, JsonValue] = {
            "load_number": self.shipment_id,
            "business_reference": self.shipment_id,
        }
        if self.carrier_scac is not None:
            meta["carrier_scac"] = self.carrier_scac
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["shipment_id"] = self.shipment_id
        for key, val in (
            ("reference_id", self.reference_id),
            ("carrier_scac", self.carrier_scac),
            ("message_function", self.message_function),
            ("document_number", self.document_number),
        ):
            put_str(out, key, val)
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        if self.marks:
            out["marks"] = list(self.marks)
        put_list(out, "parties", [p.to_dict() for p in self.parties])
        put_list(out, "transport_legs", [t.to_dict() for t in self.transport_legs])
        put_list(out, "equipment", [eq.to_dict() for eq in self.equipment])
        out["events"] = [ev.to_dict() for ev in self.events]
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, expected_standard: EdiStandard | None = None
    ) -> Result[ShipmentStatus, CanonicalMappingError]:
        std_res = resolve_multi_standard(
            raw, document_type=cls.DOCUMENT_TYPE, expected_standard=expected_standard
        )
        if std_res.is_err:
            return Result.fail(std_res.unwrap_err())
        target_std = std_res.unwrap()

        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=target_std,
            expected_transaction_type=_STANDARD_TO_TXN[target_std],
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        ship_res = req_str(
            raw, "shipment_id", document_type=cls.DOCUMENT_TYPE, field_path="shipment_id"
        )
        if ship_res.is_err:
            return Result.fail(ship_res.unwrap_err())

        events_res = cls._parse_events(raw)
        if events_res.is_err:
            return Result.fail(events_res.unwrap_err())

        children_res = cls._parse_children(raw)
        if children_res.is_err:
            return Result.fail(children_res.unwrap_err())
        refs, dates, notes, marks, parties, legs, equipment = children_res.unwrap()

        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                shipment_id=ship_res.unwrap(),
                reference_id=opt_str(raw, "reference_id"),
                carrier_scac=opt_str(raw, "carrier_scac"),
                message_function=opt_str(raw, "message_function"),
                document_number=opt_str(raw, "document_number"),
                references=refs,
                dates=dates,
                notes=notes,
                marks=marks,
                parties=parties,
                transport_legs=legs,
                equipment=equipment,
                events=events_res.unwrap(),
            )
        )

    @classmethod
    def _parse_events(
        cls, raw: JsonDict
    ) -> Result[tuple[ShipmentStatusEvent, ...], CanonicalMappingError]:
        events_raw = raw.get("events")
        if not isinstance(events_raw, list) or not events_raw:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="events", document_type=cls.DOCUMENT_TYPE
                )
            )
        events: list[ShipmentStatusEvent] = []
        for idx, ev_item in enumerate(events_raw):
            if not isinstance(ev_item, dict):
                return Result.fail(
                    CanonicalMappingError.missing_field(
                        field_path=f"events[{idx}]", document_type=cls.DOCUMENT_TYPE
                    )
                )
            ev_res = ShipmentStatusEvent.from_dict(ev_item, index=idx)
            if ev_res.is_err:
                return Result.fail(ev_res.unwrap_err())
            events.append(ev_res.unwrap())
        return Result.ok(tuple(events))

    @classmethod
    def _parse_children(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Note, ...],
            tuple[str, ...],
            tuple[Party, ...],
            tuple[TransportRouteLeg, ...],
            tuple[EquipmentRef, ...],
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
        marks_res = parse_optional_str_list(
            raw, "marks", document_type=cls.DOCUMENT_TYPE, field_path="marks"
        )
        if marks_res.is_err:
            return Result.fail(marks_res.unwrap_err())
        parties_res = parse_dict_list(
            raw,
            "parties",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: Party.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"parties[{idx}]"
            ),
        )
        if parties_res.is_err:
            return Result.fail(parties_res.unwrap_err())
        legs_res = parse_dict_list(
            raw,
            "transport_legs",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, _idx: TransportRouteLeg.from_dict(item),
        )
        if legs_res.is_err:
            return Result.fail(legs_res.unwrap_err())
        equip_res = parse_dict_list(
            raw,
            "equipment",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: EquipmentRef.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"equipment[{idx}]"
            ),
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        return Result.ok(
            (
                refs_res.unwrap(),
                dates_res.unwrap(),
                notes_res.unwrap(),
                marks_res.unwrap(),
                parties_res.unwrap(),
                legs_res.unwrap(),
                equip_res.unwrap(),
            )
        )
