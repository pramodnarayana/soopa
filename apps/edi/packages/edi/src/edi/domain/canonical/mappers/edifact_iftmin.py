"""Bidirectional Canonical Mapper for EDIFACT IFTMIN (Transport Instruction)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.edifact_codes import EDIFACT_LOCATION_ROLES, EDIFACT_UNIT_CODES
from edi.domain.canonical.envelope import (
    WeightQuantity,
    format_compact_number,
    opt_dict,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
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
    parse_mea_quantity,
    resolve_edifact_version_family,
    rff_references_to_bots,
)
from edi.domain.canonical.mappers._x12_common import put_if
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.ocean_shipment_status_315 import (
    OceanPortCall,
    OceanVesselVoyage,
)
from edi.domain.canonical.schemas.shipping_instructions import (
    ShippingGoodsItem,
    ShippingInstructions,
)
from edi.domain.canonical.x12_codes import PACKAGING_TYPES
from edi.domain.transaction.enums import EdiStandard

__all__ = ["EdifactIftminMapper"]


class EdifactIftminMapper:
    """Bidirectional pure domain mapper for EDIFACT IFTMIN <-> ShippingInstructions."""

    standard: EdiStandard = EdiStandard.EDIFACT
    transaction_type: str = "IFTMIN"
    document_type: str = ShippingInstructions.DOCUMENT_TYPE
    schema_version: str = ShippingInstructions.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots EDIFACT IFTMIN AST dict into canonical ShippingInstructions."""
        bgm = opt_dict(ast_dict, "BGM")
        shipment_id = bgm_document_number(bgm)
        if shipment_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="BGM.C106.1004", document_type=self.document_type
                )
            )
        legs = collect_tdt_legs(ast_dict)
        first_leg = legs[0] if legs else None
        vessel = (
            OceanVesselVoyage(
                vessel_code=first_leg.vessel_id,
                vessel_name=first_leg.vessel_name,
                voyage_number=first_leg.voyage_flight,
                carrier_scac=first_leg.carrier_scac,
            )
            if first_leg
            else None
        )
        ports: list[OceanPortCall] = []
        for tdt_item in opt_loop_or_segment_list(ast_dict, "TDT"):
            for loc_item in opt_loop_or_segment_list(tdt_item, "LOC"):
                loc = opt_dict(loc_item, "LOC")
                qual = opt_str(loc, "3227")
                if qual:
                    ports.append(
                        OceanPortCall(
                            port_function=(
                                EDIFACT_LOCATION_ROLES.to_label(qual)
                                if EDIFACT_LOCATION_ROLES.is_known(qual)
                                else qual
                            ),
                            port_code=opt_str(loc, "C517.3225"),
                            port_name=opt_str(loc, "C517.3224"),
                        )
                    )

        goods: list[ShippingGoodsItem] = []
        for gid_item in opt_loop_or_segment_list(ast_dict, "GID"):
            gid = opt_dict(gid_item, "GID")
            pkg_code = opt_str(gid, "C213.7065")
            notes = collect_ftx_notes(gid_item)
            weight: WeightQuantity | None = None
            for mea_item in opt_loop_or_segment_list(gid_item, "MEA"):
                parsed = parse_mea_quantity(opt_dict(mea_item, "MEA"))
                if parsed is not None:
                    weight = WeightQuantity(
                        value=parsed[1].value,
                        unit=parsed[1].unit or EDIFACT_UNIT_CODES.to_label("KGM"),
                    )
                    break
            goods.append(
                ShippingGoodsItem(
                    item_number=opt_str(gid, "1496"),
                    package_count=opt_int(gid, "C213.7224"),
                    packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
                    description=notes[0].text if notes else None,
                    weight=weight,
                )
            )

        doc = ShippingInstructions(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            shipment_id=shipment_id,
            carrier_scac=first_leg.carrier_scac if first_leg else None,
            purpose=bgm_function_label(bgm),
            vessel=vessel,
            ports=tuple(ports),
            references=tuple(collect_rff_references(ast_dict)),
            dates=tuple(collect_dtm_events(ast_dict)),
            parties=tuple(collect_nad_parties(ast_dict)),
            notes=tuple(collect_ftx_notes(ast_dict)),
            equipment=tuple(collect_eqd_equipment(ast_dict)),
            goods_items=tuple(goods),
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
        """Validate a Business JSON payload dict against EDIFACT IFTMIN ShippingInstructions."""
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
        """Convert canonical ShippingInstructions back into Bots EDIFACT IFTMIN AST."""
        doc_res = ShippingInstructions.from_dict(business_payload, expected_standard=self.standard)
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
                doc_code="700",
                doc_number=doc.shipment_id,
                function_label=doc.purpose,
                version_family=version_family,
            )
        }
        return _populate_iftmin_ast(ast_out, doc)


