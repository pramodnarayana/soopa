"""Bidirectional Canonical Mapper for ANSI X12 990 (Response to a Load Tender)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    EquipmentRef,
    MoneyAmount,
    format_iso_date,
    format_iso_time,
    opt_dict,
    opt_dict_list,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
    unformat_x12_time,
)
from edi.domain.canonical.mappers._x12_common import (
    collect_date_events,
    collect_notes,
    collect_references,
    date_events_to_bots,
    equipment_ref_from_n7_loop,
    equipment_ref_to_n7_dict,
    notes_to_k1,
    put_if,
    references_to_n9,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import (
    CanonicalMappedDocument,
    CanonicalMappingError,
)
from edi.domain.canonical.schemas.load_tender_response_990 import (
    LoadTenderResponse990,
    StopResponse990,
    TenderChargeDetail990,
    TenderResponseEvent990,
)
from edi.domain.canonical.x12_codes import (
    DECLINE_REASONS,
    SPECIAL_CHARGE_CODES,
    STOP_TYPES,
    TENDER_ACTIONS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12LoadTenderResponse990Mapper"]


def _parse_l9_charges(
    ast_dict: JsonDict, *, document_type: str
) -> Result[tuple[TenderChargeDetail990, ...], CanonicalMappingError]:
    charges: list[TenderChargeDetail990] = []
    for idx, l9 in enumerate(opt_dict_list(ast_dict, "L9")):
        code = opt_str(l9, "L901")
        amount_raw = opt_str(l9, "L902")
        if code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"L9[{idx}].L901",
                    document_type=document_type,
                )
            )
        if amount_raw is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"L9[{idx}].L902",
                    document_type=document_type,
                )
            )
        money_res = MoneyAmount.from_dict(
            {"amount": amount_raw},
            document_type=document_type,
            field_path=f"L9[{idx}].L902",
        )
        if money_res.is_err:
            return Result.fail(money_res.unwrap_err())
        charges.append(
            TenderChargeDetail990(
                charge_type=SPECIAL_CHARGE_CODES.to_label(code),
                amount=money_res.unwrap(),
            )
        )
    return Result.ok(tuple(charges))


def _parse_v9_events(
    ast_dict: JsonDict, *, document_type: str
) -> Result[tuple[TenderResponseEvent990, ...], CanonicalMappingError]:
    events: list[TenderResponseEvent990] = []
    for idx, v9 in enumerate(opt_dict_list(ast_dict, "V9")):
        reason_code = opt_str(v9, "V901")
        if reason_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"V9[{idx}].V901",
                    document_type=document_type,
                )
            )
        events.append(
            TenderResponseEvent990(
                reason=DECLINE_REASONS.to_label(reason_code),
                description=opt_str(v9, "V902"),
                date=format_iso_date(opt_str(v9, "V903")),
                time=format_iso_time(opt_str(v9, "V904")),
                city=opt_str(v9, "V905"),
                state=opt_str(v9, "V906"),
                country=opt_str(v9, "V907"),
                scac=opt_str(v9, "V908"),
            )
        )
    return Result.ok(tuple(events))


def _parse_stop_responses(
    ast_dict: JsonDict, *, document_type: str
) -> Result[tuple[StopResponse990, ...], CanonicalMappingError]:
    stops: list[StopResponse990] = []
    for idx, stop_item in enumerate(opt_loop_or_segment_list(ast_dict, "S5")):
        s5 = opt_dict(stop_item, "S5")
        seq = opt_int(s5, "S501")
        stop_code = opt_str(s5, "S502")
        if seq is None or seq <= 0:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"loop_S5[{idx}].S5.S501",
                    document_type=document_type,
                )
            )
        if stop_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"loop_S5[{idx}].S5.S502",
                    document_type=document_type,
                )
            )
        stops.append(
            StopResponse990(
                sequence=seq,
                stop_type=STOP_TYPES.to_label(stop_code),
                references=tuple(collect_references(stop_item)),
                dates=tuple(collect_date_events(stop_item)),
                notes=tuple(collect_notes(stop_item)),
            )
        )
    return Result.ok(tuple(stops))


def _stop_response_to_bots(stop: StopResponse990) -> JsonDict:
    out: JsonDict = {
        "S5": {
            "S501": str(stop.sequence),
            "S502": STOP_TYPES.to_code(stop.stop_type),
        }
    }
    if stop.references:
        out["N9"] = references_to_n9(stop.references)
    if stop.dates:
        out["G62"] = date_events_to_bots(stop.dates)
    if stop.notes:
        out["K1"] = notes_to_k1(stop.notes)
    return out


class X12LoadTenderResponse990Mapper:
    """Bidirectional pure domain mapper for X12 990 <-> LoadTenderResponse990."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = LoadTenderResponse990.TRANSACTION_TYPE
    document_type: str = LoadTenderResponse990.DOCUMENT_TYPE
    schema_version: str = LoadTenderResponse990.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 990 AST dict into a canonical LoadTenderResponse990 document."""
        b1 = opt_dict(ast_dict, "B1")
        carrier_scac = opt_str(b1, "B101")
        if carrier_scac is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B1.B101",
                    document_type=self.document_type,
                )
            )
        shipment_id = opt_str(b1, "B102")
        if shipment_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B1.B102",
                    document_type=self.document_type,
                )
            )
        action_code = opt_str(b1, "B104")
        if action_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B1.B104",
                    document_type=self.document_type,
                )
            )
        if not TENDER_ACTIONS.is_known(action_code):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported X12 990 B104 action code '{action_code}'.",
                    details={"field_path": "B1.B104", "document_type": self.document_type},
                )
            )

        charges_res = _parse_l9_charges(ast_dict, document_type=self.document_type)
        if charges_res.is_err:
            return Result.fail(charges_res.unwrap_err())
        events_res = _parse_v9_events(ast_dict, document_type=self.document_type)
        if events_res.is_err:
            return Result.fail(events_res.unwrap_err())
        stops_res = _parse_stop_responses(ast_dict, document_type=self.document_type)
        if stops_res.is_err:
            return Result.fail(stops_res.unwrap_err())

        n7 = opt_dict(ast_dict, "N7")
        equipment: EquipmentRef | None = equipment_ref_from_n7_loop({"N7": n7}) if n7 else None

        doc = LoadTenderResponse990(
            standard_version=standard_version,
            shipment_id=shipment_id,
            carrier_scac=carrier_scac,
            action=TENDER_ACTIONS.to_label(action_code),
            response_date=format_iso_date(opt_str(b1, "B103")),
            references=tuple(collect_references(ast_dict)),
            dates=tuple(collect_date_events(ast_dict)),
            equipment=equipment,
            charges=charges_res.unwrap(),
            events=events_res.unwrap(),
            notes=tuple(collect_notes(ast_dict)),
            stop_responses=stops_res.unwrap(),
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
        """Validate a Business JSON payload dict against LoadTenderResponse990 schema rules."""
        doc_res = LoadTenderResponse990.from_dict(business_payload)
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
        """Convert a canonical LoadTenderResponse990 Business JSON dict back into Bots X12 990 AST."""
        doc_res = LoadTenderResponse990.from_dict(business_payload)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        b1: JsonDict = {
            "B101": doc.carrier_scac,
            "B102": doc.shipment_id,
            "B104": TENDER_ACTIONS.to_code(doc.action),
        }
        put_if(b1, "B103", unformat_x12_date(doc.response_date))
        ast_out: JsonDict = {"B1": b1}

        if len(doc.references) > 1:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"X12 990 allows at most 1 header reference (N9); "
                        f"got {len(doc.references)}."
                    ),
                    details={"field_path": "references", "document_type": self.document_type},
                )
            )
        if doc.references:
            ast_out["N9"] = references_to_n9(doc.references)[0]
        sections_res = _populate_990_sections(doc, ast_out, document_type=self.document_type)
        if sections_res.is_err:
            return Result.fail(sections_res.unwrap_err())
        return Result.ok(ast_out)


def _populate_990_sections(
    doc: LoadTenderResponse990, ast_out: JsonDict, *, document_type: str
) -> Result[None, CanonicalMappingError]:
    if doc.dates:
        ast_out["G62"] = date_events_to_bots(doc.dates)
    if doc.equipment is not None:
        ast_out["N7"] = equipment_ref_to_n7_dict(doc.equipment)
    if doc.charges:
        l9_rows: list[JsonValue] = []
        for idx, charge in enumerate(doc.charges):
            if not SPECIAL_CHARGE_CODES.is_known(charge.charge_type):
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=(
                            f"Unsupported X12 990 charge_type '{charge.charge_type}' "
                            f"at 'charges[{idx}].charge_type'."
                        ),
                        details={
                            "field_path": f"charges[{idx}].charge_type",
                            "document_type": document_type,
                        },
                    )
                )
            l9_rows.append(
                {
                    "L901": SPECIAL_CHARGE_CODES.to_code(charge.charge_type),
                    "L902": charge.amount.amount,
                }
            )
        ast_out["L9"] = l9_rows
    if doc.events:
        v9_res = _v9_events_to_bots(doc.events, document_type=document_type)
        if v9_res.is_err:
            return Result.fail(v9_res.unwrap_err())
        ast_out["V9"] = v9_res.unwrap()
    if doc.notes:
        ast_out["K1"] = notes_to_k1(doc.notes)
    if doc.stop_responses:
        ast_out["loop_S5"] = [_stop_response_to_bots(sr) for sr in doc.stop_responses]
    return Result.ok(None)


def _v9_events_to_bots(
    events: tuple[TenderResponseEvent990, ...], *, document_type: str
) -> Result[list[JsonValue], CanonicalMappingError]:
    v9_rows: list[JsonValue] = []
    for idx, ev in enumerate(events):
        if not DECLINE_REASONS.is_known(ev.reason):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported X12 990 reason '{ev.reason}' at 'events[{idx}].reason'."
                    ),
                    details={
                        "field_path": f"events[{idx}].reason",
                        "document_type": document_type,
                    },
                )
            )
        v9: JsonDict = {"V901": DECLINE_REASONS.to_code(ev.reason)}
        put_if(v9, "V902", ev.description)
        put_if(v9, "V903", unformat_x12_date(ev.date))
        put_if(v9, "V904", unformat_x12_time(ev.time))
        put_if(v9, "V905", ev.city)
        put_if(v9, "V906", ev.state)
        put_if(v9, "V907", ev.country)
        put_if(v9, "V908", ev.scac)
        v9_rows.append(v9)
    return Result.ok(v9_rows)
