"""Bidirectional Canonical Mapper for ANSI X12 940 (Warehouse Shipping Order)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict

from edi.domain.canonical.envelope import (
    TransportRouteLeg,
    format_compact_number,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_loop_or_segment_list,
    opt_str,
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
from edi.domain.canonical.schemas.warehouse_shipping_order_940 import (
    WarehouseOrderLine940,
    WarehouseShippingOrder940,
    WarehouseTotals940,
)
from edi.domain.canonical.x12_codes import (
    PACKAGING_TYPES,
    PAYMENT_METHODS,
    PRODUCT_ID_TYPES,
    TRANSPORT_METHODS,
    VOLUME_UNITS,
    WAREHOUSE_ORDER_ACTIONS,
    WEIGHT_UNITS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12WarehouseOrder940Mapper"]


def _parse_w01_line(
    w01_item: JsonDict,
    *,
    marks: tuple[str, ...],
    document_type: str,
    field_path: str,
) -> Result[WarehouseOrderLine940, CanonicalMappingError]:
    w01 = opt_dict(w01_item, "W01")
    qty = opt_float(w01, "W0101")
    unit_code = opt_str(w01, "W0102")
    if qty is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.W01.W0101", document_type=document_type
            )
        )
    if unit_code is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.W01.W0102", document_type=document_type
            )
        )
    g69_rows = opt_dict_list(w01_item, "G69")
    desc = opt_str(g69_rows[0], "G6901") if g69_rows else None
    w20_rows = opt_dict_list(w01_item, "W20")
    w20 = w20_rows[0] if w20_rows else {}
    pid_type_code = opt_str(w01, "W0104")
    return Result.ok(
        WarehouseOrderLine940(
            quantity_ordered=qty,
            unit=PACKAGING_TYPES.to_label(unit_code),
            upc=opt_str(w01, "W0103"),
            product_id_type=PRODUCT_ID_TYPES.to_label(pid_type_code) if pid_type_code else None,
            product_id=opt_str(w01, "W0105"),
            description=desc,
            weight=build_weight(w20, value_key="W2004", unit_key="W2005"),
            marks=marks,
            references=tuple(collect_references(w01_item)),
            dates=tuple(collect_date_events(w01_item)),
        )
    )


def _line_to_lx_bots(line: WarehouseOrderLine940, *, seq: int) -> JsonDict:
    w01: JsonDict = {
        "W0101": format_compact_number(line.quantity_ordered),
        "W0102": PACKAGING_TYPES.to_code(line.unit),
    }
    put_if(w01, "W0103", line.upc)
    put_if(
        w01,
        "W0104",
        PRODUCT_ID_TYPES.to_code(line.product_id_type) if line.product_id_type else None,
    )
    put_if(w01, "W0105", line.product_id)

    w01_entry: JsonDict = {"W01": w01}
    if line.description:
        w01_entry["G69"] = [{"G6901": line.description}]
    if line.references:
        w01_entry["N9"] = references_to_n9(line.references)
    if line.weight is not None:
        w01_entry["W20"] = [
            {
                "W2004": format_compact_number(line.weight.value),
                "W2005": WEIGHT_UNITS.to_code(line.weight.unit),
            }
        ]
    if line.dates:
        w01_entry["G62"] = date_events_to_bots(line.dates)

    lx_out: JsonDict = {"LX": {"LX01": str(seq)}, "loop_W01": [w01_entry]}
    if line.marks:
        lx_out["MAN"] = [{"MAN01": "GM", "MAN02": m} for m in line.marks]
    return lx_out


class X12WarehouseOrder940Mapper:
    """Bidirectional pure domain mapper for X12 940 <-> WarehouseShippingOrder940."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = WarehouseShippingOrder940.TRANSACTION_TYPE
    document_type: str = WarehouseShippingOrder940.DOCUMENT_TYPE
    schema_version: str = WarehouseShippingOrder940.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 940 AST dict into canonical WarehouseShippingOrder940."""
        w05 = opt_dict(ast_dict, "W05")
        action_code = opt_str(w05, "W0501")
        order_num = opt_str(w05, "W0502")
        if action_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="W05.W0501", document_type=self.document_type
                )
            )
        if order_num is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="W05.W0502", document_type=self.document_type
                )
            )
        if not WAREHOUSE_ORDER_ACTIONS.is_known(action_code):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported X12 940 W0501 code '{action_code}'.",
                    details={"field_path": "W05.W0501", "document_type": self.document_type},
                )
            )

        w66 = opt_dict(ast_dict, "W66")
        pay_code = opt_str(w66, "W6601")
        tm_code = opt_str(w66, "W6602")
        carrier_info = (
            TransportRouteLeg(
                carrier_scac=opt_str(w66, "W6610"),
                routing_method=TRANSPORT_METHODS.to_label(tm_code) if tm_code else None,
                service_level=opt_str(w66, "W6605"),
            )
            if w66
            else None
        )

        lines: list[WarehouseOrderLine940] = []
        for lx_idx, lx_item in enumerate(opt_loop_or_segment_list(ast_dict, "LX")):
            marks = tuple(
                val
                for man in opt_dict_list(lx_item, "MAN")
                if (val := opt_str(man, "MAN02") or opt_str(man, "MAN03")) is not None
            )
            for w_idx, w01_item in enumerate(opt_loop_or_segment_list(lx_item, "W01")):
                line_res = _parse_w01_line(
                    w01_item,
                    marks=marks if w_idx == 0 else (),
                    document_type=self.document_type,
                    field_path=f"loop_LX[{lx_idx}].loop_W01[{w_idx}]",
                )
                if line_res.is_err:
                    return Result.fail(line_res.unwrap_err())
                lines.append(line_res.unwrap())

        w76 = opt_dict(ast_dict, "W76")
        totals = (
            WarehouseTotals940(
                total_quantity=opt_float(w76, "W7601"),
                weight=build_weight(w76, value_key="W7602", unit_key="W7603"),
                volume=build_volume(w76, value_key="W7604", unit_key="W7605"),
            )
            if w76
            else None
        )

        doc = WarehouseShippingOrder940(
            standard_version=standard_version,
            action=WAREHOUSE_ORDER_ACTIONS.to_label(action_code),
            depositor_order_number=order_num,
            purchase_order_number=opt_str(w05, "W0503"),
            master_reference=opt_str(w05, "W0505"),
            payment_method=PAYMENT_METHODS.to_label(pay_code) if pay_code else None,
            carrier_info=carrier_info,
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
        """Validate a Business JSON payload dict against WarehouseShippingOrder940 rules."""
        doc_res = WarehouseShippingOrder940.from_dict(business_payload)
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
        """Convert canonical WarehouseShippingOrder940 back into Bots X12 940 AST."""
        doc_res = WarehouseShippingOrder940.from_dict(business_payload)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        w05: JsonDict = {
            "W0501": WAREHOUSE_ORDER_ACTIONS.to_code(doc.action),
            "W0502": doc.depositor_order_number,
        }
        put_if(w05, "W0503", doc.purchase_order_number)
        put_if(w05, "W0505", doc.master_reference)
        ast_out: JsonDict = {"W05": w05}

        if doc.parties:
            ast_out["loop_N1"] = [party_to_bots(p) for p in doc.parties]
        if doc.references:
            ast_out["N9"] = references_to_n9(doc.references)
        if doc.dates:
            ast_out["G62"] = date_events_to_bots(doc.dates)
        if doc.notes:
            ast_out["NTE"] = notes_to_nte(doc.notes)
        w66 = _w66_to_bots(doc)
        if w66:
            ast_out["W66"] = w66
        if doc.line_items:
            ast_out["loop_LX"] = [
                _line_to_lx_bots(li, seq=idx) for idx, li in enumerate(doc.line_items, start=1)
            ]
        w76 = _w76_totals_to_bots(doc.totals)
        if w76:
            ast_out["W76"] = w76
        return Result.ok(ast_out)


def _w66_to_bots(doc: WarehouseShippingOrder940) -> JsonDict:
    if not doc.payment_method and doc.carrier_info is None:
        return {}
    w66: JsonDict = {}
    put_if(
        w66,
        "W6601",
        PAYMENT_METHODS.to_code(doc.payment_method) if doc.payment_method else None,
    )
    if doc.carrier_info is not None:
        put_if(
            w66,
            "W6602",
            TRANSPORT_METHODS.to_code(doc.carrier_info.routing_method)
            if doc.carrier_info.routing_method
            else None,
        )
        put_if(w66, "W6605", doc.carrier_info.service_level)
        put_if(w66, "W6610", doc.carrier_info.carrier_scac)
    return w66


def _w76_totals_to_bots(totals: WarehouseTotals940 | None) -> JsonDict:
    if totals is None:
        return {}
    w76: JsonDict = {}
    if totals.total_quantity is not None:
        w76["W7601"] = format_compact_number(totals.total_quantity)
    if totals.weight is not None:
        w76["W7602"] = format_compact_number(totals.weight.value)
        w76["W7603"] = WEIGHT_UNITS.to_code(totals.weight.unit)
    if totals.volume is not None:
        w76["W7604"] = format_compact_number(totals.volume.value)
        put_if(
            w76,
            "W7605",
            VOLUME_UNITS.to_code(totals.volume.unit) if totals.volume.unit else None,
        )
    return w76