def _populate_iftmin_ast(
    ast_out: JsonDict, doc: ShippingInstructions
) -> Result[JsonDict, CanonicalMappingError]:
    if doc.dates:
        ast_out["DTM"] = dtm_events_to_bots(doc.dates)
    if doc.notes:
        ast_out["FTX"] = ftx_notes_to_bots(doc.notes)
    if doc.references:
        ast_out["loop_RFF"] = rff_references_to_bots(doc.references, as_loop=True)
    if doc.vessel is not None or doc.ports:
        tdt_res = _build_tdt_loop(doc)
        if tdt_res.is_err:
            return Result.fail(tdt_res.unwrap_err())
        ast_out["loop_TDT"] = [tdt_res.unwrap()]
    if doc.parties:
        ast_out["loop_NAD"] = [nad_party_to_bots(p) for p in doc.parties]
    if doc.goods_items:
        ast_out["loop_GID"] = _build_gid_loops(doc.goods_items)
    if doc.equipment:
        ast_out["loop_EQD"] = [eqd_to_bots(eq) for eq in doc.equipment]
    return Result.ok(ast_out)


def _build_tdt_loc_rows(
    ports: tuple[OceanPortCall, ...],
) -> Result[list[JsonValue], CanonicalMappingError]:
    loc_rows: list[JsonValue] = []
    for idx, port in enumerate(ports):
        if not EDIFACT_LOCATION_ROLES.is_known(port.port_function):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported EDIFACT port_function '{port.port_function}' "
                        f"at 'ports[{idx}].port_function'."
                    ),
                    details={
                        "field_path": f"ports[{idx}].port_function",
                        "document_type": ShippingInstructions.DOCUMENT_TYPE,
                    },
                )
            )
        loc: JsonDict = {"3227": EDIFACT_LOCATION_ROLES.to_code(port.port_function)}
        put_if(loc, "C517.3225", port.port_code)
        put_if(loc, "C517.3224", port.port_name)
        loc_rows.append({"LOC": loc})
    return Result.ok(loc_rows)


def _build_tdt_loop(doc: ShippingInstructions) -> Result[JsonDict, CanonicalMappingError]:
    tdt: JsonDict = {"8051": "20", "C220.8067": "1"}
    if doc.vessel is not None:
        put_if(tdt, "8028", doc.vessel.voyage_number)
        put_if(tdt, "C040.3127", doc.vessel.carrier_scac or doc.carrier_scac)
        put_if(tdt, "C222.8213", doc.vessel.vessel_code)
        put_if(tdt, "C222.8212", doc.vessel.vessel_name)
    elif doc.carrier_scac:
        tdt["C040.3127"] = doc.carrier_scac
    tdt_entry: JsonDict = {"TDT": tdt}
    if doc.ports:
        loc_res = _build_tdt_loc_rows(doc.ports)
        if loc_res.is_err:
            return Result.fail(loc_res.unwrap_err())
        tdt_entry["loop_LOC"] = loc_res.unwrap()
    return Result.ok(tdt_entry)


def _build_gid_loops(goods_items: tuple[ShippingGoodsItem, ...]) -> list[JsonValue]:
    gid_loops: list[JsonValue] = []
    for idx, gi in enumerate(goods_items, start=1):
        gid: JsonDict = {"1496": gi.item_number or str(idx)}
        if gi.package_count is not None:
            gid["C213.7224"] = str(gi.package_count)
        put_if(
            gid,
            "C213.7065",
            PACKAGING_TYPES.to_code(gi.packaging) if gi.packaging else None,
        )
        gid_entry: JsonDict = {"GID": gid}
        if gi.description:
            gid_entry["FTX"] = [{"4451": "AAA", "C108.4440#1": gi.description}]
        if gi.weight is not None:
            gid_entry["loop_MEA"] = [
                {
                    "MEA": {
                        "6311": "AAE",
                        "C502.6313": "WT",
                        "C174.6411": EDIFACT_UNIT_CODES.to_code(gi.weight.unit),
                        "C174.6314": format_compact_number(gi.weight.value),
                    }
                }
            ]
        gid_loops.append(gid_entry)
    return gid_loops
