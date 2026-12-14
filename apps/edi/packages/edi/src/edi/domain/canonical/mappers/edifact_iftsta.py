"""Bidirectional Canonical Mapper for EDIFACT IFTSTA (International Multimodal Status)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.edifact_codes import (
    EDIFACT_STATUS_EVENTS,
    EDIFACT_STATUS_REASONS,
)
from edi.domain.canonical.envelope import (
    opt_dict,
    opt_dict_list,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
    unformat_x12_time,
)
from edi.domain.canonical.mappers._edifact_common import (
    bgm_document_number,
    bgm_function_label,
    collect_dtm_events,
    collect_eqd_equipment,
    collect_ftx_notes,
    collect_nad_parties,
    collect_rff_references,
    collect_tdt_legs,
    dtm_events_to_bots,
    encode_bgm,
    eqd_to_bots,
    ftx_notes_to_bots,
    nad_party_to_bots,
    parse_edifact_dtm_datetime,
    resolve_edifact_version_family,
    rff_references_to_bots,
    tdt_leg_to_bots,
)
from edi.domain.canonical.mappers._x12_common import put_if
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.shipment_status import ShipmentStatus, ShipmentStatusEvent
from edi.domain.transaction.enums import EdiStandard

__all__ = ["EdifactIftstaMapper"]

_TRANSACTION_TYPE = "IFTSTA"


def _sts_status_elements(sts: JsonDict) -> tuple[str | None, str | None, str | None, str | None]:
    cat_code = opt_str(sts, "C601.9015")
    status_code = opt_str(sts, "C555.4405") or opt_str(sts, "C555.9011")
    status_desc = opt_str(sts, "C555.4404") or opt_str(sts, "C555.9010")
    reason_code = opt_str(sts, "C556#1.9013")
    status_text = EDIFACT_STATUS_EVENTS.to_label(status_code) if status_code else status_desc
    reason_text = EDIFACT_STATUS_REASONS.to_label(reason_code) if reason_code else None
    return cat_code, status_text, reason_text, status_code


def _extract_event_location(sts_item: JsonDict) -> tuple[str | None, str | None]:
    loc_list = opt_dict_list(sts_item, "LOC") or [
        opt_dict(item, "LOC") for item in opt_loop_or_segment_list(sts_item, "LOC")
    ]
    if not loc_list:
        return None, None
    first_loc = loc_list[0]
    loc_id = opt_str(first_loc, "C517.3225")
    loc_name = opt_str(first_loc, "C517.3224")
    return loc_id, loc_name


def _parse_sts_event(
    sts_item: JsonDict,
    *,
    seq: int | None,
    document_type: str,
    field_path: str,
) -> Result[ShipmentStatusEvent, CanonicalMappingError]:
    sts = opt_dict(sts_item, "STS")
    cat_code, status_text, reason_text, _ = _sts_status_elements(sts)
    if not status_text:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.STS.C555",
                document_type=document_type,
            )
        )
    dtm_rows = opt_dict_list(sts_item, "DTM")
    iso_date: str | None = None
    iso_time: str | None = None
    if dtm_rows:
        iso_date, iso_time = parse_edifact_dtm_datetime(dtm_rows[0])
    loc_id, loc_name = _extract_event_location(sts_item)
    eq_items = collect_eqd_equipment(sts_item)
    return Result.ok(
        ShipmentStatusEvent(
            sequence=seq,
            status=status_text,
            reason=reason_text,
            status_category=cat_code,
            date=iso_date,
            time=iso_time,
            city=loc_name,
            location_id=loc_id,
            equipment=eq_items[0] if eq_items else None,
            references=tuple(collect_rff_references(sts_item)),
            notes=tuple(collect_ftx_notes(sts_item)),
        )
    )


def _encode_sts_segment(
    event: ShipmentStatusEvent, *, index: int, version_family: str
) -> Result[JsonDict, CanonicalMappingError]:
    if not EDIFACT_STATUS_EVENTS.is_known(event.status):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=(
                    f"Unsupported EDIFACT IFTSTA status '{event.status}' "
                    f"at 'events[{index}].status'."
                ),
                details={
                    "field_path": f"events[{index}].status",
                    "document_type": ShipmentStatus.DOCUMENT_TYPE,
                },
            )
        )
    status_code = EDIFACT_STATUS_EVENTS.to_code(event.status)
    sts: JsonDict = {"C601.9015": event.status_category or "1"}
    if version_family == "D96A":
        sts["C555.9011"] = status_code
        sts["C555.9010"] = event.status
    else:
        sts["C555.4405"] = status_code
        sts["C555.4404"] = event.status
    if event.reason:
        if not EDIFACT_STATUS_REASONS.is_known(event.reason):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported EDIFACT IFTSTA reason '{event.reason}' "
                        f"at 'events[{index}].reason'."
                    ),
                    details={
                        "field_path": f"events[{index}].reason",
                        "document_type": ShipmentStatus.DOCUMENT_TYPE,
                    },
                )
            )
        sts["C556#1.9013"] = EDIFACT_STATUS_REASONS.to_code(event.reason)
        sts["C556#1.9012"] = event.reason
    return Result.ok(sts)


def _sts_event_to_bots(
    event: ShipmentStatusEvent, *, index: int, version_family: str
) -> Result[JsonDict, CanonicalMappingError]:
    sts_res = _encode_sts_segment(event, index=index, version_family=version_family)
    if sts_res.is_err:
        return Result.fail(sts_res.unwrap_err())

    out: JsonDict = {"STS": sts_res.unwrap()}
    if event.references:
        out["RFF"] = rff_references_to_bots(event.references, as_loop=False)
    date_digits = unformat_x12_date(event.date)
    if date_digits:
        time_digits = unformat_x12_time(event.time)
        out["DTM"] = [
            {
                "C507.2005": "334",
                "C507.2380": f"{date_digits}{time_digits[:4]}" if time_digits else date_digits,
                "C507.2379": "203" if time_digits else "102",
            }
        ]
    if event.notes:
        out["FTX"] = ftx_notes_to_bots(event.notes)
    if event.city or event.location_id:
        loc: JsonDict = {"3227": "7"}
        put_if(loc, "C517.3225", event.location_id)
        put_if(loc, "C517.3224", event.city)
        out["LOC"] = loc
    if event.equipment is not None:
        out["loop_EQD"] = [eqd_to_bots(event.equipment)]
    return Result.ok(out)


class EdifactIftstaMapper:
    """Bidirectional pure domain mapper for EDIFACT IFTSTA <-> ShipmentStatus."""

    standard: EdiStandard = EdiStandard.EDIFACT
    transaction_type: str = _TRANSACTION_TYPE
    document_type: str = ShipmentStatus.DOCUMENT_TYPE
    schema_version: str = ShipmentStatus.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots EDIFACT IFTSTA AST dict into canonical ShipmentStatus."""
        bgm = opt_dict(ast_dict, "BGM")
        doc_number = bgm_document_number(bgm)
        cni_items = opt_loop_or_segment_list(ast_dict, "CNI")
        if not cni_items:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="loop_CNI",
                    document_type=self.document_type,
                )
            )

        events: list[ShipmentStatusEvent] = []
        transport_legs = []
        equipment = []
        shipment_id: str | None = None
        for cni_idx, cni_item in enumerate(cni_items):
            cni_seg = opt_dict(cni_item, "CNI")
            consignment = opt_str(cni_seg, "C503.1004") or opt_str(cni_seg, "1490")
            if shipment_id is None and consignment:
                shipment_id = consignment
            seq = opt_int(cni_seg, "1490") or (cni_idx + 1)
            for sts_idx, sts_item in enumerate(opt_loop_or_segment_list(cni_item, "STS")):
                ev_res = _parse_sts_event(
                    sts_item,
                    seq=seq,
                    document_type=self.document_type,
                    field_path=f"loop_CNI[{cni_idx}].loop_STS[{sts_idx}]",
                )
                if ev_res.is_err:
                    return Result.fail(ev_res.unwrap_err())
                events.append(ev_res.unwrap())
                transport_legs.extend(collect_tdt_legs(sts_item))
                equipment.extend(collect_eqd_equipment(sts_item))

        resolved_shipment_id = shipment_id or doc_number
        if not resolved_shipment_id:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="CNI.C503.1004",
                    document_type=self.document_type,
                )
            )
        if not events:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="loop_CNI.loop_STS",
                    document_type=self.document_type,
                )
            )

        carrier_scac = next(
            (leg.carrier_scac for leg in transport_legs if leg.carrier_scac is not None),
            None,
        )
        doc = ShipmentStatus(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            shipment_id=resolved_shipment_id,
            document_number=doc_number,
            message_function=bgm_function_label(bgm),
            carrier_scac=carrier_scac,
            references=tuple(collect_rff_references(ast_dict)),
            dates=tuple(collect_dtm_events(ast_dict)),
            notes=tuple(collect_ftx_notes(ast_dict)),
            parties=tuple(collect_nad_parties(ast_dict)),
            transport_legs=tuple(transport_legs),
            equipment=tuple(equipment),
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
        """Validate a Business JSON payload against EDIFACT IFTSTA ShipmentStatus rules."""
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
        """Convert a canonical ShipmentStatus payload back into Bots EDIFACT IFTSTA AST."""
        doc_res = ShipmentStatus.from_dict(business_payload, expected_standard=self.standard)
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
        version_family = ver_res.unwrap()

        ast_out: JsonDict = {
            "BGM": encode_bgm(
                doc_code="77",
                doc_number=doc.document_number or doc.shipment_id,
                function_label=doc.message_function,
                version_family=version_family,
            )
        }
        if doc.dates:
            ast_out["DTM"] = dtm_events_to_bots(doc.dates)
        if doc.parties:
            ast_out["loop_NAD"] = [nad_party_to_bots(p) for p in doc.parties]
        if doc.references:
            ast_out["loop_RFF"] = rff_references_to_bots(doc.references, as_loop=True)
        if doc.notes:
            ast_out["FTX"] = ftx_notes_to_bots(doc.notes)

        sts_res = _build_sts_loops(doc, version_family=version_family)
        if sts_res.is_err:
            return Result.fail(sts_res.unwrap_err())

        cni_entry: JsonDict = {
            "CNI": {"1490": "1", "C503.1004": doc.shipment_id},
            "loop_STS": sts_res.unwrap(),
        }
        ast_out["loop_CNI"] = [cni_entry]
        return Result.ok(ast_out)


def _build_sts_loops(
    doc: ShipmentStatus, *, version_family: str
) -> Result[list[JsonValue], CanonicalMappingError]:
    sts_loops: list[JsonValue] = []
    for idx, ev in enumerate(doc.events):
        sts_res = _sts_event_to_bots(ev, index=idx, version_family=version_family)
        if sts_res.is_err:
            return Result.fail(sts_res.unwrap_err())
        sts_entry = sts_res.unwrap()
        if idx == 0 and doc.transport_legs:
            sts_entry["loop_TDT"] = [tdt_leg_to_bots(leg) for leg in doc.transport_legs]
        if idx == 0 and doc.equipment and "loop_EQD" not in sts_entry:
            sts_entry["loop_EQD"] = [eqd_to_bots(eq) for eq in doc.equipment]
        sts_loops.append(sts_entry)
    return Result.ok(sts_loops)
