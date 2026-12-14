"""Bidirectional Canonical Mapper for ANSI X12 214 (Motor Carrier Shipment Status)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    EquipmentRef,
    TransportRouteLeg,
    format_compact_number,
    format_iso_date,
    format_iso_time,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
    unformat_x12_time,
)
from edi.domain.canonical.mappers._x12_common import (
    build_volume,
    build_weight,
    collect_notes,
    collect_parties,
    collect_references,
    notes_to_k1,
    party_to_bots,
    put_if,
    references_to_l11,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.shipment_status import (
    LadingException,
    ShipmentStatus,
    ShipmentStatusEvent,
)
from edi.domain.canonical.x12_codes import (
    APPOINTMENT_STATUS_CODES,
    PACKAGING_TYPES,
    SHIPMENT_STATUS_EVENTS,
    SHIPMENT_STATUS_REASONS,
    TIMEZONES,
    TRANSPORT_METHODS,
    VOLUME_UNITS,
    WEIGHT_TYPES,
    WEIGHT_UNITS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12ShipmentStatus214Mapper"]

_TRANSACTION_TYPE = "214"


def _collect_man_marks(container: JsonDict) -> list[str]:
    marks: list[str] = []
    for man in opt_dict_list(container, "MAN"):
        val = opt_str(man, "MAN02") or opt_str(man, "MAN01")
        if val:
            marks.append(val)
    return marks


def _parse_ms2_equipment(ms2: JsonDict) -> EquipmentRef | None:
    if not ms2:
        return None
    number = opt_str(ms2, "MS202")
    if not number:
        return None
    type_code = opt_str(ms2, "MS203")
    return EquipmentRef(
        initial=opt_str(ms2, "MS204"),
        number=number,
        owner_scac=opt_str(ms2, "MS201"),
        equipment_type=type_code,
    )


def _ms2_to_bots(eq: EquipmentRef) -> JsonDict:
    ms2: JsonDict = {"MS202": eq.number}
    put_if(ms2, "MS201", eq.owner_scac)
    put_if(ms2, "MS203", eq.equipment_type)
    put_if(ms2, "MS204", eq.initial)
    return ms2


def _parse_q7_exceptions(container: JsonDict) -> list[LadingException]:
    items: list[LadingException] = []
    for q7 in opt_dict_list(container, "Q7"):
        exc = opt_str(q7, "Q701")
        if not exc:
            continue
        pkg_code = opt_str(q7, "Q702")
        items.append(
            LadingException(
                exception_type=exc,
                packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
                quantity=opt_float(q7, "Q703"),
            )
        )
    return items


def _collect_ms3_legs(container: JsonDict) -> list[TransportRouteLeg]:
    legs: list[TransportRouteLeg] = []
    for ms3 in opt_dict_list(container, "MS3"):
        scac = opt_str(ms3, "MS301")
        seq = opt_str(ms3, "MS302")
        if not scac:
            continue
        tm_code = opt_str(ms3, "MS304")
        legs.append(
            TransportRouteLeg(
                sequence=seq or "1",
                carrier_scac=scac,
                routing_method=TRANSPORT_METHODS.to_label(tm_code) if tm_code else None,
                city=opt_str(ms3, "MS303"),
                state=opt_str(ms3, "MS305"),
            )
        )
    return legs


def _parse_at7_event(
    at7_loop: JsonDict,
    *,
    lx_loop: JsonDict,
    seq: int | None,
    document_type: str,
    field_path: str,
) -> Result[ShipmentStatusEvent, CanonicalMappingError]:
    at7 = opt_dict(at7_loop, "AT7")
    status_code = opt_str(at7, "AT701")
    appt_code = opt_str(at7, "AT703")
    if status_code is not None:
        status_label = SHIPMENT_STATUS_EVENTS.to_label(status_code)
    elif appt_code is not None:
        status_label = APPOINTMENT_STATUS_CODES.to_label(appt_code)
    else:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.AT7.AT701",
                document_type=document_type,
            )
        )

    reason_code = opt_str(at7, "AT702") or opt_str(at7, "AT704")
    tz_code = opt_str(at7, "AT707")
    ms1 = opt_dict(at7_loop, "MS1")
    ms2 = opt_dict(at7_loop, "MS2")
    at8 = opt_dict(lx_loop, "AT8")
    pos = [
        po
        for prf_item in opt_loop_or_segment_list(lx_loop, "PRF")
        if (po := opt_str(opt_dict(prf_item, "PRF"), "PRF01")) is not None
    ]

    return Result.ok(
        ShipmentStatusEvent(
            sequence=seq,
            status=status_label,
            reason=SHIPMENT_STATUS_REASONS.to_label(reason_code) if reason_code else None,
            date=format_iso_date(opt_str(at7, "AT705")),
            time=format_iso_time(opt_str(at7, "AT706")),
            timezone=TIMEZONES.to_label(tz_code) if tz_code else None,
            city=opt_str(ms1, "MS101"),
            state=opt_str(ms1, "MS102"),
            country=opt_str(ms1, "MS103"),
            latitude=opt_str(ms1, "MS104"),
            longitude=opt_str(ms1, "MS105"),
            equipment=_parse_ms2_equipment(ms2),
            weight=build_weight(at8, value_key="AT803", unit_key="AT802", type_key="AT801"),
            quantity=opt_float(at8, "AT804"),
            volume=build_volume(at8, value_key="AT807", unit_key="AT806"),
            references=tuple(collect_references(lx_loop)),
            notes=tuple(collect_notes(lx_loop)),
            marks=tuple(_collect_man_marks(lx_loop)),
            exceptions=tuple(_parse_q7_exceptions(lx_loop)),
            purchase_orders=tuple(pos),
        )
    )


def _encode_at7_loop(
    event: ShipmentStatusEvent, *, index: int
) -> Result[JsonDict, CanonicalMappingError]:
    at7: JsonDict = {}
    if SHIPMENT_STATUS_EVENTS.is_known(event.status):
        at7["AT701"] = SHIPMENT_STATUS_EVENTS.to_code(event.status)
    elif APPOINTMENT_STATUS_CODES.is_known(event.status):
        at7["AT703"] = APPOINTMENT_STATUS_CODES.to_code(event.status)
    else:
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Unsupported X12 214 status '{event.status}' at 'events[{index}].status'.",
                details={
                    "field_path": f"events[{index}].status",
                    "document_type": ShipmentStatus.DOCUMENT_TYPE,
                },
            )
        )
    if event.reason:
        if not SHIPMENT_STATUS_REASONS.is_known(event.reason):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported X12 214 reason '{event.reason}' at 'events[{index}].reason'."
                    ),
                    details={
                        "field_path": f"events[{index}].reason",
                        "document_type": ShipmentStatus.DOCUMENT_TYPE,
                    },
                )
            )
        reason_field = "AT702" if "AT701" in at7 else "AT704"
        at7[reason_field] = SHIPMENT_STATUS_REASONS.to_code(event.reason)
    put_if(at7, "AT705", unformat_x12_date(event.date))
    put_if(at7, "AT706", unformat_x12_time(event.time))
    put_if(at7, "AT707", TIMEZONES.to_code(event.timezone) if event.timezone else None)

    at7_entry: JsonDict = {"AT7": at7}
    ms1: JsonDict = {}
    put_if(ms1, "MS101", event.city)
    put_if(ms1, "MS102", event.state)
    put_if(ms1, "MS103", event.country)
    put_if(ms1, "MS104", event.latitude)
    put_if(ms1, "MS105", event.longitude)
    if ms1:
        at7_entry["MS1"] = ms1
    if event.equipment is not None:
        at7_entry["MS2"] = _ms2_to_bots(event.equipment)
    return Result.ok(at7_entry)


def _encode_event_at8(event: ShipmentStatusEvent) -> JsonDict:
    at8: JsonDict = {}
    if event.weight is not None:
        put_if(
            at8,
            "AT801",
            WEIGHT_TYPES.to_code(event.weight.type) if event.weight.type else None,
        )
        at8["AT802"] = WEIGHT_UNITS.to_code(event.weight.unit)
        at8["AT803"] = format_compact_number(event.weight.value)
    if event.quantity is not None:
        at8["AT804"] = format_compact_number(event.quantity)
    if event.volume is not None:
        put_if(
            at8,
            "AT806",
            VOLUME_UNITS.to_code(event.volume.unit) if event.volume.unit else None,
        )
        at8["AT807"] = format_compact_number(event.volume.value)
    return at8


def _event_to_lx_loop(
    event: ShipmentStatusEvent, *, fallback_seq: int, index: int
) -> Result[JsonDict, CanonicalMappingError]:
    at7_res = _encode_at7_loop(event, index=index)
    if at7_res.is_err:
        return Result.fail(at7_res.unwrap_err())

    lx_entry: JsonDict = {
        "LX": {"LX01": str(event.sequence or fallback_seq)},
        "loop_AT7": [at7_res.unwrap()],
    }
    if event.references:
        lx_entry["L11"] = references_to_l11(event.references)
    if event.marks:
        lx_entry["MAN"] = [{"MAN01": "GM", "MAN02": m} for m in event.marks]
    if event.exceptions:
        q7_rows: list[JsonValue] = []
        for exc in event.exceptions:
            q7: JsonDict = {"Q701": exc.exception_type}
            put_if(
                q7,
                "Q702",
                PACKAGING_TYPES.to_code(exc.packaging) if exc.packaging else None,
            )
            if exc.quantity is not None:
                q7["Q703"] = format_compact_number(exc.quantity)
            q7_rows.append(q7)
        lx_entry["Q7"] = q7_rows
    if event.notes:
        lx_entry["K1"] = notes_to_k1(event.notes)

    at8 = _encode_event_at8(event)
    if at8:
        lx_entry["AT8"] = at8
    if event.purchase_orders:
        lx_entry["loop_PRF"] = [{"PRF": {"PRF01": po}} for po in event.purchase_orders]
    return Result.ok(lx_entry)


class X12ShipmentStatus214Mapper:
    """Bidirectional pure domain mapper for X12 214 <-> ShipmentStatus."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = _TRANSACTION_TYPE
    document_type: str = ShipmentStatus.DOCUMENT_TYPE
    schema_version: str = ShipmentStatus.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 214 AST dict into a canonical ShipmentStatus document."""
        b10 = opt_dict(ast_dict, "B10")
        shipment_id = opt_str(b10, "B1002")
        if shipment_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B10.B1002",
                    document_type=self.document_type,
                )
            )

        events: list[ShipmentStatusEvent] = []
        lx_items = opt_loop_or_segment_list(ast_dict, "LX")
        for lx_idx, lx_item in enumerate(lx_items):
            lx_seg = opt_dict(lx_item, "LX")
            seq = opt_int(lx_seg, "LX01") or (lx_idx + 1)
            for at7_idx, at7_item in enumerate(opt_loop_or_segment_list(lx_item, "AT7")):
                ev_res = _parse_at7_event(
                    at7_item,
                    lx_loop=lx_item,
                    seq=seq,
                    document_type=self.document_type,
                    field_path=f"loop_LX[{lx_idx}].loop_AT7[{at7_idx}]",
                )
                if ev_res.is_err:
                    return Result.fail(ev_res.unwrap_err())
                events.append(ev_res.unwrap())

        if not events:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="loop_LX.AT7",
                    document_type=self.document_type,
                )
            )

        doc = ShipmentStatus(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            shipment_id=shipment_id,
            reference_id=opt_str(b10, "B1001"),
            carrier_scac=opt_str(b10, "B1003"),
            references=tuple(collect_references(ast_dict)),
            notes=tuple(collect_notes(ast_dict)),
            marks=tuple(_collect_man_marks(ast_dict)),
            parties=tuple(collect_parties(ast_dict)),
            transport_legs=tuple(_collect_ms3_legs(ast_dict)),
            events=tuple(events),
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
        """Validate a Business JSON payload against X12 214 ShipmentStatus schema rules."""
        doc_res = ShipmentStatus.from_dict(business_payload, expected_standard=self.standard)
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
        """Convert a canonical ShipmentStatus payload back into Bots X12 214 AST."""
        doc_res = ShipmentStatus.from_dict(business_payload, expected_standard=self.standard)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        b10: JsonDict = {"B1002": doc.shipment_id}
        put_if(b10, "B1001", doc.reference_id or doc.shipment_id)
        put_if(b10, "B1003", doc.carrier_scac)
        ast_out: JsonDict = {"B10": b10}
        _populate_214_headers(doc, ast_out)

        lx_loops: list[JsonValue] = []
        for idx, ev in enumerate(doc.events):
            lx_res = _event_to_lx_loop(ev, fallback_seq=idx + 1, index=idx)
            if lx_res.is_err:
                return Result.fail(lx_res.unwrap_err())
            lx_loops.append(lx_res.unwrap())
        ast_out["loop_LX"] = lx_loops
        return Result.ok(ast_out)


def _populate_214_headers(doc: ShipmentStatus, ast_out: JsonDict) -> None:
    if doc.references:
        ast_out["L11"] = references_to_l11(doc.references)
    if doc.marks:
        ast_out["MAN"] = [{"MAN01": "GM", "MAN02": m} for m in doc.marks]
    if doc.notes:
        ast_out["K1"] = notes_to_k1(doc.notes)
    if doc.parties:
        ast_out["loop_N1"] = [party_to_bots(p) for p in doc.parties]
    if doc.transport_legs:
        ms3_rows = _ms3_legs_to_bots(doc.transport_legs)
        if ms3_rows:
            ast_out["MS3"] = ms3_rows


def _ms3_legs_to_bots(legs: tuple[TransportRouteLeg, ...]) -> list[JsonValue]:
    ms3_rows: list[JsonValue] = []
    for leg in legs:
        if leg.carrier_scac is None:
            continue
        ms3: JsonDict = {"MS301": leg.carrier_scac, "MS302": leg.sequence or "1"}
        put_if(ms3, "MS303", leg.city)
        put_if(
            ms3,
            "MS304",
            TRANSPORT_METHODS.to_code(leg.routing_method) if leg.routing_method else None,
        )
        put_if(ms3, "MS305", leg.state)
        ms3_rows.append(ms3)
    return ms3_rows
