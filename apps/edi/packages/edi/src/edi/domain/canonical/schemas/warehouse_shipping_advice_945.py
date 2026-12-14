"""Canonical Warehouse Shipping Advice (X12 945) Business JSON domain schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    EquipmentRef,
    Note,
    Party,
    Reference,
    TransportRouteLeg,
    VolumeQuantity,
    WeightQuantity,
    format_iso_date,
    opt_float,
    opt_int,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_dict,
    parse_optional_str_list,
    parse_volume_field,
    parse_weight_field,
    put_list,
    put_str,
    req_str,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import (
    PACKAGING_TYPES,
    PAYMENT_METHODS,
    PRODUCT_ID_TYPES,
    WAREHOUSE_ADVICE_ACTIONS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "WarehouseAdviceLine945",
    "WarehouseAdviceTotals945",
    "WarehouseShippingAdvice945",
]


@dataclass(frozen=True, kw_only=True)
class WarehouseAdviceLine945:
    """Shipped item line inside X12 945 (`loop_LX.loop_W12`)."""

    shipment_status: str
    quantity_ordered: float | None = None
    quantity_shipped: float | None = None
    quantity_difference: float | None = None
    unit: str | None = None
    upc: str | None = None
    product_id_type: str | None = None
    product_id: str | None = None
    lot_number: str | None = None
    description: str | None = None
    weight: WeightQuantity | None = None
    marks: tuple[str, ...] = ()
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"shipment_status": self.shipment_status}
        if self.quantity_ordered is not None:
            out["quantity_ordered"] = self.quantity_ordered
        if self.quantity_shipped is not None:
            out["quantity_shipped"] = self.quantity_shipped
        if self.quantity_difference is not None:
            out["quantity_difference"] = self.quantity_difference
        put_str(out, "unit", self.unit)
        put_str(out, "upc", self.upc)
        put_str(out, "product_id_type", self.product_id_type)
        put_str(out, "product_id", self.product_id)
        put_str(out, "lot_number", self.lot_number)
        put_str(out, "description", self.description)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.marks:
            out["marks"] = list(self.marks)
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, index: int
    ) -> Result[WarehouseAdviceLine945, CanonicalMappingError]:
        doc_type = WarehouseShippingAdvice945.DOCUMENT_TYPE
        field_prefix = f"line_items[{index}]"
        st_res = req_str(
            raw,
            "shipment_status",
            document_type=doc_type,
            field_path=f"{field_prefix}.shipment_status",
        )
        if st_res.is_err:
            return Result.fail(st_res.unwrap_err())
        weight_res = parse_weight_field(
            raw, key="weight", document_type=doc_type, field_path=f"{field_prefix}.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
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
        raw_unit = opt_str(raw, "unit")
        unit_val = (
            PACKAGING_TYPES.to_label(PACKAGING_TYPES.to_code(raw_unit))
            if raw_unit and PACKAGING_TYPES.is_known(raw_unit)
            else raw_unit
        )
        raw_pid_t = opt_str(raw, "product_id_type")
        pid_t_val = (
            PRODUCT_ID_TYPES.to_label(PRODUCT_ID_TYPES.to_code(raw_pid_t))
            if raw_pid_t and PRODUCT_ID_TYPES.is_known(raw_pid_t)
            else raw_pid_t
        )
        return Result.ok(
            cls(
                shipment_status=st_res.unwrap(),
                quantity_ordered=opt_float(raw, "quantity_ordered"),
                quantity_shipped=opt_float(raw, "quantity_shipped"),
                quantity_difference=opt_float(raw, "quantity_difference"),
                unit=unit_val,
                upc=opt_str(raw, "upc"),
                product_id_type=pid_t_val,
                product_id=opt_str(raw, "product_id"),
                lot_number=opt_str(raw, "lot_number"),
                description=opt_str(raw, "description"),
                weight=weight_res.value,
                marks=marks_res.unwrap(),
                references=refs_res.unwrap(),
                dates=dates_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class WarehouseAdviceTotals945:
    """Warehouse shipment totals from X12 945 `W03`."""

    total_units_shipped: float | None = None
    weight: WeightQuantity | None = None
    lading_quantity: int | None = None
    volume: VolumeQuantity | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.total_units_shipped is not None:
            out["total_units_shipped"] = self.total_units_shipped
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.lading_quantity is not None:
            out["lading_quantity"] = self.lading_quantity
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[WarehouseAdviceTotals945, CanonicalMappingError]:
        doc_type = WarehouseShippingAdvice945.DOCUMENT_TYPE
        weight_res = parse_weight_field(
            raw, key="weight", document_type=doc_type, field_path="totals.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = parse_volume_field(
            raw, key="volume", document_type=doc_type, field_path="totals.volume"
        )
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        return Result.ok(
            cls(
                total_units_shipped=opt_float(raw, "total_units_shipped"),
                weight=weight_res.value,
                lading_quantity=opt_int(raw, "lading_quantity"),
                volume=vol_res.value,
            )
        )


@dataclass(frozen=True, kw_only=True)
class WarehouseShippingAdvice945:
    """Canonical Business JSON root document for Warehouse Shipping Advice (X12 945)."""

    DOCUMENT_TYPE: ClassVar[str] = "warehouse_shipping_advice"
    TRANSACTION_TYPE: ClassVar[str] = "945"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION
    STANDARD: ClassVar[EdiStandard] = EdiStandard.X12

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str = TRANSACTION_TYPE
    standard: str = STANDARD.value
    standard_version: str | None = None

    reporting_code: str
    depositor_order_number: str
    ship_date: str | None = None
    shipment_id: str | None = None
    agent_shipment_id: str | None = None
    purchase_order_number: str | None = None
    carrier_info: TransportRouteLeg | None = None
    equipment: EquipmentRef | None = None
    payment_method: str | None = None

    parties: tuple[Party, ...] = ()
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    notes: tuple[Note, ...] = ()
    line_items: tuple[WarehouseAdviceLine945, ...] = ()
    totals: WarehouseAdviceTotals945 | None = None

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields for X12 945."""
        meta: dict[str, JsonValue] = {
            "depositor_order_number": self.depositor_order_number,
            "business_reference": self.depositor_order_number,
        }
        if self.shipment_id is not None:
            meta["shipment_id"] = self.shipment_id
        if self.purchase_order_number is not None:
            meta["po_number"] = self.purchase_order_number
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["reporting_code"] = self.reporting_code
        out["depositor_order_number"] = self.depositor_order_number
        for key, val in (
            ("ship_date", self.ship_date),
            ("shipment_id", self.shipment_id),
            ("agent_shipment_id", self.agent_shipment_id),
            ("purchase_order_number", self.purchase_order_number),
            ("payment_method", self.payment_method),
        ):
            put_str(out, key, val)
        if self.carrier_info is not None:
            c_dict = self.carrier_info.to_dict()
            if c_dict:
                out["carrier_info"] = c_dict
        if self.equipment is not None:
            out["equipment"] = self.equipment.to_dict()
        put_list(out, "parties", [p.to_dict() for p in self.parties])
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        put_list(out, "line_items", [li.to_dict() for li in self.line_items])
        if self.totals is not None:
            t_dict = self.totals.to_dict()
            if t_dict:
                out["totals"] = t_dict
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[WarehouseShippingAdvice945, CanonicalMappingError]:
        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=cls.STANDARD,
            expected_transaction_type=cls.TRANSACTION_TYPE,
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        rep_res = req_str(
            raw, "reporting_code", document_type=cls.DOCUMENT_TYPE, field_path="reporting_code"
        )
        if rep_res.is_err:
            return Result.fail(rep_res.unwrap_err())
        raw_rep = rep_res.unwrap()
        if not WAREHOUSE_ADVICE_ACTIONS.is_known(raw_rep):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported warehouse advice reporting_code '{raw_rep}'.",
                    details={"field_path": "reporting_code", "document_type": cls.DOCUMENT_TYPE},
                )
            )
        norm_rep = WAREHOUSE_ADVICE_ACTIONS.to_label(WAREHOUSE_ADVICE_ACTIONS.to_code(raw_rep))

        ord_res = req_str(
            raw,
            "depositor_order_number",
            document_type=cls.DOCUMENT_TYPE,
            field_path="depositor_order_number",
        )
        if ord_res.is_err:
            return Result.fail(ord_res.unwrap_err())

        ship_date_raw = opt_str(raw, "ship_date")
        ship_date = format_iso_date(ship_date_raw) if ship_date_raw else None
        collections_res = cls._parse_collections(raw)
        if collections_res.is_err:
            return Result.fail(collections_res.unwrap_err())
        carrier_info, equip, parties, refs, dates, notes, lines, totals = collections_res.unwrap()

        pay_raw = opt_str(raw, "payment_method")
        pay_val = (
            PAYMENT_METHODS.to_label(PAYMENT_METHODS.to_code(pay_raw))
            if pay_raw and PAYMENT_METHODS.is_known(pay_raw)
            else pay_raw
        )
        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                reporting_code=norm_rep,
                depositor_order_number=ord_res.unwrap(),
                ship_date=ship_date,
                shipment_id=opt_str(raw, "shipment_id"),
                agent_shipment_id=opt_str(raw, "agent_shipment_id"),
                purchase_order_number=opt_str(raw, "purchase_order_number"),
                carrier_info=carrier_info,
                equipment=equip,
                payment_method=pay_val,
                parties=parties,
                references=refs,
                dates=dates,
                notes=notes,
                line_items=lines,
                totals=totals,
            )
        )

    @classmethod
    def _parse_collections(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            TransportRouteLeg | None,
            EquipmentRef | None,
            tuple[Party, ...],
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Note, ...],
            tuple[WarehouseAdviceLine945, ...],
            WarehouseAdviceTotals945 | None,
        ],
        CanonicalMappingError,
    ]:
        carrier_res = parse_optional_dict(
            raw,
            "carrier_info",
            parser=TransportRouteLeg.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="carrier_info",
        )
        if carrier_res.is_err:
            return Result.fail(carrier_res.unwrap_err())
        equip_res = parse_optional_dict(
            raw,
            "equipment",
            parser=lambda item: EquipmentRef.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path="equipment"
            ),
            document_type=cls.DOCUMENT_TYPE,
            field_path="equipment",
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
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
        lines_res = parse_dict_list(
            raw,
            "line_items",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: WarehouseAdviceLine945.from_dict(item, index=idx),
        )
        if lines_res.is_err:
            return Result.fail(lines_res.unwrap_err())
        totals_res = parse_optional_dict(
            raw,
            "totals",
            parser=WarehouseAdviceTotals945.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="totals",
        )
        if totals_res.is_err:
            return Result.fail(totals_res.unwrap_err())
        return Result.ok(
            (
                carrier_res.value,
                equip_res.value,
                parties_res.unwrap(),
                refs_res.unwrap(),
                dates_res.unwrap(),
                notes_res.unwrap(),
                lines_res.unwrap(),
                totals_res.value,
            )
        )
