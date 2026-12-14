"""Bidirectional Canonical Mapper for ANSI X12 856 (Advance Ship Notice)."""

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
    build_weight,
    collect_dtm_segments,
    collect_parties,
    collect_ref_segments,
    dtm_segments_to_bots,
    party_to_bots,
    put_if,
    ref_segments_to_bots,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.advance_ship_notice import (
    AdvanceShipNotice,
    AsnHierarchyNode,
    AsnProductIdentifier,
)
from edi.domain.canonical.x12_codes import (
    EQUIPMENT_TYPES,
    HL_LEVEL_CODES,
    PACKAGING_TYPES,
    PRODUCT_ID_TYPES,
    PURPOSE_TYPES,
    TRANSPORT_METHODS,
    WEIGHT_TYPES,
    WEIGHT_UNITS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12AdvanceShipNotice856Mapper"]


def _parse_lin_product_ids(lin: JsonDict) -> tuple[AsnProductIdentifier, ...]:
    items: list[AsnProductIdentifier] = []
    for qual_key, val_key in (
        ("LIN02", "LIN03"),
        ("LIN04", "LIN05"),
        ("LIN06", "LIN07"),
        ("LIN08", "LIN09"),
    ):
        qual = opt_str(lin, qual_key)
        val = opt_str(lin, val_key)
        if qual and val:
            items.append(AsnProductIdentifier(type=PRODUCT_ID_TYPES.to_label(qual), value=val))
    return tuple(items)


def _parse_td5_legs(container: JsonDict) -> tuple[TransportRouteLeg, ...]:
    legs: list[TransportRouteLeg] = []
    for td5 in opt_dict_list(container, "TD5"):
        tm_code = opt_str(td5, "TD504")
        legs.append(
            TransportRouteLeg(
                sequence=opt_str(td5, "TD501"),
                carrier_scac=opt_str(td5, "TD503"),
                routing_method=TRANSPORT_METHODS.to_label(tm_code) if tm_code else None,
                service_level=opt_str(td5, "TD512"),
            )
        )
    return tuple(legs)


def _parse_td3_equipment(container: JsonDict) -> tuple[EquipmentRef, ...]:
    items: list[EquipmentRef] = []
    for td3 in opt_dict_list(container, "TD3"):
        number = opt_str(td3, "TD303")
        if not number:
            continue
        type_code = opt_str(td3, "TD301")
        seal = opt_str(td3, "TD309")
        items.append(
            EquipmentRef(
                initial=opt_str(td3, "TD302"),
                number=number,
                equipment_type=EQUIPMENT_TYPES.to_label(type_code) if type_code else None,
                weight=build_weight(td3, value_key="TD305", unit_key="TD306", type_key="TD304"),
                seal_numbers=(seal,) if seal else (),
            )
        )
    return tuple(items)


def _parse_hl_node(
    hl_item: JsonDict, *, document_type: str, field_path: str
) -> Result[AsnHierarchyNode, CanonicalMappingError]:
    hl = opt_dict(hl_item, "HL")
    node_id = opt_str(hl, "HL01")
    level_code = opt_str(hl, "HL03")
    if node_id is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.HL.HL01", document_type=document_type
            )
        )
    if level_code is None:
        return Result.fail(
            CanonicalMappingError.missing_field(
                field_path=f"{field_path}.HL.HL03", document_type=document_type
            )
        )
    if not HL_LEVEL_CODES.is_known(level_code):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Unsupported X12 856 HL03 level code '{level_code}'.",
                details={"field_path": f"{field_path}.HL.HL03", "document_type": document_type},
            )
        )

    td1_rows = opt_dict_list(hl_item, "TD1")
    first_td1 = td1_rows[0] if td1_rows else {}
    pkg_code = opt_str(first_td1, "TD101")
    prf = opt_dict(hl_item, "PRF")
    lin = opt_dict(hl_item, "LIN")
    sn1 = opt_dict(hl_item, "SN1")
    pid_rows = opt_dict_list(hl_item, "PID")
    desc = opt_str(pid_rows[0], "PID05") if pid_rows else None
    marks = tuple(
        val
        for man in opt_dict_list(hl_item, "MAN")
        if (val := opt_str(man, "MAN02") or opt_str(man, "MAN03")) is not None
    )
    qty_unit_code = opt_str(sn1, "SN103")

    return Result.ok(
        AsnHierarchyNode(
            id=node_id,
            parent_id=opt_str(hl, "HL02"),
            level=HL_LEVEL_CODES.to_label(level_code),
            packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
            package_count=opt_int(first_td1, "TD102"),
            weight=build_weight(first_td1, value_key="TD107", unit_key="TD108", type_key="TD106"),
            purchase_order_number=opt_str(prf, "PRF01"),
            order_date=format_iso_date(opt_str(prf, "PRF04")),
            line_number=opt_str(lin, "LIN01"),
            product_ids=_parse_lin_product_ids(lin),
            description=desc,
            quantity_shipped=opt_float(sn1, "SN102"),
            quantity_unit=PACKAGING_TYPES.to_label(qty_unit_code) if qty_unit_code else None,
            marks=marks,
            references=tuple(collect_ref_segments(hl_item)),
            dates=tuple(collect_dtm_segments(hl_item)),
            parties=tuple(collect_parties(hl_item)),
            transport_legs=_parse_td5_legs(hl_item),
            equipment=_parse_td3_equipment(hl_item),
        )
    )


