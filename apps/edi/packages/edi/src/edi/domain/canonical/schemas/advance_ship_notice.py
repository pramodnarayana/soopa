"""Canonical Advance Ship Notice (X12 856 & EDIFACT DESADV) Business JSON schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    EquipmentRef,
    MeasureQuantity,
    Note,
    Party,
    Reference,
    TransportRouteLeg,
    WeightQuantity,
    format_iso_date,
    opt_float,
    opt_int,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_str_list,
    parse_weight_field,
    put_list,
    put_str,
    req_str,
    resolve_multi_standard,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import (
    HL_LEVEL_CODES,
    PACKAGING_TYPES,
    PRODUCT_ID_TYPES,
    PURPOSE_TYPES,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "AdvanceShipNotice",
    "AsnHierarchyNode",
    "AsnProductIdentifier",
]

_STANDARD_TO_TXN: dict[EdiStandard, str] = {
    EdiStandard.X12: "856",
    EdiStandard.EDIFACT: "DESADV",
}


@dataclass(frozen=True, kw_only=True)
class AsnProductIdentifier:
    """Product code / SKU / UPC pair (`LIN02/03`, `LIN04/05`, `LIN.C212`, `PIA`)."""

    type: str
    value: str

    def to_dict(self) -> JsonDict:
        return {"type": self.type, "value": self.value}

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[AsnProductIdentifier, CanonicalMappingError]:
        t_res = req_str(raw, "type", document_type=document_type, field_path=f"{field_path}.type")
        if t_res.is_err:
            return Result.fail(t_res.unwrap_err())
        v_res = req_str(raw, "value", document_type=document_type, field_path=f"{field_path}.value")
        if v_res.is_err:
            return Result.fail(v_res.unwrap_err())
        raw_t = t_res.unwrap()
        label_t = (
            PRODUCT_ID_TYPES.to_label(PRODUCT_ID_TYPES.to_code(raw_t))
            if PRODUCT_ID_TYPES.is_known(raw_t)
            else raw_t
        )
        return Result.ok(cls(type=label_t, value=v_res.unwrap()))


@dataclass(frozen=True, kw_only=True)
class AsnHierarchyNode:
    """Single hierarchy node inside X12 856 (`loop_HL`) or EDIFACT DESADV (`loop_CPS`/`LIN`)."""

    id: str
    parent_id: str | None = None
    level: str

    packaging: str | None = None
    package_count: int | None = None
    weight: WeightQuantity | None = None
    purchase_order_number: str | None = None
    order_date: str | None = None
    line_number: str | None = None
    product_ids: tuple[AsnProductIdentifier, ...] = ()
    description: str | None = None
    quantity_shipped: float | None = None
    quantity_unit: str | None = None

    marks: tuple[str, ...] = ()
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    parties: tuple[Party, ...] = ()
    transport_legs: tuple[TransportRouteLeg, ...] = ()
    equipment: tuple[EquipmentRef, ...] = ()
    measurements: tuple[MeasureQuantity, ...] = ()
    notes: tuple[Note, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"id": self.id}
        put_str(out, "parent_id", self.parent_id)
        out["level"] = self.level
        put_str(out, "packaging", self.packaging)
        if self.package_count is not None:
            out["package_count"] = self.package_count
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        put_str(out, "purchase_order_number", self.purchase_order_number)
        put_str(out, "order_date", self.order_date)
        put_str(out, "line_number", self.line_number)
        put_list(out, "product_ids", [p.to_dict() for p in self.product_ids])
        put_str(out, "description", self.description)
        if self.quantity_shipped is not None:
            out["quantity_shipped"] = self.quantity_shipped
        put_str(out, "quantity_unit", self.quantity_unit)
        if self.marks:
            out["marks"] = list(self.marks)
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "parties", [p.to_dict() for p in self.parties])
        put_list(out, "transport_legs", [t.to_dict() for t in self.transport_legs])
        put_list(out, "equipment", [eq.to_dict() for eq in self.equipment])
        put_list(out, "measurements", [m.to_dict() for m in self.measurements])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, index: int
    ) -> Result[AsnHierarchyNode, CanonicalMappingError]:
        doc_type = AdvanceShipNotice.DOCUMENT_TYPE
        field_prefix = f"hierarchy_nodes[{index}]"
        id_res = req_str(raw, "id", document_type=doc_type, field_path=f"{field_prefix}.id")
        if id_res.is_err:
            return Result.fail(id_res.unwrap_err())
        lvl_res = req_str(raw, "level", document_type=doc_type, field_path=f"{field_prefix}.level")
        if lvl_res.is_err:
            return Result.fail(lvl_res.unwrap_err())
        raw_lvl = lvl_res.unwrap()
        if not HL_LEVEL_CODES.is_known(raw_lvl):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported hierarchy level '{raw_lvl}' at '{field_prefix}.level'.",
                    details={"field_path": f"{field_prefix}.level", "document_type": doc_type},
                )
            )
        norm_level = HL_LEVEL_CODES.to_label(HL_LEVEL_CODES.to_code(raw_lvl))

        collections_res = cls._parse_collections(raw, field_prefix=field_prefix)
        if collections_res.is_err:
            return Result.fail(collections_res.unwrap_err())
        weight, pids, marks, refs, dates, parties, legs, equip, meas, notes = (
            collections_res.unwrap()
        )

        raw_pkg = opt_str(raw, "packaging")
        pkg_val = (
            PACKAGING_TYPES.to_label(PACKAGING_TYPES.to_code(raw_pkg))
            if raw_pkg and PACKAGING_TYPES.is_known(raw_pkg)
            else raw_pkg
        )
        ord_date_raw = opt_str(raw, "order_date")
        ord_date = format_iso_date(ord_date_raw) if ord_date_raw else None

        return Result.ok(
            cls(
                id=id_res.unwrap(),
                parent_id=opt_str(raw, "parent_id"),
                level=norm_level,
                packaging=pkg_val,
                package_count=opt_int(raw, "package_count"),
                weight=weight,
                purchase_order_number=opt_str(raw, "purchase_order_number"),
                order_date=ord_date,
                line_number=opt_str(raw, "line_number"),
                product_ids=pids,
                description=opt_str(raw, "description"),
                quantity_shipped=opt_float(raw, "quantity_shipped"),
                quantity_unit=opt_str(raw, "quantity_unit"),
                marks=marks,
                references=refs,
                dates=dates,
                parties=parties,
                transport_legs=legs,
                equipment=equip,
                measurements=meas,
                notes=notes,
            )
        )

    @classmethod
    def _parse_collections(
        cls, raw: JsonDict, *, field_prefix: str
    ) -> Result[
        tuple[
            WeightQuantity | None,
            tuple[AsnProductIdentifier, ...],
            tuple[str, ...],
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Party, ...],
            tuple[TransportRouteLeg, ...],
            tuple[EquipmentRef, ...],
            tuple[MeasureQuantity, ...],
            tuple[Note, ...],
        ],
        CanonicalMappingError,
    ]:
        doc_type = AdvanceShipNotice.DOCUMENT_TYPE
        weight_res = parse_weight_field(
            raw, key="weight", document_type=doc_type, field_path=f"{field_prefix}.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        pids_res = parse_dict_list(
            raw,
            "product_ids",
            document_type=doc_type,
            parser=lambda item, idx: AsnProductIdentifier.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.product_ids[{idx}]"
            ),
        )
        if pids_res.is_err:
            return Result.fail(pids_res.unwrap_err())
        marks_res = parse_optional_str_list(
            raw, "marks", document_type=doc_type, field_path=f"{field_prefix}.marks"
        )
        if marks_res.is_err:
            return Result.fail(marks_res.unwrap_err())
        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=doc_type,
            parser=lambda item, idx: Reference.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.references[{idx}]"
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())
        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=doc_type,
            parser=lambda item, idx: DateEvent.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.dates[{idx}]"
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())
        parties_res = parse_dict_list(
            raw,
            "parties",
            document_type=doc_type,
            parser=lambda item, idx: Party.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.parties[{idx}]"
            ),
        )
        if parties_res.is_err:
            return Result.fail(parties_res.unwrap_err())
        legs_res = parse_dict_list(
            raw,
            "transport_legs",
            document_type=doc_type,
            parser=lambda item, _idx: TransportRouteLeg.from_dict(item),
        )
        if legs_res.is_err:
            return Result.fail(legs_res.unwrap_err())
        extra_res = cls._parse_extra_collections(raw, field_prefix=field_prefix)
        if extra_res.is_err:
            return Result.fail(extra_res.unwrap_err())
        equip, meas, notes = extra_res.unwrap()
        return Result.ok(
            (
                weight_res.value,
                pids_res.unwrap(),
                marks_res.unwrap(),
                refs_res.unwrap(),
                dates_res.unwrap(),
                parties_res.unwrap(),
                legs_res.unwrap(),
                equip,
                meas,
                notes,
            )
        )

    @classmethod
    def _parse_extra_collections(
        cls, raw: JsonDict, *, field_prefix: str
    ) -> Result[
        tuple[tuple[EquipmentRef, ...], tuple[MeasureQuantity, ...], tuple[Note, ...]],
        CanonicalMappingError,
    ]:
        doc_type = AdvanceShipNotice.DOCUMENT_TYPE
        equip_res = parse_dict_list(
            raw,
            "equipment",
            document_type=doc_type,
            parser=lambda item, idx: EquipmentRef.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.equipment[{idx}]"
            ),
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        meas_res = parse_dict_list(
            raw,
            "measurements",
            document_type=doc_type,
            parser=lambda item, idx: MeasureQuantity.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.measurements[{idx}]"
            ),
        )
        if meas_res.is_err:
            return Result.fail(meas_res.unwrap_err())
        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=doc_type,
            parser=lambda item, idx: Note.from_dict(
                item, document_type=doc_type, field_path=f"{field_prefix}.notes[{idx}]"
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())
        return Result.ok((equip_res.unwrap(), meas_res.unwrap(), notes_res.unwrap()))


@dataclass(frozen=True, kw_only=True)
class AdvanceShipNotice:
    """Canonical Business JSON root document for Advance Ship Notice (`856` / `DESADV`)."""

    DOCUMENT_TYPE: ClassVar[str] = "advance_ship_notice"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str
    standard: str
    standard_version: str | None = None

    asn_id: str
    purpose: str | None = None
    ship_date: str | None = None
    ship_time: str | None = None
    hierarchical_structure_code: str | None = None
    totals_quantity: float | None = None

    dates: tuple[DateEvent, ...] = ()
    references: tuple[Reference, ...] = ()
    parties: tuple[Party, ...] = ()
    transport_legs: tuple[TransportRouteLeg, ...] = ()
    equipment: tuple[EquipmentRef, ...] = ()
    notes: tuple[Note, ...] = ()
    hierarchy_nodes: tuple[AsnHierarchyNode, ...] = ()

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields for X12 856 / EDIFACT DESADV."""
        meta: dict[str, JsonValue] = {
            "asn_id": self.asn_id,
            "business_reference": self.asn_id,
        }
        po = next(
            (n.purchase_order_number for n in self.hierarchy_nodes if n.purchase_order_number),
            None,
        )
        if po is not None:
            meta["po_number"] = po
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["asn_id"] = self.asn_id
        for key, val in (
            ("purpose", self.purpose),
            ("ship_date", self.ship_date),
            ("ship_time", self.ship_time),
            ("hierarchical_structure_code", self.hierarchical_structure_code),
        ):
            put_str(out, key, val)
        if self.totals_quantity is not None:
            out["totals_quantity"] = self.totals_quantity
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "parties", [p.to_dict() for p in self.parties])
        put_list(out, "transport_legs", [leg.to_dict() for leg in self.transport_legs])
        put_list(out, "equipment", [eq.to_dict() for eq in self.equipment])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        out["hierarchy_nodes"] = [node.to_dict() for node in self.hierarchy_nodes]
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, expected_standard: EdiStandard | None = None
    ) -> Result[AdvanceShipNotice, CanonicalMappingError]:
        std_res = resolve_multi_standard(
            raw, document_type=cls.DOCUMENT_TYPE, expected_standard=expected_standard
        )
        if std_res.is_err:
            return Result.fail(std_res.unwrap_err())
        target_std = std_res.unwrap()

        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=target_std,
            expected_transaction_type=_STANDARD_TO_TXN[target_std],
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        asn_res = req_str(raw, "asn_id", document_type=cls.DOCUMENT_TYPE, field_path="asn_id")
        if asn_res.is_err:
            return Result.fail(asn_res.unwrap_err())

        nodes_res = cls._parse_nodes(raw)
        if nodes_res.is_err:
            return Result.fail(nodes_res.unwrap_err())

        children_res = cls._parse_children(raw)
        if children_res.is_err:
            return Result.fail(children_res.unwrap_err())
        dates, refs, parties, legs, equip, notes = children_res.unwrap()

        raw_purpose = opt_str(raw, "purpose")
        purpose_val = (
            PURPOSE_TYPES.to_label(PURPOSE_TYPES.to_code(raw_purpose))
            if raw_purpose and PURPOSE_TYPES.is_known(raw_purpose)
            else raw_purpose
        )
        ship_date_raw = opt_str(raw, "ship_date")
        ship_date = format_iso_date(ship_date_raw) if ship_date_raw else None
        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                asn_id=asn_res.unwrap(),
                purpose=purpose_val,
                ship_date=ship_date,
                ship_time=opt_str(raw, "ship_time"),
                hierarchical_structure_code=opt_str(raw, "hierarchical_structure_code"),
                totals_quantity=opt_float(raw, "totals_quantity"),
                dates=dates,
                references=refs,
                parties=parties,
                transport_legs=legs,
                equipment=equip,
                notes=notes,
                hierarchy_nodes=nodes_res.unwrap(),
            )
        )

    @classmethod
    def _parse_nodes(
        cls, raw: JsonDict
    ) -> Result[tuple[AsnHierarchyNode, ...], CanonicalMappingError]:
        nodes_raw = raw.get("hierarchy_nodes")
        if not isinstance(nodes_raw, list) or not nodes_raw:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="hierarchy_nodes", document_type=cls.DOCUMENT_TYPE
                )
            )
        nodes: list[AsnHierarchyNode] = []
        for idx, item in enumerate(nodes_raw):
            if not isinstance(item, dict):
                return Result.fail(
                    CanonicalMappingError.missing_field(
                        field_path=f"hierarchy_nodes[{idx}]", document_type=cls.DOCUMENT_TYPE
                    )
                )
            node_res = AsnHierarchyNode.from_dict(item, index=idx)
            if node_res.is_err:
                return Result.fail(node_res.unwrap_err())
            nodes.append(node_res.unwrap())
        return Result.ok(tuple(nodes))

    @classmethod
    def _parse_children(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            tuple[DateEvent, ...],
            tuple[Reference, ...],
            tuple[Party, ...],
            tuple[TransportRouteLeg, ...],
            tuple[EquipmentRef, ...],
            tuple[Note, ...],
        ],
        CanonicalMappingError,
    ]:
        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: DateEvent.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"dates[{idx}]"
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())
        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: Reference.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"references[{idx}]"
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())
        parties_res = parse_dict_list(
            raw,
            "parties",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: Party.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"parties[{idx}]"
            ),
        )
        if parties_res.is_err:
            return Result.fail(parties_res.unwrap_err())
        legs_res = parse_dict_list(
            raw,
            "transport_legs",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, _idx: TransportRouteLeg.from_dict(item),
        )
        if legs_res.is_err:
            return Result.fail(legs_res.unwrap_err())
        equip_res = parse_dict_list(
            raw,
            "equipment",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: EquipmentRef.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"equipment[{idx}]"
            ),
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: Note.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"notes[{idx}]"
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())
        return Result.ok(
            (
                dates_res.unwrap(),
                refs_res.unwrap(),
                parties_res.unwrap(),
                legs_res.unwrap(),
                equip_res.unwrap(),
                notes_res.unwrap(),
            )
        )
