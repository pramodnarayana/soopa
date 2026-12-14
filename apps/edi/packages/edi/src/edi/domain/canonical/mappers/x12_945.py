"""Bidirectional Canonical Mapper for ANSI X12 945 (Warehouse Shipping Advice)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict

from edi.domain.canonical.envelope import (
    EquipmentRef,
    TransportRouteLeg,
    format_compact_number,
    format_iso_date,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
)
from edi.domain.canonical.mappers._x12_common import (
    build_volume,
    build_weight,
    collect_date_events,
    collect_notes,
    collect_parties,
    collect_references,
    date_events_to_bots,
    notes_to_nte,
    party_to_bots,
    put_if,
    references_to_n9,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.warehouse_shipping_advice_945 import (
    WarehouseAdviceLine945,
    WarehouseAdviceTotals945,
    WarehouseShippingAdvice945,
)
from edi.domain.canonical.x12_codes import (
    PACKAGING_TYPES,
    PAYMENT_METHODS,
    PRODUCT_ID_TYPES,
    TRANSPORT_METHODS,
    VOLUME_UNITS,
    WAREHOUSE_ADVICE_ACTIONS,
    WEIGHT_TYPES,
    WEIGHT_UNITS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12WarehouseAdvice945Mapper"]


def _parse_w12_line(
    w12_item: JsonDict,
    *,
    marks: tuple[str, ...],
    document_type: str,
    field_path: str,
) -> Result[WarehouseAdviceLine945, CanonicalMappingError]:
    w12 = opt_dict(w12_item, "W12")
    status = opt_str(w12, "W1201")
    if status is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.W12.W1201", document_type=document_type
            )
        )
    unit_code = opt_str(w12, "W1205")
    pid_code = opt_str(w12, "W1207")
    g69_rows = opt_dict_list(w12_item, "G69")
    desc = opt_str(g69_rows[0], "G6901") if g69_rows else None
    return Result.ok(
        WarehouseAdviceLine945(
            shipment_status=status,
            quantity_ordered=opt_float(w12, "W1202"),
            quantity_shipped=opt_float(w12, "W1203"),
            quantity_difference=opt_float(w12, "W1204"),
            unit=PACKAGING_TYPES.to_label(unit_code) if unit_code else None,
            upc=opt_str(w12, "W1206"),
            product_id_type=PRODUCT_ID_TYPES.to_label(pid_code) if pid_code else None,
            product_id=opt_str(w12, "W1208"),
            lot_number=opt_str(w12, "W1209"),
            description=desc,
            weight=build_weight(w12, value_key="W1210", unit_key="W1211", type_key="W1212"),
            marks=marks,
            references=tuple(collect_references(w12_item)),
            dates=tuple(collect_date_events(w12_item)),
        )
    )


def _line_to_lx_bots(line: WarehouseAdviceLine945, *, seq: int) -> JsonDict:
    w12: JsonDict = {"W1201": line.shipment_status}
    if line.quantity_ordered is not None:
        w12["W1202"] = format_compact_number(line.quantity_ordered)
    if line.quantity_shipped is not None:
        w12["W1203"] = format_compact_number(line.quantity_shipped)
    if line.quantity_difference is not None:
        w12["W1204"] = format_compact_number(line.quantity_difference)
    put_if(w12, "W1205", PACKAGING_TYPES.to_code(line.unit) if line.unit else None)
    put_if(w12, "W1206", line.upc)
    put_if(
        w12,
        "W1207",
        PRODUCT_ID_TYPES.to_code(line.product_id_type) if line.product_id_type else None,
    )
    put_if(w12, "W1208", line.product_id)
    put_if(w12, "W1209", line.lot_number)
    if line.weight is not None:
        w12["W1210"] = format_compact_number(line.weight.value)
        w12["W1211"] = WEIGHT_UNITS.to_code(line.weight.unit)
        put_if(
            w12,
            "W1212",
            WEIGHT_TYPES.to_code(line.weight.type) if line.weight.type else None,
        )

    w12_entry: JsonDict = {"W12": w12}
    if line.description:
        w12_entry["G69"] = [{"G6901": line.description}]
    if line.references:
        w12_entry["N9"] = references_to_n9(line.references)
    if line.dates:
        w12_entry["G62"] = date_events_to_bots(line.dates)

    lx_out: JsonDict = {"LX": {"LX01": str(seq)}, "loop_W12": [w12_entry]}
    if line.marks:
        lx_out["MAN"] = [{"MAN01": "GM", "MAN02": m} for m in line.marks]
    return lx_out


class X12WarehouseAdvice945Mapper:
    """Bidirectional pure domain mapper for X12 945 <-> WarehouseShippingAdvice945."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = WarehouseShippingAdvice945.TRANSACTION_TYPE
    document_type: str = WarehouseShippingAdvice945.DOCUMENT_TYPE
    schema_version: str = WarehouseShippingAdvice945.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 945 AST dict into canonical WarehouseShippingAdvice945."""
        w06 = opt_dict(ast_dict, "W06")
        rep_code = opt_str(w06, "W0601")
        order_num = opt_str(w06, "W0602")
        if rep_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="W06.W0601", document_type=self.document_type
                )
            )
        if order_num is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="W06.W0602", document_type=self.document_type
                )
            )
        if not WAREHOUSE_ADVICE_ACTIONS.is_known(rep_code):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported X12 945 W0601 code '{rep_code}'.",
                    details={"field_path": "W06.W0601", "document_type": self.document_type},
                )
            )

        w27 = opt_dict(ast_dict, "W27")
        tm_code = opt_str(w27, "W2701")
        pay_code = opt_str(w27, "W2704")
        carrier_info = (
            TransportRouteLeg(
                carrier_scac=opt_str(w27, "W2702"),
                routing_method=TRANSPORT_METHODS.to_label(tm_code) if tm_code else None,
                service_level=opt_str(w27, "W2703"),
            )
            if w27
            else None
        )
        eq_num = opt_str(w27, "W2707")
        equipment = EquipmentRef(initial=opt_str(w27, "W2706"), number=eq_num) if eq_num else None

        lines: list[WarehouseAdviceLine945] = []
        for lx_idx, lx_item in enumerate(opt_loop_or_segment_list(ast_dict, "LX")):
            marks = tuple(
                val
                for man in opt_dict_list(lx_item, "MAN")
                if (val := opt_str(man, "MAN02") or opt_str(man, "MAN03")) is not None
            )
            for w_idx, w12_item in enumerate(opt_loop_or_segment_list(lx_item, "W12")):
                line_res = _parse_w12_line(
                    w12_item,
                    marks=marks if w_idx == 0 else (),
                    document_type=self.document_type,
                    field_path=f"loop_LX[{lx_idx}].loop_W12[{w_idx}]",
                )
                if line_res.is_err:
                    return Result.fail(line_res.unwrap_err())
                lines.append(line_res.unwrap())

        w03 = opt_dict(ast_dict, "W03")
        totals = (
            WarehouseAdviceTotals945(
                total_units_shipped=opt_float(w03, "W0301"),
                weight=build_weight(w03, value_key="W0302", unit_key="W0303"),
                lading_quantity=opt_int(w03, "W0304"),
                volume=build_volume(w03, value_key="W0306", unit_key="W0307"),
            )
            if w03
            else None
        )

        doc = WarehouseShippingAdvice945(
            standard_version=standard_version,
            reporting_code=WAREHOUSE_ADVICE_ACTIONS.to_label(rep_code),
            depositor_order_number=order_num,
            ship_date=format_iso_date(opt_str(w06, "W0603")),
            shipment_id=opt_str(w06, "W0604"),
            agent_shipment_id=opt_str(w06, "W0605"),
            purchase_order_number=opt_str(w06, "W0606"),
            carrier_info=carrier_info,
            equipment=equipment,
            payment_method=PAYMENT_METHODS.to_label(pay_code) if pay_code else None,
            parties=tuple(collect_parties(ast_dict)),
            references=tuple(collect_references(ast_dict)),
            dates=tuple(collect_date_events(ast_dict)),
            notes=tuple(collect_notes(ast_dict)),
            line_items=tuple(lines),
            totals=totals,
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
        """Validate a Business JSON payload dict against WarehouseShippingAdvice945 rules."""
        doc_res = WarehouseShippingAdvice945.from_dict(business_payload)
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
        """Convert canonical WarehouseShippingAdvice945 back into Bots X12 945 AST."""
        doc_res = WarehouseShippingAdvice945.from_dict(business_payload)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        w06: JsonDict = {
            "W0601": WAREHOUSE_ADVICE_ACTIONS.to_code(doc.reporting_code),
            "W0602": doc.depositor_order_number,
        }
        put_if(w06, "W0603", unformat_x12_date(doc.ship_date))
        put_if(w06, "W0604", doc.shipment_id)
        put_if(w06, "W0605", doc.agent_shipment_id)
        put_if(w06, "W0606", doc.purchase_order_number)
        ast_out: JsonDict = {"W06": w06}

        if doc.parties:
            ast_out["loop_N1"] = [party_to_bots(p) for p in doc.parties]
        if doc.references:
            ast_out["N9"] = references_to_n9(doc.references)
        if doc.dates:
            ast_out["G62"] = date_events_to_bots(doc.dates)
        if doc.notes:
            ast_out["NTE"] = notes_to_nte(doc.notes)
        w27 = _w27_to_bots(doc)
        if w27:
            ast_out["W27"] = w27
        if doc.line_items:
            ast_out["loop_LX"] = [
                _line_to_lx_bots(li, seq=idx) for idx, li in enumerate(doc.line_items, start=1)
            ]
        w03 = _w03_totals_to_bots(doc.totals)
        if w03:
            ast_out["W03"] = w03
        return Result.ok(ast_out)


def _w27_to_bots(doc: WarehouseShippingAdvice945) -> JsonDict:
    if doc.carrier_info is None and doc.equipment is None and not doc.payment_method:
        return {}
    w27: JsonDict = {}
    if doc.carrier_info is not None:
        put_if(
            w27,
            "W2701",
            TRANSPORT_METHODS.to_code(doc.carrier_info.routing_method)
            if doc.carrier_info.routing_method
            else None,
        )
        put_if(w27, "W2702", doc.carrier_info.carrier_scac)
        put_if(w27, "W2703", doc.carrier_info.service_level)
    put_if(
        w27,
        "W2704",
        PAYMENT_METHODS.to_code(doc.payment_method) if doc.payment_method else None,
    )
    if doc.equipment is not None:
        put_if(w27, "W2706", doc.equipment.initial)
        put_if(w27, "W2707", doc.equipment.number)
    return w27


def _w03_totals_to_bots(totals: WarehouseAdviceTotals945 | None) -> JsonDict:
    if totals is None:
        return {}
    w03: JsonDict = {}
    if totals.total_units_shipped is not None:
        w03["W0301"] = format_compact_number(totals.total_units_shipped)
    if totals.weight is not None:
        w03["W0302"] = format_compact_number(totals.weight.value)
        w03["W0303"] = WEIGHT_UNITS.to_code(totals.weight.unit)
    if totals.lading_quantity is not None:
        w03["W0304"] = str(totals.lading_quantity)
    if totals.volume is not None:
        w03["W0306"] = format_compact_number(totals.volume.value)
        put_if(
            w03,
            "W0307",
            VOLUME_UNITS.to_code(totals.volume.unit) if totals.volume.unit else None,
        )
    return w03