def _hl_lin_to_bots(node: AsnHierarchyNode) -> JsonDict:
    lin: JsonDict = {}
    put_if(lin, "LIN01", node.line_number)
    for pair, pid in zip(
        (("LIN02", "LIN03"), ("LIN04", "LIN05"), ("LIN06", "LIN07"), ("LIN08", "LIN09")),
        node.product_ids,
        strict=False,
    ):
        lin[pair[0]] = PRODUCT_ID_TYPES.to_code(pid.type)
        lin[pair[1]] = pid.value
    return lin


def _hl_td1_to_bots(node: AsnHierarchyNode) -> JsonDict:
    td1: JsonDict = {}
    put_if(
        td1,
        "TD101",
        PACKAGING_TYPES.to_code(node.packaging) if node.packaging else None,
    )
    if node.package_count is not None:
        td1["TD102"] = str(node.package_count)
    if node.weight is not None:
        put_if(
            td1,
            "TD106",
            WEIGHT_TYPES.to_code(node.weight.type) if node.weight.type else None,
        )
        td1["TD107"] = format_compact_number(node.weight.value)
        td1["TD108"] = WEIGHT_UNITS.to_code(node.weight.unit)
    return td1


def _hl_td5_to_bots(node: AsnHierarchyNode) -> list[JsonValue]:
    td5_rows: list[JsonValue] = []
    for leg in node.transport_legs:
        td5: JsonDict = {}
        put_if(td5, "TD501", leg.sequence)
        if leg.carrier_scac:
            td5["TD502"] = "2"
            td5["TD503"] = leg.carrier_scac
        put_if(
            td5,
            "TD504",
            TRANSPORT_METHODS.to_code(leg.routing_method) if leg.routing_method else None,
        )
        put_if(td5, "TD512", leg.service_level)
        td5_rows.append(td5)
    return td5_rows


def _hl_td3_to_bots(node: AsnHierarchyNode) -> list[JsonValue]:
    td3_rows: list[JsonValue] = []
    for eq in node.equipment:
        td3: JsonDict = {"TD303": eq.number}
        put_if(
            td3,
            "TD301",
            EQUIPMENT_TYPES.to_code(eq.equipment_type) if eq.equipment_type else None,
        )
        put_if(td3, "TD302", eq.initial)
        if eq.weight is not None:
            td3["TD305"] = format_compact_number(eq.weight.value)
            td3["TD306"] = WEIGHT_UNITS.to_code(eq.weight.unit)
        if eq.seal_numbers:
            td3["TD309"] = eq.seal_numbers[0]
        td3_rows.append(td3)
    return td3_rows


def _hl_append_cargo_fields(node: AsnHierarchyNode, out: JsonDict) -> None:
    if node.product_ids or node.line_number:
        out["LIN"] = _hl_lin_to_bots(node)
    if node.quantity_shipped is not None:
        sn1: JsonDict = {"SN102": format_compact_number(node.quantity_shipped)}
        if node.quantity_unit:
            sn1["SN103"] = PACKAGING_TYPES.to_code(node.quantity_unit)
        out["SN1"] = sn1
    if node.purchase_order_number:
        prf: JsonDict = {"PRF01": node.purchase_order_number}
        put_if(prf, "PRF04", unformat_x12_date(node.order_date))
        out["PRF"] = prf
    if node.description:
        out["PID"] = [{"PID01": "F", "PID05": node.description}]


