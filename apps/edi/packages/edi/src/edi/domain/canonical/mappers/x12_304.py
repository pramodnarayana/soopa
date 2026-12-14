"""Bidirectional Canonical Mapper for ANSI X12 304 (Shipping Instructions)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    WeightQuantity,
    format_compact_number,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
)
from edi.domain.canonical.mappers._x12_common import (
    collect_dtm_segments,
    collect_equipment_refs,
    collect_notes,
    collect_parties,
    collect_references,
    dtm_segments_to_bots,
    equipment_ref_to_bots,
    notes_to_k1,
    party_to_bots,
    put_if,
    references_to_n9,
    resolve_x12_version_family,
)
from edi.domain.canonical.mappers.x12_315 import _parse_r4_ports, _r4_ports_to_bots
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.ocean_shipment_status_315 import OceanVesselVoyage
from edi.domain.canonical.schemas.shipping_instructions import (
    ShippingGoodsItem,
    ShippingInstructions,
)
from edi.domain.canonical.x12_codes import PAYMENT_METHODS, PURPOSE_TYPES, WEIGHT_UNITS
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12ShippingInstructions304Mapper"]


class X12ShippingInstructions304Mapper:
    """Bidirectional pure domain mapper for X12 304 <-> ShippingInstructions."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = "304"
    document_type: str = ShippingInstructions.DOCUMENT_TYPE
    schema_version: str = ShippingInstructions.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 304 AST dict into canonical ShippingInstructions."""
        b2 = opt_dict(ast_dict, "B2")
        shipment_id = opt_str(b2, "B204")
        if shipment_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B2.B204", document_type=self.document_type
                )
            )
        ports_res = _parse_r4_ports(ast_dict, document_type=self.document_type)
        if ports_res.is_err:
            return Result.fail(ports_res.unwrap_err())

        b2a = opt_dict(ast_dict, "B2A")
        purpose_code = opt_str(b2a, "B2A01")
        pay_code = opt_str(b2, "B206")
        v1_rows = opt_dict_list(ast_dict, "V1")
        vessel = (
            OceanVesselVoyage(
                vessel_code=opt_str(v1_rows[0], "V101"),
                vessel_name=opt_str(v1_rows[0], "V102"),
                country=opt_str(v1_rows[0], "V103"),
                voyage_number=opt_str(v1_rows[0], "V104"),
                carrier_scac=opt_str(v1_rows[0], "V105"),
            )
            if v1_rows
            else None
        )
        goods = [
            ShippingGoodsItem(
                item_number=opt_str(l5, "L501"),
                description=opt_str(l5, "L502"),
                commodity_code=opt_str(l5, "L503"),
            )
            for l5 in opt_dict_list(ast_dict, "L5")
        ]
        equipment = []
        for lx_item in opt_loop_or_segment_list(ast_dict, "LX"):
            equipment.extend(collect_equipment_refs(lx_item))
        l3 = opt_dict(ast_dict, "L3")
        tot_w_val = opt_float(l3, "L301")
        tot_w_unit = opt_str(l3, "L312") or "L"
        total_weight = (
            WeightQuantity(value=tot_w_val, unit=WEIGHT_UNITS.to_label(tot_w_unit))
            if tot_w_val is not None
            else None
        )

        doc = ShippingInstructions(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            shipment_id=shipment_id,
            carrier_scac=opt_str(b2, "B202"),
            payment_method=PAYMENT_METHODS.to_label(pay_code) if pay_code else None,
            purpose=PURPOSE_TYPES.to_label(purpose_code) if purpose_code else None,
            vessel=vessel,
            ports=ports_res.unwrap(),
            references=tuple(collect_references(ast_dict)),
            dates=tuple(collect_dtm_segments(ast_dict)),
            parties=tuple(collect_parties(ast_dict)),
            notes=tuple(collect_notes(ast_dict)),
            equipment=tuple(equipment),
            goods_items=tuple(goods),
            total_weight=total_weight,
            total_packages=opt_int(l3, "L311"),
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
        """Validate a Business JSON payload dict against X12 304 ShippingInstructions."""
        doc_res = ShippingInstructions.from_dict(business_payload, expected_standard=self.standard)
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
        """Convert canonical ShippingInstructions payload back into Bots X12 304 AST."""
        doc_res = ShippingInstructions.from_dict(business_payload, expected_standard=self.standard)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        b2: JsonDict = {"B204": doc.shipment_id}
        put_if(b2, "B202", doc.carrier_scac)
        put_if(
            b2,
            "B206",
            PAYMENT_METHODS.to_code(doc.payment_method) if doc.payment_method else None,
        )
        ast_out: JsonDict = {"B2": b2}
        if doc.ports:
            r4_res = _r4_ports_to_bots(doc.ports, document_type=self.document_type)
            if r4_res.is_err:
                return Result.fail(r4_res.unwrap_err())
            ast_out["loop_R4"] = r4_res.unwrap()
        _populate_304_sections(doc, ast_out)
        return Result.ok(ast_out)


def _populate_304_sections(doc: ShippingInstructions, ast_out: JsonDict) -> None:
    if doc.purpose:
        ast_out["B2A"] = {"B2A01": PURPOSE_TYPES.to_code(doc.purpose)}
    if doc.references:
        ast_out["N9"] = references_to_n9(doc.references)
    if doc.vessel is not None:
        v1 = _v1_vessel_to_bots(doc.vessel)
        if v1:
            ast_out["V1"] = [v1]
    if doc.dates:
        ast_out["DTM"] = dtm_segments_to_bots(doc.dates)
    _populate_304_cargo_sections(doc, ast_out)


def _populate_304_cargo_sections(doc: ShippingInstructions, ast_out: JsonDict) -> None:
    if doc.parties:
        ast_out["loop_N1"] = [party_to_bots(p) for p in doc.parties]
    if doc.notes:
        ast_out["K1"] = notes_to_k1(doc.notes)
    if doc.goods_items:
        ast_out["L5"] = _l5_goods_to_bots(doc.goods_items)
    if doc.equipment:
        ast_out["loop_LX"] = [
            {"LX": {"LX01": "1"}, "loop_N7": [equipment_ref_to_bots(eq) for eq in doc.equipment]}
        ]
    l3 = _l3_304_to_bots(doc)
    if l3:
        ast_out["L3"] = l3


def _v1_vessel_to_bots(vessel: OceanVesselVoyage) -> JsonDict:
    v1: JsonDict = {}
    put_if(v1, "V101", vessel.vessel_code)
    put_if(v1, "V102", vessel.vessel_name)
    put_if(v1, "V103", vessel.country)
    put_if(v1, "V104", vessel.voyage_number)
    put_if(v1, "V105", vessel.carrier_scac)
    return v1


def _l5_goods_to_bots(goods_items: tuple[ShippingGoodsItem, ...]) -> list[JsonValue]:
    l5_rows: list[JsonValue] = []
    for idx, gi in enumerate(goods_items, start=1):
        l5: JsonDict = {"L501": gi.item_number or str(idx)}
        put_if(l5, "L502", gi.description)
        put_if(l5, "L503", gi.commodity_code)
        l5_rows.append(l5)
    return l5_rows


def _l3_304_to_bots(doc: ShippingInstructions) -> JsonDict:
    l3: JsonDict = {}
    if doc.total_weight is not None:
        l3["L301"] = format_compact_number(doc.total_weight.value)
        l3["L312"] = WEIGHT_UNITS.to_code(doc.total_weight.unit)
    if doc.total_packages is not None:
        l3["L311"] = str(doc.total_packages)
    return l3
