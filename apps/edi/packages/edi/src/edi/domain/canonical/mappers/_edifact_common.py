"""Shared pure-domain EDIFACT AST segment parsing & encoding helpers."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.edifact_codes import (
    EDIFACT_CONTACT_CHANNELS,
    EDIFACT_CONTACT_ROLES,
    EDIFACT_DATE_EVENTS,
    EDIFACT_EQUIPMENT_QUALIFIERS,
    EDIFACT_MESSAGE_FUNCTIONS,
    EDIFACT_PARTY_ROLES,
    EDIFACT_REFERENCE_TYPES,
    EDIFACT_TEXT_SUBJECTS,
    EDIFACT_TRANSPORT_MODES,
    EDIFACT_UNIT_CODES,
)
from edi.domain.canonical.envelope import (
    Address,
    ContactInfo,
    DateEvent,
    EquipmentRef,
    LocationIdentification,
    MeasureQuantity,
    Note,
    Party,
    Reference,
    TransportRouteLeg,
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
from edi.domain.canonical.mappers._x12_common import put_if
from edi.domain.canonical.outcome import CanonicalMappingError

__all__ = [
    "bgm_document_number",
    "bgm_function_label",
    "collect_dtm_events",
    "collect_eqd_equipment",
    "collect_ftx_notes",
    "collect_nad_parties",
    "collect_rff_references",
    "collect_tdt_legs",
    "dtm_events_to_bots",
    "encode_bgm",
    "eqd_to_bots",
    "ftx_notes_to_bots",
    "mea_quantity_to_bots",
    "nad_party_to_bots",
    "parse_edifact_dtm_datetime",
    "parse_mea_quantity",
    "resolve_edifact_version_family",
    "rff_references_to_bots",
    "tdt_leg_to_bots",
]


def resolve_edifact_version_family(
    version: str | None,
    *,
    document_type: str,
) -> Result[str, CanonicalMappingError]:
    """Validate and resolve EDIFACT version directory family ('D96A' vs 'D01B+')."""
    if version is None:
        return Result.ok("D01B")
    cleaned = version.strip().upper()
    if cleaned in {
        "D93A",
        "D94A",
        "D94B",
        "D95A",
        "D95B",
        "D96A",
        "D96B",
        "D97A",
        "D97B",
        "D98A",
        "D98B",
        "D99A",
        "D99B",
    }:
        return Result.ok("D96A")
    if (
        cleaned.startswith("D")
        and len(cleaned) == 4
        and cleaned[1:3].isdigit()
        and cleaned[3] in {"A", "B", "C"}
    ):
        return Result.ok("D01B")
    return Result.fail(
        CanonicalMappingError.invalid_schema(
            message=f"Unsupported EDIFACT standard_version '{version}' for '{document_type}'.",
            details={
                "field_path": "standard_version",
                "standard_version": version,
                "document_type": document_type,
            },
        )
    )


def bgm_document_number(bgm: JsonDict) -> str | None:
    """Extract BGM document number across D96A (`1004`) and D01B (`C106.1004`)."""
    return opt_str(bgm, "C106.1004") or opt_str(bgm, "1004")


def bgm_function_label(bgm: JsonDict) -> str | None:
    """Extract human-readable BGM 1225 message function label."""
    code = opt_str(bgm, "1225")
    return EDIFACT_MESSAGE_FUNCTIONS.to_label(code) if code else None


def encode_bgm(
    *,
    doc_code: str,
    doc_number: str,
    function_label: str | None,
    version_family: str,
) -> JsonDict:
    """Encode EDIFACT BGM segment respecting D96A (`1004`) vs D01B (`C106.1004`)."""
    bgm: JsonDict = {"C002.1001": doc_code}
    if version_family == "D96A":
        bgm["1004"] = doc_number
    else:
        bgm["C106.1004"] = doc_number
    if function_label:
        put_if(bgm, "1225", EDIFACT_MESSAGE_FUNCTIONS.to_code(function_label))
    return bgm


def parse_edifact_dtm_datetime(dtm: JsonDict) -> tuple[str | None, str | None]:
    """Parse EDIFACT `DTM` value according to format qualifier (`C507.2379`)."""
    raw_val = opt_str(dtm, "C507.2380")
    if raw_val is None:
        return None, None
    fmt = opt_str(dtm, "C507.2379") or ("203" if len(raw_val) == 12 else "102")
    if fmt == "102" and len(raw_val) == 8 and raw_val.isdigit():
        return format_iso_date(raw_val), None
    if fmt in {"203", "204"} and len(raw_val) >= 12 and raw_val[:12].isdigit():
        return format_iso_date(raw_val[:8]), format_iso_time(raw_val[8:12])
    if len(raw_val) == 6 and raw_val.isdigit():
        return format_iso_date(f"20{raw_val}"), None
    return format_iso_date(raw_val), None


def collect_dtm_events(container: JsonDict) -> list[DateEvent]:
    """Collect DateEvent items from EDIFACT `DTM` segments."""
    events: list[DateEvent] = []
    for dtm in opt_dict_list(container, "DTM"):
        qual = opt_str(dtm, "C507.2005")
        if not qual:
            continue
        iso_date, iso_time = parse_edifact_dtm_datetime(dtm)
        events.append(
            DateEvent(
                event=EDIFACT_DATE_EVENTS.to_label(qual),
                date=iso_date,
                time=iso_time,
            )
        )
    return events


def dtm_events_to_bots(events: tuple[DateEvent, ...]) -> list[JsonValue]:
    """Encode DateEvent items into EDIFACT `DTM` dicts."""
    rows: list[JsonValue] = []
    for ev in events:
        date_digits = unformat_x12_date(ev.date)
        time_digits = unformat_x12_time(ev.time)
        if date_digits and time_digits:
            dtm_val = f"{date_digits}{time_digits[:4]}"
            fmt = "203"
        elif date_digits:
            dtm_val = date_digits
            fmt = "102"
        else:
            continue
        rows.append(
            {
                "C507.2005": EDIFACT_DATE_EVENTS.to_code(ev.event),
                "C507.2380": dtm_val,
                "C507.2379": fmt,
            }
        )
    return rows


def collect_rff_references(container: JsonDict) -> list[Reference]:
    """Collect Reference items from EDIFACT `loop_RFF` or bare `RFF` segments."""
    refs: list[Reference] = []
    for item in opt_loop_or_segment_list(container, "RFF"):
        rff = opt_dict(item, "RFF")
        code = opt_str(rff, "C506.1153")
        val = opt_str(rff, "C506.1154")
        if code and val:
            refs.append(Reference(type=EDIFACT_REFERENCE_TYPES.to_label(code), value=val))
    return refs


def rff_references_to_bots(
    refs: tuple[Reference, ...], *, as_loop: bool = False
) -> list[JsonValue]:
    """Encode Reference items into EDIFACT `RFF` (bare or `loop_RFF`) AST dicts."""
    rows: list[JsonValue] = []
    for ref in refs:
        seg: JsonDict = {
            "C506.1153": EDIFACT_REFERENCE_TYPES.to_code(ref.type),
            "C506.1154": ref.value,
        }
        rows.append({"RFF": seg} if as_loop else seg)
    return rows


def collect_ftx_notes(container: JsonDict) -> list[Note]:
    """Collect Note items from EDIFACT `FTX` free-text segments."""
    notes: list[Note] = []
    for ftx in opt_dict_list(container, "FTX"):
        parts = [opt_str(ftx, f"C108.4440#{idx}") for idx in range(1, 6)]
        joined = " ".join(p for p in parts if p)
        if joined:
            subject_code = opt_str(ftx, "4451")
            notes.append(
                Note(
                    text=joined,
                    type=EDIFACT_TEXT_SUBJECTS.to_label(subject_code) if subject_code else None,
                )
            )
    return notes


def ftx_notes_to_bots(notes: tuple[Note, ...]) -> list[JsonValue]:
    """Encode Note items into EDIFACT `FTX` AST dicts."""
    rows: list[JsonValue] = []
    for note in notes:
        subject_code = EDIFACT_TEXT_SUBJECTS.to_code(note.type) if note.type else "AAI"
        rows.append({"4451": subject_code, "C108.4440#1": note.text})
    return rows


def _parse_edifact_contacts(loop_item: JsonDict) -> tuple[ContactInfo, ...]:
    contacts: list[ContactInfo] = []
    for cta_item in opt_loop_or_segment_list(loop_item, "CTA"):
        cta = opt_dict(cta_item, "CTA")
        role_code = opt_str(cta, "3139") or "IC"
        name = opt_str(cta, "C056.3412")
        com_rows = opt_dict_list(cta_item, "COM") or opt_dict_list(loop_item, "COM")
        if com_rows:
            for com in com_rows:
                val = opt_str(com, "C076.3148")
                chan_code = opt_str(com, "C076.3155")
                contacts.append(
                    ContactInfo(
                        role=EDIFACT_CONTACT_ROLES.to_label(role_code),
                        name=name,
                        channel=EDIFACT_CONTACT_CHANNELS.to_label(chan_code) if chan_code else None,
                        value=val,
                    )
                )
        elif name:
            contacts.append(ContactInfo(role=EDIFACT_CONTACT_ROLES.to_label(role_code), name=name))
    return tuple(contacts)


def collect_nad_parties(container: JsonDict) -> list[Party]:
    """Collect Party objects from EDIFACT `loop_NAD` or bare `NAD` segments."""
    parties: list[Party] = []
    for loop_item in opt_loop_or_segment_list(container, "NAD"):
        nad = opt_dict(loop_item, "NAD")
        role_code = opt_str(nad, "3035")
        if not role_code:
            continue
        id_val = opt_str(nad, "C082.3039")
        id_type = opt_str(nad, "C082.1131")
        identification = (
            LocationIdentification(type=id_type, value=id_val) if id_val is not None else None
        )
        name_parts = [opt_str(nad, f"C080.3036#{idx}") for idx in range(1, 6)]
        name = " ".join(p for p in name_parts if p) or None
        street_lines = tuple(
            val for idx in range(1, 5) if (val := opt_str(nad, f"C059.3042#{idx}")) is not None
        )
        city = opt_str(nad, "3164")
        state = opt_str(nad, "C819.3229")
        postal = opt_str(nad, "3251")
        country = opt_str(nad, "3207")
        address = (
            Address(lines=street_lines, city=city, state=state, postal_code=postal, country=country)
            if (street_lines or city or state or postal or country)
            else None
        )
        parties.append(
            Party(
                role=EDIFACT_PARTY_ROLES.to_label(role_code),
                name=name,
                identification=identification,
                address=address,
                contacts=_parse_edifact_contacts(loop_item),
            )
        )
    return parties


def nad_party_to_bots(party: Party) -> JsonDict:
    """Encode a canonical Party into an EDIFACT `loop_NAD` AST dict."""
    nad: JsonDict = {"3035": EDIFACT_PARTY_ROLES.to_code(party.role)}
    if party.identification is not None:
        nad["C082.3039"] = party.identification.value
        put_if(nad, "C082.1131", party.identification.type)
    put_if(nad, "C080.3036#1", party.name)
    if party.address is not None:
        for idx, line in enumerate(party.address.lines[:4], start=1):
            nad[f"C059.3042#{idx}"] = line
        put_if(nad, "3164", party.address.city)
        put_if(nad, "C819.3229", party.address.state)
        put_if(nad, "3251", party.address.postal_code)
        put_if(nad, "3207", party.address.country)
    out: JsonDict = {"NAD": nad}
    if party.contacts:
        cta_rows: list[JsonValue] = []
        for contact in party.contacts:
            cta: JsonDict = {"3139": EDIFACT_CONTACT_ROLES.to_code(contact.role)}
            put_if(cta, "C056.3412", contact.name)
            entry: JsonDict = {"CTA": cta}
            if contact.value is not None:
                com: JsonDict = {"C076.3148": contact.value}
                put_if(
                    com,
                    "C076.3155",
                    EDIFACT_CONTACT_CHANNELS.to_code(contact.channel) if contact.channel else None,
                )
                entry["COM"] = [com]
            cta_rows.append(entry)
        out["loop_CTA"] = cta_rows
    return out


def collect_tdt_legs(container: JsonDict) -> list[TransportRouteLeg]:
    """Collect TransportRouteLeg items from EDIFACT `loop_TDT` / `TDT` segments."""
    legs: list[TransportRouteLeg] = []
    for item in opt_loop_or_segment_list(container, "TDT"):
        tdt = opt_dict(item, "TDT")
        stage = opt_str(tdt, "8051")
        if not stage:
            continue
        mode_code = opt_str(tdt, "C220.8067")
        locs = opt_loop_or_segment_list(item, "LOC")
        origin: str | None = None
        dest: str | None = None
        for loc_item in locs:
            loc = opt_dict(loc_item, "LOC")
            qual = opt_str(loc, "3227")
            loc_val = opt_str(loc, "C517.3224") or opt_str(loc, "C517.3225")
            if qual in {"5", "9", "88"} and loc_val:
                origin = loc_val
            elif qual in {"7", "8", "11", "20"} and loc_val:
                dest = loc_val
        legs.append(
            TransportRouteLeg(
                sequence=stage,
                carrier_scac=opt_str(tdt, "C040.3127"),
                carrier_name=opt_str(tdt, "C040.3128"),
                routing_method=EDIFACT_TRANSPORT_MODES.to_label(mode_code) if mode_code else None,
                voyage_flight=opt_str(tdt, "8028"),
                vessel_name=opt_str(tdt, "C222.8212"),
                vessel_id=opt_str(tdt, "C222.8213"),
                origin_location=origin,
                destination_location=dest,
            )
        )
    return legs


def tdt_leg_to_bots(leg: TransportRouteLeg) -> JsonDict:
    """Encode TransportRouteLeg into an EDIFACT `loop_TDT` AST dict."""
    tdt: JsonDict = {"8051": leg.sequence or "20"}
    put_if(tdt, "8028", leg.voyage_flight)
    if leg.routing_method:
        tdt["C220.8067"] = EDIFACT_TRANSPORT_MODES.to_code(leg.routing_method)
    put_if(tdt, "C040.3127", leg.carrier_scac)
    put_if(tdt, "C040.3128", leg.carrier_name)
    put_if(tdt, "C222.8213", leg.vessel_id)
    put_if(tdt, "C222.8212", leg.vessel_name)
    out: JsonDict = {"TDT": tdt}
    loc_rows: list[JsonValue] = []
    if leg.origin_location:
        loc_rows.append({"LOC": {"3227": "9", "C517.3224": leg.origin_location}})
    if leg.destination_location:
        loc_rows.append({"LOC": {"3227": "11", "C517.3224": leg.destination_location}})
    if loc_rows:
        out["loop_LOC"] = loc_rows
    return out


def collect_eqd_equipment(container: JsonDict) -> list[EquipmentRef]:
    """Collect EquipmentRef items from EDIFACT `loop_EQD` / `EQD` segments."""
    items: list[EquipmentRef] = []
    for item in opt_loop_or_segment_list(container, "EQD"):
        eqd = opt_dict(item, "EQD")
        number = opt_str(eqd, "C237.8260")
        if not number:
            continue
        qual_code = opt_str(eqd, "8053")
        seals = [s for sel in opt_dict_list(item, "SEL") if (s := opt_str(sel, "9308")) is not None]
        items.append(
            EquipmentRef(
                number=number,
                equipment_type=opt_str(eqd, "C224.8155")
                or (EDIFACT_EQUIPMENT_QUALIFIERS.to_label(qual_code) if qual_code else None),
                seal_numbers=tuple(seals),
            )
        )
    return items


def eqd_to_bots(eq: EquipmentRef) -> JsonDict:
    """Encode EquipmentRef into an EDIFACT `loop_EQD` AST dict."""
    qual_code = (
        EDIFACT_EQUIPMENT_QUALIFIERS.to_code(eq.equipment_type)
        if eq.equipment_type and EDIFACT_EQUIPMENT_QUALIFIERS.is_known(eq.equipment_type)
        else "CN"
    )
    eqd: JsonDict = {"8053": qual_code, "C237.8260": eq.number}
    if eq.equipment_type and not EDIFACT_EQUIPMENT_QUALIFIERS.is_known(eq.equipment_type):
        eqd["C224.8155"] = eq.equipment_type
    out: JsonDict = {"EQD": eqd}
    if eq.seal_numbers:
        out["SEL"] = [{"9308": s} for s in eq.seal_numbers]
    return out


def parse_mea_quantity(mea: JsonDict) -> tuple[str, MeasureQuantity] | None:
    """Parse an EDIFACT `MEA` segment into `(attribute_purpose, MeasureQuantity)`."""
    purpose = opt_str(mea, "6311")
    dimension = opt_str(mea, "C502.6313")
    val = opt_float(mea, "C174.6314")
    if val is None or purpose is None:
        return None
    unit_code = opt_str(mea, "C174.6411")
    unit_label = EDIFACT_UNIT_CODES.to_label(unit_code) if unit_code else None
    key = dimension or purpose
    return key, MeasureQuantity(value=val, unit=unit_label, qualifier=dimension)


def mea_quantity_to_bots(
    measure: MeasureQuantity,
    *,
    purpose: str = "AAE",
    dimension: str | None = None,
    document_type: str = "shipping_instructions",
    field_path: str = "measure.unit",
) -> Result[JsonDict, CanonicalMappingError]:
    """Encode MeasureQuantity into an EDIFACT `MEA` dict."""
    mea: JsonDict = {
        "6311": purpose,
        "C174.6314": format_compact_number(measure.value),
    }
    if measure.unit is not None:
        if not EDIFACT_UNIT_CODES.is_known(measure.unit):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported EDIFACT unit '{measure.unit}' at '{field_path}'.",
                    details={"field_path": field_path, "document_type": document_type},
                )
            )
        mea["C174.6411"] = EDIFACT_UNIT_CODES.to_code(measure.unit)
    put_if(mea, "C502.6313", dimension or measure.qualifier)
    return Result.ok(mea)
