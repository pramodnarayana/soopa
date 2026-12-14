"""Shared pure-domain X12 AST segment parsing & encoding helpers for canonical mappers."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    Address,
    ContactInfo,
    DateEvent,
    EquipmentRef,
    LocationIdentification,
    Note,
    Party,
    Reference,
    VolumeQuantity,
    WeightQuantity,
    format_compact_number,
    format_iso_date,
    format_iso_time,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
    unformat_x12_time,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import (
    CONTACT_CHANNELS,
    CONTACT_ROLES,
    DATE_EVENTS,
    EQUIPMENT_TYPES,
    LOCATION_ID_TYPES,
    PARTY_ROLES,
    REFERENCE_TYPES,
    TIME_QUALIFIERS,
    TIMEZONES,
    VOLUME_UNITS,
    WEIGHT_TYPES,
    WEIGHT_UNITS,
)

__all__ = [
    "build_volume",
    "build_weight",
    "collect_date_events",
    "collect_dtm_segments",
    "collect_equipment_refs",
    "collect_notes",
    "collect_parties",
    "collect_ref_segments",
    "collect_references",
    "date_events_to_bots",
    "dtm_segments_to_bots",
    "equipment_ref_from_n7_loop",
    "equipment_ref_to_bots",
    "equipment_ref_to_n7_dict",
    "notes_to_k1",
    "notes_to_nte",
    "party_to_bots",
    "put_if",
    "ref_segments_to_bots",
    "references_to_l11",
    "references_to_n9",
    "resolve_x12_version_family",
]


def resolve_x12_version_family(
    version: str | None,
    *,
    document_type: str,
) -> Result[str, CanonicalMappingError]:
    """Resolve X12 version family ('003' or '004') and fail explicitly on unknown versions."""
    if version is None:
        return Result.ok("004")
    cleaned = version.strip()
    if cleaned.startswith("003"):
        return Result.ok("003")
    if cleaned.startswith(("004", "005", "006")):
        return Result.ok("004")
    return Result.fail(
        CanonicalMappingError.invalid_schema(
            message=f"Unsupported X12 standard_version '{version}' for '{document_type}'.",
            details={
                "field_path": "standard_version",
                "standard_version": version,
                "document_type": document_type,
            },
        )
    )


def put_if(target: JsonDict, key: str, value: JsonValue | None) -> None:
    """Assign key in target only when value is not None."""
    if value is not None:
        target[key] = value


def build_weight(
    seg: JsonDict,
    *,
    value_key: str,
    unit_key: str,
    type_key: str | None = None,
    default_unit_code: str | None = None,
) -> WeightQuantity | None:
    """Build WeightQuantity from X12 wire element keys."""
    val = opt_float(seg, value_key)
    if val is None:
        return None
    unit_code = opt_str(seg, unit_key) or default_unit_code
    if unit_code is None:
        return None
    type_code = opt_str(seg, type_key) if type_key else None
    return WeightQuantity(
        value=val,
        unit=WEIGHT_UNITS.to_label(unit_code),
        type=WEIGHT_TYPES.to_label(type_code) if type_code else None,
    )


def build_volume(
    seg: JsonDict,
    *,
    value_key: str,
    unit_key: str,
) -> VolumeQuantity | None:
    """Build VolumeQuantity from X12 wire element keys."""
    val = opt_float(seg, value_key)
    if val is None:
        return None
    unit_code = opt_str(seg, unit_key)
    return VolumeQuantity(
        value=val,
        unit=VOLUME_UNITS.to_label(unit_code) if unit_code else None,
    )


def collect_references(container: JsonDict) -> list[Reference]:
    """Collect Reference items from N9 and L11 X12 AST segments."""
    refs: list[Reference] = []
    for item in opt_dict_list(container, "N9"):
        code = opt_str(item, "N901") or ""
        val = opt_str(item, "N902") or ""
        if code and val:
            refs.append(
                Reference(
                    type=REFERENCE_TYPES.to_label(code),
                    value=val,
                    description=opt_str(item, "N903"),
                )
            )
    for item in opt_dict_list(container, "L11"):
        val = opt_str(item, "L1101") or ""
        code = opt_str(item, "L1102") or ""
        if code and val:
            refs.append(
                Reference(
                    type=REFERENCE_TYPES.to_label(code),
                    value=val,
                    description=opt_str(item, "L1103"),
                )
            )
    return refs


def references_to_n9(refs: tuple[Reference, ...]) -> list[JsonValue]:
    """Encode Reference items into X12 `N9` AST dicts."""
    rows: list[JsonValue] = []
    for ref in refs:
        row: JsonDict = {"N901": REFERENCE_TYPES.to_code(ref.type), "N902": ref.value}
        put_if(row, "N903", ref.description)
        rows.append(row)
    return rows


def references_to_l11(refs: tuple[Reference, ...]) -> list[JsonValue]:
    """Encode Reference items into X12 `L11` AST dicts."""
    rows: list[JsonValue] = []
    for ref in refs:
        row: JsonDict = {"L1101": ref.value, "L1102": REFERENCE_TYPES.to_code(ref.type)}
        put_if(row, "L1103", ref.description)
        rows.append(row)
    return rows


def collect_notes(container: JsonDict) -> list[Note]:
    """Collect Note items from K1 and NTE X12 AST segments."""
    notes: list[Note] = []
    for item in opt_dict_list(container, "K1"):
        parts = [opt_str(item, "K101"), opt_str(item, "K102")]
        joined = " ".join(p for p in parts if p)
        if joined:
            notes.append(Note(text=joined))
    for item in opt_dict_list(container, "NTE"):
        text_val = opt_str(item, "NTE02")
        if text_val:
            notes.append(Note(text=text_val, type=opt_str(item, "NTE01")))
    return notes


def notes_to_k1(notes: tuple[Note, ...]) -> list[JsonValue]:
    """Encode Note items into X12 `K1` AST dicts."""
    return [{"K101": note.text} for note in notes]


def notes_to_nte(notes: tuple[Note, ...]) -> list[JsonValue]:
    """Encode Note items into X12 `NTE` AST dicts."""
    rows: list[JsonValue] = []
    for note in notes:
        row: JsonDict = {"NTE02": note.text}
        put_if(row, "NTE01", note.type)
        rows.append(row)
    return rows


def collect_date_events(container: JsonDict) -> list[DateEvent]:
    """Collect DateEvent items from X12 `G62` AST segments."""
    events: list[DateEvent] = []
    for item in opt_dict_list(container, "G62"):
        event_code = opt_str(item, "G6201")
        if not event_code:
            continue
        time_code = opt_str(item, "G6203")
        tz_code = opt_str(item, "G6205")
        events.append(
            DateEvent(
                event=DATE_EVENTS.to_label(event_code),
                date=format_iso_date(opt_str(item, "G6202")),
                time=format_iso_time(opt_str(item, "G6204")),
                time_type=TIME_QUALIFIERS.to_label(time_code) if time_code else None,
                timezone=TIMEZONES.to_label(tz_code) if tz_code else None,
            )
        )
    return events


def date_events_to_bots(events: tuple[DateEvent, ...]) -> list[JsonValue]:
    """Encode DateEvent items into X12 `G62` AST dicts."""
    rows: list[JsonValue] = []
    for ev in events:
        g62: JsonDict = {"G6201": DATE_EVENTS.to_code(ev.event)}
        put_if(g62, "G6202", unformat_x12_date(ev.date))
        put_if(g62, "G6203", TIME_QUALIFIERS.to_code(ev.time_type) if ev.time_type else None)
        put_if(g62, "G6204", unformat_x12_time(ev.time))
        put_if(g62, "G6205", TIMEZONES.to_code(ev.timezone) if ev.timezone else None)
        rows.append(g62)
    return rows


def collect_ref_segments(container: JsonDict) -> list[Reference]:
    """Collect Reference items from X12 `REF` AST segments (`REF01`/`REF02`/`REF03`)."""
    refs: list[Reference] = []
    for item in opt_dict_list(container, "REF"):
        code = opt_str(item, "REF01")
        val = opt_str(item, "REF02")
        if code and val:
            refs.append(
                Reference(
                    type=REFERENCE_TYPES.to_label(code),
                    value=val,
                    description=opt_str(item, "REF03"),
                )
            )
    return refs


def ref_segments_to_bots(refs: tuple[Reference, ...]) -> list[JsonValue]:
    """Encode Reference items into X12 `REF` AST dicts."""
    rows: list[JsonValue] = []
    for ref in refs:
        row: JsonDict = {"REF01": REFERENCE_TYPES.to_code(ref.type), "REF02": ref.value}
        put_if(row, "REF03", ref.description)
        rows.append(row)
    return rows


def collect_dtm_segments(container: JsonDict) -> list[DateEvent]:
    """Collect DateEvent items from X12 `DTM` AST segments (`DTM01`..`DTM04`)."""
    events: list[DateEvent] = []
    for item in opt_dict_list(container, "DTM"):
        code = opt_str(item, "DTM01")
        if not code:
            continue
        tz_code = opt_str(item, "DTM04")
        events.append(
            DateEvent(
                event=DATE_EVENTS.to_label(code),
                date=format_iso_date(opt_str(item, "DTM02")),
                time=format_iso_time(opt_str(item, "DTM03")),
                timezone=TIMEZONES.to_label(tz_code) if tz_code else None,
            )
        )
    return events


def dtm_segments_to_bots(events: tuple[DateEvent, ...]) -> list[JsonValue]:
    """Encode DateEvent items into X12 `DTM` AST dicts."""
    rows: list[JsonValue] = []
    for ev in events:
        row: JsonDict = {"DTM01": DATE_EVENTS.to_code(ev.event)}
        put_if(row, "DTM02", unformat_x12_date(ev.date))
        put_if(row, "DTM03", unformat_x12_time(ev.time))
        put_if(row, "DTM04", TIMEZONES.to_code(ev.timezone) if ev.timezone else None)
        rows.append(row)
    return rows


def _parse_party_address(loop_item: JsonDict) -> Address | None:
    address_lines: list[str] = []
    for n3 in opt_dict_list(loop_item, "N3"):
        for line_key in ("N301", "N302"):
            line_val = opt_str(n3, line_key)
            if line_val:
                address_lines.append(line_val)

    n4 = opt_dict(loop_item, "N4")
    if not address_lines and not n4:
        return None

    return Address(
        lines=tuple(address_lines),
        city=opt_str(n4, "N401"),
        state=opt_str(n4, "N402"),
        postal_code=opt_str(n4, "N403"),
        country=opt_str(n4, "N404"),
    )


def _parse_party_contacts(loop_item: JsonDict) -> tuple[ContactInfo, ...]:
    contacts: list[ContactInfo] = []
    for g61 in opt_dict_list(loop_item, "G61"):
        fn_code = opt_str(g61, "G6101")
        if not fn_code:
            continue
        chan_code = opt_str(g61, "G6103")
        contacts.append(
            ContactInfo(
                role=CONTACT_ROLES.to_label(fn_code),
                name=opt_str(g61, "G6102"),
                channel=CONTACT_CHANNELS.to_label(chan_code) if chan_code else None,
                value=opt_str(g61, "G6104"),
            )
        )
    return tuple(contacts)


def parse_party(loop_item: JsonDict) -> Party | None:
    """Parse a single `loop_N1` / `N1` dict into a canonical Party."""
    n1 = opt_dict(loop_item, "N1")
    role_code = opt_str(n1, "N101")
    if not role_code:
        return None

    id_val = opt_str(n1, "N104")
    id_type_code = opt_str(n1, "N103")
    identification = (
        LocationIdentification(
            type=LOCATION_ID_TYPES.to_label(id_type_code) if id_type_code else None,
            value=id_val,
        )
        if id_val is not None
        else None
    )
    return Party(
        role=PARTY_ROLES.to_label(role_code),
        name=opt_str(n1, "N102"),
        identification=identification,
        address=_parse_party_address(loop_item),
        contacts=_parse_party_contacts(loop_item),
    )


def collect_parties(container: JsonDict) -> list[Party]:
    """Collect Party objects from both `loop_N1` and bare leaf `N1` segments."""
    parties: list[Party] = []
    for item in opt_loop_or_segment_list(container, "N1"):
        parsed = parse_party(item)
        if parsed is not None:
            parties.append(parsed)
    return parties


def _encode_n3_rows(lines: tuple[str, ...]) -> list[JsonDict]:
    n3_rows: list[JsonDict] = []
    idx = 0
    while idx < len(lines):
        row: JsonDict = {"N301": lines[idx]}
        if idx + 1 < len(lines):
            row["N302"] = lines[idx + 1]
        n3_rows.append(row)
        idx += 2
    return n3_rows


def party_to_bots(party: Party) -> JsonDict:
    """Encode a canonical Party into an X12 `loop_N1` AST dict."""
    n1: JsonDict = {"N101": PARTY_ROLES.to_code(party.role)}
    put_if(n1, "N102", party.name)
    if party.identification is not None:
        put_if(
            n1,
            "N103",
            LOCATION_ID_TYPES.to_code(party.identification.type)
            if party.identification.type
            else None,
        )
        n1["N104"] = party.identification.value

    out: JsonDict = {"N1": n1}
    if party.address is not None:
        if party.address.lines:
            out["N3"] = list(_encode_n3_rows(party.address.lines))
        n4: JsonDict = {}
        put_if(n4, "N401", party.address.city)
        put_if(n4, "N402", party.address.state)
        put_if(n4, "N403", party.address.postal_code)
        put_if(n4, "N404", party.address.country)
        if n4:
            out["N4"] = n4
    if party.contacts:
        g61_rows: list[JsonValue] = []
        for contact in party.contacts:
            g61: JsonDict = {"G6101": CONTACT_ROLES.to_code(contact.role)}
            put_if(g61, "G6102", contact.name)
            put_if(
                g61,
                "G6103",
                CONTACT_CHANNELS.to_code(contact.channel) if contact.channel else None,
            )
            put_if(g61, "G6104", contact.value)
            g61_rows.append(g61)
        out["G61"] = g61_rows
    return out


def equipment_ref_from_n7_loop(n7_loop: JsonDict) -> EquipmentRef | None:
    """Parse an X12 `loop_N7` / `N7` dict (plus optional `M7` seals) into EquipmentRef."""
    n7 = opt_dict(n7_loop, "N7")
    if not n7 and "N702" in n7_loop:
        n7 = n7_loop
    number = opt_str(n7, "N702")
    if not number:
        return None
    seals: list[str] = []
    for m7 in opt_dict_list(n7_loop, "M7"):
        for key in ("M701", "M702", "M703", "M704"):
            val = opt_str(m7, key)
            if val:
                seals.append(val)
    type_code = opt_str(n7, "N711")
    return EquipmentRef(
        initial=opt_str(n7, "N701"),
        number=number,
        weight=build_weight(
            n7,
            value_key="N703",
            unit_key="N717",
            type_key="N704",
            default_unit_code="L",
        ),
        volume=build_volume(n7, value_key="N708", unit_key="N709"),
        equipment_type=EQUIPMENT_TYPES.to_label(type_code) if type_code else None,
        owner_scac=opt_str(n7, "N712"),
        length=opt_float(n7, "N715"),
        seal_numbers=tuple(seals),
    )


def collect_equipment_refs(container: JsonDict) -> list[EquipmentRef]:
    """Collect EquipmentRef items from both `loop_N7` and bare `N7` segments."""
    equipment: list[EquipmentRef] = []
    for n7_loop in opt_loop_or_segment_list(container, "N7"):
        parsed = equipment_ref_from_n7_loop(n7_loop)
        if parsed is not None:
            equipment.append(parsed)
    return equipment


def equipment_ref_to_n7_dict(equip: EquipmentRef) -> JsonDict:
    """Encode EquipmentRef attributes into a flat X12 `N7` segment dict."""
    n7: JsonDict = {"N702": equip.number}
    put_if(n7, "N701", equip.initial)
    if equip.weight is not None:
        n7["N703"] = format_compact_number(equip.weight.value)
        put_if(
            n7,
            "N704",
            WEIGHT_TYPES.to_code(equip.weight.type) if equip.weight.type else None,
        )
        n7["N717"] = WEIGHT_UNITS.to_code(equip.weight.unit)
    if equip.volume is not None:
        n7["N708"] = format_compact_number(equip.volume.value)
        put_if(
            n7,
            "N709",
            VOLUME_UNITS.to_code(equip.volume.unit) if equip.volume.unit else None,
        )
    put_if(
        n7,
        "N711",
        EQUIPMENT_TYPES.to_code(equip.equipment_type) if equip.equipment_type else None,
    )
    put_if(n7, "N712", equip.owner_scac)
    if equip.length is not None:
        n7["N715"] = format_compact_number(equip.length)
    return n7


def equipment_ref_to_bots(equip: EquipmentRef) -> JsonDict:
    """Encode EquipmentRef into an X12 `loop_N7` AST dict (`N7` + optional `M7`)."""
    out: JsonDict = {"N7": equipment_ref_to_n7_dict(equip)}
    if equip.seal_numbers:
        m7_rows: list[JsonValue] = []
        idx = 0
        while idx < len(equip.seal_numbers):
            m7: JsonDict = {}
            for offset, key in enumerate(("M701", "M702", "M703", "M704")):
                if idx + offset < len(equip.seal_numbers):
                    m7[key] = equip.seal_numbers[idx + offset]
            m7_rows.append(m7)
            idx += 4
        out["M7"] = m7_rows
    return out