def _hl_append_transport_and_meta(node: AsnHierarchyNode, out: JsonDict) -> None:
    if node.packaging or node.package_count is not None or node.weight is not None:
        out["TD1"] = [_hl_td1_to_bots(node)]
    if node.transport_legs:
        out["TD5"] = _hl_td5_to_bots(node)
    if node.equipment:
        out["TD3"] = _hl_td3_to_bots(node)
    if node.references:
        out["REF"] = ref_segments_to_bots(node.references)
    if node.marks:
        out["MAN"] = [{"MAN01": "GM", "MAN02": m} for m in node.marks]
    if node.dates:
        out["DTM"] = dtm_segments_to_bots(node.dates)
    if node.parties:
        out["loop_N1"] = [party_to_bots(p) for p in node.parties]


def _hl_node_to_bots(node: AsnHierarchyNode) -> JsonDict:
    hl: JsonDict = {"HL01": node.id, "HL03": HL_LEVEL_CODES.to_code(node.level)}
    put_if(hl, "HL02", node.parent_id)
    out: JsonDict = {"HL": hl}
    _hl_append_cargo_fields(node, out)
    _hl_append_transport_and_meta(node, out)
    return out


class X12AdvanceShipNotice856Mapper:
    """Bidirectional pure domain mapper for X12 856 <-> AdvanceShipNotice."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = "856"
    document_type: str = AdvanceShipNotice.DOCUMENT_TYPE
    schema_version: str = AdvanceShipNotice.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 856 AST dict into canonical AdvanceShipNotice."""
        bsn = opt_dict(ast_dict, "BSN")
        asn_id = opt_str(bsn, "BSN02")
        if asn_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="BSN.BSN02", document_type=self.document_type
                )
            )
        hl_items = opt_loop_or_segment_list(ast_dict, "HL")
        if not hl_items:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="loop_HL", document_type=self.document_type
                )
            )
        nodes: list[AsnHierarchyNode] = []
        for idx, hl_item in enumerate(hl_items):
            node_res = _parse_hl_node(
                hl_item, document_type=self.document_type, field_path=f"loop_HL[{idx}]"
            )
            if node_res.is_err:
                return Result.fail(node_res.unwrap_err())
            nodes.append(node_res.unwrap())

        purpose_code = opt_str(bsn, "BSN01")
        ctt = opt_dict(ast_dict, "CTT")
        doc = AdvanceShipNotice(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            asn_id=asn_id,
            purpose=PURPOSE_TYPES.to_label(purpose_code) if purpose_code else None,
            ship_date=format_iso_date(opt_str(bsn, "BSN03")),
            ship_time=format_iso_time(opt_str(bsn, "BSN04")),
            hierarchical_structure_code=opt_str(bsn, "BSN05"),
            totals_quantity=opt_float(ctt, "CTT01"),
            dates=tuple(collect_dtm_segments(ast_dict)),
            hierarchy_nodes=tuple(nodes),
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
        """Validate a Business JSON payload dict against X12 856 AdvanceShipNotice rules."""
        doc_res = AdvanceShipNotice.from_dict(business_payload, expected_standard=self.standard)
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
        """Convert canonical AdvanceShipNotice payload back into Bots X12 856 AST."""
        doc_res = AdvanceShipNotice.from_dict(business_payload, expected_standard=self.standard)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        bsn: JsonDict = {"BSN02": doc.asn_id}
        put_if(bsn, "BSN01", PURPOSE_TYPES.to_code(doc.purpose) if doc.purpose else "00")
        put_if(bsn, "BSN03", unformat_x12_date(doc.ship_date))
        put_if(bsn, "BSN04", unformat_x12_time(doc.ship_time))
        put_if(bsn, "BSN05", doc.hierarchical_structure_code)

        ast_out: JsonDict = {"BSN": bsn}
        if doc.dates:
            ast_out["DTM"] = dtm_segments_to_bots(doc.dates)
        ast_out["loop_HL"] = [_hl_node_to_bots(node) for node in doc.hierarchy_nodes]
        if doc.totals_quantity is not None:
            ast_out["CTT"] = {"CTT01": format_compact_number(doc.totals_quantity)}
        else:
            ast_out["CTT"] = {"CTT01": str(len(doc.hierarchy_nodes))}
        return Result.ok(ast_out)
