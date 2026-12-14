"""Bidirectional Canonical Mapper for ANSI X12 204 (Motor Carrier Load Tender)."""

from __future__ import annotations

from typing import Protocol

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    Note,
    Reference,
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
    build_volume,
    build_weight,
    collect_date_events,
    collect_equipment_refs,
    collect_notes,
    collect_parties,
    collect_references,
    date_events_to_bots,
    equipment_ref_to_bots,
    notes_to_k1,
    notes_to_nte,
    parse_party,
    party_to_bots,
    put_if,
    references_to_l11,
    references_to_n9,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import (
    CanonicalMappedDocument,
    CanonicalMappingError,
)
from edi.domain.canonical.schemas.load_tender_204 import (
    CommodityLine204,
    HandlingUnit204,
    InterlineCarrier204,
    LoadTender204,
    LoadTenderTotals204,
    Order204,
    PalletInfo204,
    ProductIdentifier204,
    Stop204,
)
from edi.domain.canonical.x12_codes import (
    APPLICATION_TYPES,
    PACKAGING_TYPES,
    PALLET_EXCHANGE_TYPES,
    PAYMENT_METHODS,
    PRODUCT_ID_TYPES,
    PURPOSE_TYPES,
    STOP_TYPES,
    TRANSPORT_METHODS,
    VOLUME_UNITS,
    WEIGHT_TYPES,
    WEIGHT_UNITS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12LoadTender204Mapper"]


class _X12204Dialect(Protocol):
    """Strategy interface encapsulating X12 204 tag differences across versions."""

    def encode_references(self, refs: tuple[Reference, ...], target: JsonDict) -> None: ...

    def encode_notes(self, notes: tuple[Note, ...], target: JsonDict) -> None: ...

    def append_instructions(self, ast_out: JsonDict, instructions: tuple[str, ...]) -> None: ...

    def append_shipment_lading(self, ast_out: JsonDict, doc: LoadTender204) -> None: ...


class _V4010Dialect:
    """X12 004010+ 204 dialect (`L11`, `NTE`, `AT5`, stop-nested `loop_L5`/`LAD`)."""

    def encode_references(self, refs: tuple[Reference, ...], target: JsonDict) -> None:
        if refs:
            target["L11"] = references_to_l11(refs)

    def encode_notes(self, notes: tuple[Note, ...], target: JsonDict) -> None:
        if notes:
            target["NTE"] = notes_to_nte(notes)

    def append_instructions(self, ast_out: JsonDict, instructions: tuple[str, ...]) -> None:
        if instructions:
            ast_out["AT5"] = [{"AT503": text} for text in instructions]

    def append_shipment_lading(self, ast_out: JsonDict, doc: LoadTender204) -> None:
        if not doc.commodities and not doc.handling_units:
            return
        stops_node = ast_out.get("loop_S5")
        if (
            not isinstance(stops_node, list)
            or not stops_node
            or not isinstance(stops_node[0], dict)
        ):
            return
        first_stop = stops_node[0]
        if doc.commodities and "loop_L5" not in first_stop:
            first_stop["loop_L5"] = [_commodity_to_bots(comm) for comm in doc.commodities]
        if doc.handling_units and "LAD" not in first_stop:
            first_stop["LAD"] = [_handling_unit_to_bots(hu) for hu in doc.handling_units]


class _V3040Dialect:
    """Legacy X12 003040 204 dialect (`N9`, `K1`, `H3`, top-level `loop_LX`)."""

    def encode_references(self, refs: tuple[Reference, ...], target: JsonDict) -> None:
        if refs:
            target["N9"] = references_to_n9(refs)

    def encode_notes(self, notes: tuple[Note, ...], target: JsonDict) -> None:
        if notes:
            target["K1"] = notes_to_k1(notes)

    def append_instructions(self, ast_out: JsonDict, instructions: tuple[str, ...]) -> None:
        if instructions:
            ast_out["H3"] = [{"H302": text} for text in instructions]

    def append_shipment_lading(self, ast_out: JsonDict, doc: LoadTender204) -> None:
        if not doc.commodities and not doc.handling_units:
            return
        lx_entry: JsonDict = {"LX": {"LX01": "1"}}
        if doc.commodities:
            lx_entry["L5"] = [_commodity_to_l5_dict(comm) for comm in doc.commodities]
        if doc.handling_units:
            lx_entry["LAD"] = [_handling_unit_to_bots(hu) for hu in doc.handling_units]
        ast_out["loop_LX"] = [lx_entry]


_V4010_DIALECT = _V4010Dialect()
_V3040_DIALECT = _V3040Dialect()


def _resolve_dialect(
    standard_version: str | None,
    *,
    document_type: str,
) -> Result[_X12204Dialect, CanonicalMappingError]:
    family_res = resolve_x12_version_family(standard_version, document_type=document_type)
    if family_res.is_err:
        return Result.fail(family_res.unwrap_err())
    if family_res.unwrap() == "003":
        return Result.ok(_V3040_DIALECT)
    return Result.ok(_V4010_DIALECT)


def _collect_handling_instructions(container: JsonDict) -> list[str]:
    instructions: list[str] = []
    for item in opt_dict_list(container, "AT5"):
        desc = opt_str(item, "AT503") or opt_str(item, "AT501") or opt_str(item, "AT502")
        if desc:
            instructions.append(desc)
    for item in opt_dict_list(container, "H3"):
        desc = opt_str(item, "H302") or opt_str(item, "H301")
        if desc:
            instructions.append(desc)
    return instructions


def _parse_pallets(pld: JsonDict) -> PalletInfo204 | None:
    if not pld:
        return None
    quantity = opt_int(pld, "PLD01")
    if quantity is None:
        return None
    exchange_code = opt_str(pld, "PLD02")
    return PalletInfo204(
        quantity=quantity,
        exchange=PALLET_EXCHANGE_TYPES.to_label(exchange_code) if exchange_code else None,
        weight=build_weight(pld, value_key="PLD04", unit_key="PLD03"),
    )


def _parse_handling_unit(lad: JsonDict) -> HandlingUnit204 | None:
    if not lad:
        return None
    product_ids: list[ProductIdentifier204] = []
    for qual_key, val_key in (("LAD07", "LAD08"), ("LAD09", "LAD10"), ("LAD11", "LAD12")):
        qual = opt_str(lad, qual_key)
        val = opt_str(lad, val_key)
        if qual and val:
            product_ids.append(
                ProductIdentifier204(type=PRODUCT_ID_TYPES.to_label(qual), value=val)
            )
    pkg_code = opt_str(lad, "LAD01")
    return HandlingUnit204(
        packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
        quantity=opt_float(lad, "LAD02"),
        unit_weight=build_weight(lad, value_key="LAD04", unit_key="LAD03"),
        weight=build_weight(lad, value_key="LAD06", unit_key="LAD05"),
        product_ids=tuple(product_ids),
        description=opt_str(lad, "LAD13"),
        declared_value=opt_str(lad, "LAD14"),
    )


def _collect_handling_units(container: JsonDict) -> list[HandlingUnit204]:
    units: list[HandlingUnit204] = []
    for lad in opt_dict_list(container, "LAD"):
        parsed = _parse_handling_unit(lad)
        if parsed is not None:
            units.append(parsed)
    return units


def _parse_commodity_pair(l5: JsonDict, at8: JsonDict) -> CommodityLine204:
    weight = build_weight(at8, value_key="AT803", unit_key="AT802", type_key="AT801")
    commodity_code = opt_str(l5, "L503") or opt_str(l5, "L509")
    commodity_qual = opt_str(l5, "L504") or opt_str(l5, "L508")
    pkg_code = opt_str(l5, "L505")
    return CommodityLine204(
        line_number=opt_str(l5, "L501"),
        description=opt_str(l5, "L502"),
        commodity_code=commodity_code,
        commodity_code_type=commodity_qual,
        packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
        marks_and_numbers=opt_str(l5, "L506"),
        marks_type=opt_str(l5, "L507"),
        weight=weight,
        quantity=opt_float(at8, "AT804"),
        volume=build_volume(at8, value_key="AT807", unit_key="AT806"),
    )


def _collect_commodities(container: JsonDict) -> list[CommodityLine204]:
    commodities: list[CommodityLine204] = []
    for l5_loop in opt_dict_list(container, "loop_L5"):
        l5 = opt_dict(l5_loop, "L5")
        at8 = opt_dict(l5_loop, "AT8")
        if l5 or at8:
            commodities.append(_parse_commodity_pair(l5, at8))
    for l5 in opt_dict_list(container, "L5"):
        if l5:
            commodities.append(_parse_commodity_pair(l5, {}))
    return commodities


def _parse_order(oid_loop: JsonDict) -> Order204:
    oid = opt_dict(oid_loop, "OID") or oid_loop
    pkg_code = opt_str(oid, "OID04")
    return Order204(
        order_id=opt_str(oid, "OID01"),
        purchase_order_number=opt_str(oid, "OID02"),
        reference_id=opt_str(oid, "OID03"),
        packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
        quantity=opt_float(oid, "OID05"),
        weight=build_weight(oid, value_key="OID07", unit_key="OID06"),
        volume=build_volume(oid, value_key="OID09", unit_key="OID08"),
        dates=tuple(collect_date_events(oid_loop)),
        handling_units=tuple(_collect_handling_units(oid_loop)),
        commodities=tuple(_collect_commodities(oid_loop)),
    )


def _collect_orders(container: JsonDict) -> list[Order204]:
    orders: list[Order204] = []
    for oid_loop in opt_dict_list(container, "loop_OID"):
        orders.append(_parse_order(oid_loop))
    if not orders and "OID" in container:
        for oid in opt_dict_list(container, "OID"):
            orders.append(_parse_order({"OID": oid}))
    return orders


def _collect_interline(container: JsonDict) -> list[InterlineCarrier204]:
    carriers: list[InterlineCarrier204] = []
    for ms3 in opt_dict_list(container, "MS3"):
        scac = opt_str(ms3, "MS301")
        seq = opt_str(ms3, "MS302")
        if scac and seq:
            tm_code = opt_str(ms3, "MS304")
            carriers.append(
                InterlineCarrier204(
                    scac=scac,
                    routing_sequence=seq,
                    city=opt_str(ms3, "MS303"),
                    transport_method=TRANSPORT_METHODS.to_label(tm_code) if tm_code else None,
                    state=opt_str(ms3, "MS305"),
                )
            )
    return carriers


def _pallets_to_bots(pallets: PalletInfo204) -> JsonDict:
    pld: JsonDict = {"PLD01": str(pallets.quantity)}
    put_if(
        pld,
        "PLD02",
        PALLET_EXCHANGE_TYPES.to_code(pallets.exchange) if pallets.exchange else None,
    )
    if pallets.weight is not None:
        pld["PLD03"] = WEIGHT_UNITS.to_code(pallets.weight.unit)
        pld["PLD04"] = format_compact_number(pallets.weight.value)
    return pld


def _handling_unit_to_bots(unit: HandlingUnit204) -> JsonDict:
    lad: JsonDict = {}
    put_if(lad, "LAD01", PACKAGING_TYPES.to_code(unit.packaging) if unit.packaging else None)
    if unit.quantity is not None:
        lad["LAD02"] = format_compact_number(unit.quantity)
    if unit.unit_weight is not None:
        lad["LAD03"] = WEIGHT_UNITS.to_code(unit.unit_weight.unit)
        lad["LAD04"] = format_compact_number(unit.unit_weight.value)
    if unit.weight is not None:
        lad["LAD05"] = WEIGHT_UNITS.to_code(unit.weight.unit)
        lad["LAD06"] = format_compact_number(unit.weight.value)
    for pair_keys, pid in zip(
        (("LAD07", "LAD08"), ("LAD09", "LAD10"), ("LAD11", "LAD12")),
        unit.product_ids,
        strict=False,
    ):
        lad[pair_keys[0]] = PRODUCT_ID_TYPES.to_code(pid.type)
        lad[pair_keys[1]] = pid.value
    put_if(lad, "LAD13", unit.description)
    put_if(lad, "LAD14", unit.declared_value)
    return lad


def _commodity_to_l5_dict(comm: CommodityLine204) -> JsonDict:
    l5: JsonDict = {}
    put_if(l5, "L501", comm.line_number)
    put_if(l5, "L502", comm.description)
    put_if(l5, "L503", comm.commodity_code)
    put_if(l5, "L504", comm.commodity_code_type)
    put_if(l5, "L505", PACKAGING_TYPES.to_code(comm.packaging) if comm.packaging else None)
    put_if(l5, "L506", comm.marks_and_numbers)
    put_if(l5, "L507", comm.marks_type)
    return l5


def _commodity_to_bots(comm: CommodityLine204) -> JsonDict:
    comm_out: JsonDict = {}
    l5 = _commodity_to_l5_dict(comm)
    if l5:
        comm_out["L5"] = l5

    at8: JsonDict = {}
    if comm.weight is not None:
        put_if(
            at8,
            "AT801",
            WEIGHT_TYPES.to_code(comm.weight.type) if comm.weight.type else None,
        )
        at8["AT802"] = WEIGHT_UNITS.to_code(comm.weight.unit)
        at8["AT803"] = format_compact_number(comm.weight.value)
    if comm.quantity is not None:
        at8["AT804"] = format_compact_number(comm.quantity)
    if comm.volume is not None:
        put_if(
            at8,
            "AT806",
            VOLUME_UNITS.to_code(comm.volume.unit) if comm.volume.unit else None,
        )
        at8["AT807"] = format_compact_number(comm.volume.value)
    if at8:
        comm_out["AT8"] = at8
    return comm_out


def _order_to_bots(order: Order204) -> JsonDict:
    oid: JsonDict = {}
    put_if(oid, "OID01", order.order_id)
    put_if(oid, "OID02", order.purchase_order_number)
    put_if(oid, "OID03", order.reference_id)
    put_if(oid, "OID04", PACKAGING_TYPES.to_code(order.packaging) if order.packaging else None)
    if order.quantity is not None:
        oid["OID05"] = format_compact_number(order.quantity)
    if order.weight is not None:
        oid["OID06"] = WEIGHT_UNITS.to_code(order.weight.unit)
        oid["OID07"] = format_compact_number(order.weight.value)
    if order.volume is not None:
        put_if(
            oid,
            "OID08",
            VOLUME_UNITS.to_code(order.volume.unit) if order.volume.unit else None,
        )
        oid["OID09"] = format_compact_number(order.volume.value)

    order_out: JsonDict = {}
    if oid:
        order_out["OID"] = oid
    if order.dates:
        order_out["G62"] = date_events_to_bots(order.dates)
    if order.handling_units:
        order_out["LAD"] = [_handling_unit_to_bots(hu) for hu in order.handling_units]
    if order.commodities:
        order_out["loop_L5"] = [_commodity_to_bots(comm) for comm in order.commodities]
    return order_out


def _b2_and_b2a_to_bots(doc: LoadTender204) -> tuple[JsonDict, JsonDict]:
    b2: JsonDict = {"B204": doc.shipment_id}
    put_if(b2, "B202", doc.carrier_scac)
    put_if(b2, "B206", PAYMENT_METHODS.to_code(doc.payment_method) if doc.payment_method else None)

    b2a: JsonDict = {}
    put_if(b2a, "B2A01", PURPOSE_TYPES.to_code(doc.purpose) if doc.purpose else None)
    put_if(
        b2a,
        "B2A02",
        APPLICATION_TYPES.to_code(doc.application_type) if doc.application_type else None,
    )
    return b2, b2a


class X12LoadTender204Mapper:
    """Bidirectional pure domain mapper for X12 204 <-> LoadTender204."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = LoadTender204.TRANSACTION_TYPE
    document_type: str = LoadTender204.DOCUMENT_TYPE
    schema_version: str = LoadTender204.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 204 AST dict into a canonical LoadTender204 document."""
        b2 = opt_dict(ast_dict, "B2")
        shipment_id = opt_str(b2, "B204")
        if shipment_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B2.B204",
                    document_type=self.document_type,
                )
            )

        stops_raw = opt_loop_or_segment_list(ast_dict, "S5")
        if not stops_raw:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="loop_S5",
                    document_type=self.document_type,
                )
            )
        stops: list[Stop204] = []
        for idx, stop_item in enumerate(stops_raw):
            stop_res = self._parse_stop(stop_item, index=idx)
            if stop_res.is_err:
                return Result.fail(stop_res.unwrap_err())
            stops.append(stop_res.unwrap())

        b2a = opt_dict(ast_dict, "B2A")
        purpose_code = opt_str(b2a, "B2A01")
        app_type_code = opt_str(b2a, "B2A02")
        payment_code = opt_str(b2, "B206")
        parties = tuple(collect_parties(ast_dict))
        lx_commodities, lx_handling_units = self._collect_lx_items(ast_dict)

        doc = LoadTender204(
            standard_version=standard_version,
            shipment_id=shipment_id,
            carrier_scac=opt_str(b2, "B202"),
            purpose=PURPOSE_TYPES.to_label(purpose_code) if purpose_code else None,
            application_type=APPLICATION_TYPES.to_label(app_type_code) if app_type_code else None,
            payment_method=PAYMENT_METHODS.to_label(payment_code) if payment_code else None,
            references=tuple(collect_references(ast_dict)),
            dates=tuple(collect_date_events(ast_dict)),
            notes=tuple(collect_notes(ast_dict)),
            handling_instructions=tuple(_collect_handling_instructions(ast_dict)),
            parties=parties,
            equipment=tuple(collect_equipment_refs(ast_dict)),
            interline_carriers=tuple(_collect_interline(ast_dict)),
            stops=tuple(stops),
            commodities=lx_commodities,
            handling_units=lx_handling_units,
            totals=self._parse_totals(opt_dict(ast_dict, "L3")),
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
        """Validate a Business JSON payload dict against LoadTender204 schema invariants."""
        doc_res = LoadTender204.from_dict(business_payload)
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

    @staticmethod
    def _append_interline_carriers(
        ast_out: JsonDict,
        doc: LoadTender204,
    ) -> None:
        if doc.interline_carriers:
            ms3_rows: list[JsonValue] = []
            for ic in doc.interline_carriers:
                ms3: JsonDict = {"MS301": ic.scac, "MS302": ic.routing_sequence}
                put_if(ms3, "MS303", ic.city)
                put_if(
                    ms3,
                    "MS304",
                    TRANSPORT_METHODS.to_code(ic.transport_method) if ic.transport_method else None,
                )
                put_if(ms3, "MS305", ic.state)
                ms3_rows.append(ms3)
            ast_out["MS3"] = ms3_rows

    def to_bots_ast(
        self,
        business_payload: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[JsonDict, CanonicalMappingError]:
        """Convert a canonical LoadTender204 Business JSON dict back into Bots X12 204 AST."""
        doc_res = LoadTender204.from_dict(business_payload)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()
        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        dialect_res = _resolve_dialect(effective_version, document_type=self.document_type)
        if dialect_res.is_err:
            return Result.fail(dialect_res.unwrap_err())
        dialect = dialect_res.unwrap()

        b2, b2a = _b2_and_b2a_to_bots(doc)
        ast_out: JsonDict = {"B2": b2}
        if b2a:
            ast_out["B2A"] = b2a

        dialect.encode_references(doc.references, ast_out)
        if doc.dates:
            ast_out["G62"] = date_events_to_bots(doc.dates)
        self._append_interline_carriers(ast_out, doc)
        dialect.append_instructions(ast_out, doc.handling_instructions)
        dialect.encode_notes(doc.notes, ast_out)

        if doc.parties:
            ast_out["loop_N1"] = [party_to_bots(p) for p in doc.parties]
        if doc.equipment:
            ast_out["loop_N7"] = [equipment_ref_to_bots(eq) for eq in doc.equipment]

        stop_loops: list[JsonValue] = []
        for idx, stop in enumerate(doc.stops):
            stop_res = self._stop_to_bots(stop, index=idx, dialect=dialect)
            if stop_res.is_err:
                return Result.fail(stop_res.unwrap_err())
            stop_loops.append(stop_res.unwrap())
        ast_out["loop_S5"] = stop_loops
        dialect.append_shipment_lading(ast_out, doc)

        l3 = self._totals_to_bots(doc.totals)
        if l3:
            ast_out["L3"] = l3
        return Result.ok(ast_out)

    @staticmethod
    def _collect_lx_items(
        ast_dict: JsonDict,
    ) -> tuple[tuple[CommodityLine204, ...], tuple[HandlingUnit204, ...]]:
        commodities: list[CommodityLine204] = []
        handling_units: list[HandlingUnit204] = []
        for lx_loop in opt_dict_list(ast_dict, "loop_LX"):
            commodities.extend(_collect_commodities(lx_loop))
            handling_units.extend(_collect_handling_units(lx_loop))
        return tuple(commodities), tuple(handling_units)

    def _parse_stop(
        self, stop_item: JsonDict, *, index: int
    ) -> Result[Stop204, CanonicalMappingError]:
        s5 = opt_dict(stop_item, "S5")
        seq = opt_int(s5, "S501")
        stop_code = opt_str(s5, "S502")
        if seq is None or seq <= 0:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"loop_S5[{index}].S5.S501",
                    document_type=self.document_type,
                )
            )
        if stop_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"loop_S5[{index}].S5.S502",
                    document_type=self.document_type,
                )
            )

        at8 = opt_dict(stop_item, "AT8")
        weight = build_weight(s5, value_key="S503", unit_key="S504") or build_weight(
            at8, value_key="AT803", unit_key="AT802", type_key="AT801"
        )
        quantity = opt_float(s5, "S505")
        if quantity is None:
            quantity = opt_float(at8, "AT804")
        qty_unit_code = opt_str(s5, "S506")
        volume = build_volume(s5, value_key="S507", unit_key="S508") or build_volume(
            at8, value_key="AT807", unit_key="AT806"
        )

        n1_loops = opt_loop_or_segment_list(stop_item, "N1")
        location = parse_party(n1_loops[0]) if n1_loops else None
        stop_equipment = collect_equipment_refs(stop_item)
        if n1_loops and not stop_equipment:
            stop_equipment = collect_equipment_refs(n1_loops[0])

        return Result.ok(
            Stop204(
                sequence=seq,
                stop_type=STOP_TYPES.to_label(stop_code),
                description=opt_str(s5, "S509"),
                weight=weight,
                quantity=quantity,
                quantity_unit=PACKAGING_TYPES.to_label(qty_unit_code) if qty_unit_code else None,
                volume=volume,
                pallets=_parse_pallets(opt_dict(stop_item, "PLD")),
                appointments=tuple(collect_date_events(stop_item)),
                references=tuple(collect_references(stop_item)),
                notes=tuple(collect_notes(stop_item)),
                location=location,
                orders=tuple(_collect_orders(stop_item)),
                handling_units=tuple(_collect_handling_units(stop_item)),
                commodities=tuple(_collect_commodities(stop_item)),
                equipment=tuple(stop_equipment),
            )
        )

    @staticmethod
    def _parse_totals(l3: JsonDict) -> LoadTenderTotals204 | None:
        if not l3:
            return None
        w_val = opt_float(l3, "L301")
        unit_code = opt_str(l3, "L312") or "L"
        qual_code = opt_str(l3, "L302")
        weight = (
            WeightQuantity(
                value=w_val,
                unit=WEIGHT_UNITS.to_label(unit_code),
                type=WEIGHT_TYPES.to_label(qual_code) if qual_code else None,
            )
            if w_val is not None
            else None
        )
        return LoadTenderTotals204(
            weight=weight,
            freight_rate=opt_str(l3, "L303"),
            rate_type=opt_str(l3, "L304"),
            charge=opt_str(l3, "L305"),
            volume=build_volume(l3, value_key="L309", unit_key="L310"),
            lading_quantity=opt_int(l3, "L311"),
        )

    @classmethod
    def _s5_segment_to_bots(
        cls, stop: Stop204, *, index: int
    ) -> Result[JsonDict, CanonicalMappingError]:
        if not STOP_TYPES.is_known(stop.stop_type):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported X12 204 stop_type '{stop.stop_type}' "
                        f"at 'stops[{index}].stop_type'."
                    ),
                    details={
                        "field_path": f"stops[{index}].stop_type",
                        "document_type": cls.document_type,
                    },
                )
            )
        s5: JsonDict = {
            "S501": str(stop.sequence),
            "S502": STOP_TYPES.to_code(stop.stop_type),
        }
        if stop.weight is not None:
            s5["S503"] = format_compact_number(stop.weight.value)
            s5["S504"] = WEIGHT_UNITS.to_code(stop.weight.unit)
        if stop.quantity is not None:
            s5["S505"] = format_compact_number(stop.quantity)
        put_if(
            s5,
            "S506",
            PACKAGING_TYPES.to_code(stop.quantity_unit) if stop.quantity_unit else None,
        )
        if stop.volume is not None:
            s5["S507"] = format_compact_number(stop.volume.value)
            put_if(
                s5,
                "S508",
                VOLUME_UNITS.to_code(stop.volume.unit) if stop.volume.unit else None,
            )
        put_if(s5, "S509", stop.description)
        return Result.ok(s5)

    @classmethod
    def _stop_to_bots(
        cls, stop: Stop204, *, index: int, dialect: _X12204Dialect
    ) -> Result[JsonDict, CanonicalMappingError]:
        s5_res = cls._s5_segment_to_bots(stop, index=index)
        if s5_res.is_err:
            return Result.fail(s5_res.unwrap_err())
        stop_out: JsonDict = {"S5": s5_res.unwrap()}
        dialect.encode_references(stop.references, stop_out)
        if stop.appointments:
            stop_out["G62"] = date_events_to_bots(stop.appointments)
        if stop.handling_units:
            stop_out["LAD"] = [_handling_unit_to_bots(hu) for hu in stop.handling_units]
        if stop.pallets is not None:
            stop_out["PLD"] = _pallets_to_bots(stop.pallets)
        dialect.encode_notes(stop.notes, stop_out)

        if stop.location is not None:
            stop_out["loop_N1"] = [party_to_bots(stop.location)]
        if stop.commodities:
            stop_out["loop_L5"] = [_commodity_to_bots(comm) for comm in stop.commodities]
        if stop.orders:
            stop_out["loop_OID"] = [_order_to_bots(order) for order in stop.orders]
        if stop.equipment:
            stop_out["loop_N7"] = [equipment_ref_to_bots(eq) for eq in stop.equipment]
        return Result.ok(stop_out)

    @staticmethod
    def _totals_to_bots(totals: LoadTenderTotals204 | None) -> JsonDict:
        if totals is None:
            return {}
        l3: JsonDict = {}
        if totals.weight is not None:
            l3["L301"] = format_compact_number(totals.weight.value)
            put_if(
                l3,
                "L302",
                WEIGHT_TYPES.to_code(totals.weight.type) if totals.weight.type else None,
            )
            put_if(l3, "L312", WEIGHT_UNITS.to_code(totals.weight.unit))
        put_if(l3, "L303", totals.freight_rate)
        put_if(l3, "L304", totals.rate_type)
        put_if(l3, "L305", totals.charge)
        if totals.volume is not None:
            l3["L309"] = format_compact_number(totals.volume.value)
            put_if(
                l3,
                "L310",
                VOLUME_UNITS.to_code(totals.volume.unit) if totals.volume.unit else None,
            )
        if totals.lading_quantity is not None:
            l3["L311"] = str(totals.lading_quantity)
        return l3
