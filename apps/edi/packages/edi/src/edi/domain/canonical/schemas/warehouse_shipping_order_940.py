"""Canonical Warehouse Shipping Order (X12 940) Business JSON domain schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    Note,
    Party,
    Reference,
    TransportRouteLeg,
    VolumeQuantity,
    WeightQuantity,
    opt_float,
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
    WAREHOUSE_ORDER_ACTIONS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "WarehouseOrderLine940",
    "WarehouseShippingOrder940",
    "WarehouseTotals940",
]


@dataclass(frozen=True, kw_only=True)
class WarehouseOrderLine940:
    """Line item allocation in X12 940 (`loop_LX.loop_W01`)."""

    quantity_ordered: float
    unit: str
    upc: str | None = None
    product_id_type: str | None = None
    product_id: str | None = None
    description: str | None = None
    weight: WeightQuantity | None = None
    marks: tuple[str, ...] = ()
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "quantity_ordered": self.quantity_ordered,
            "unit": self.unit,
        }
        put_str(out, "upc", self.upc)
        put_str(out, "product_id_type", self.product_id_type)
        put_str(out, "product_id", self.product_id)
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
    ) -> Result[WarehouseOrderLine940, CanonicalMappingError]:
        doc_type = WarehouseShippingOrder940.DOCUMENT_TYPE
        field_prefix = f"line_items[{index}]"
        qty = opt_float(raw, "quantity_ordered")
        if qty is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_prefix}.quantity_ordered", document_type=doc_type
                )
            )
        unit_res = req_str(raw, "unit", document_type=doc_type, field_path=f"{field_prefix}.unit")
        if unit_res.is_err:
            return Result.fail(unit_res.unwrap_err())
        raw_unit = unit_res.unwrap()
        unit_val = (
            PACKAGING_TYPES.to_label(PACKAGING_TYPES.to_code(raw_unit))
            if PACKAGING_TYPES.is_known(raw_unit)
            else raw_unit
        )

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

        raw_pid_type = opt_str(raw, "product_id_type")
        pid_type_val = (
            PRODUCT_ID_TYPES.to_label(PRODUCT_ID_TYPES.to_code(raw_pid_type))
            if raw_pid_type and PRODUCT_ID_TYPES.is_known(raw_pid_type)
            else raw_pid_type
        )
        return Result.ok(
            cls(
                quantity_ordered=qty,
                unit=unit_val,
                upc=opt_str(raw, "upc"),
                product_id_type=pid_type_val,
                product_id=opt_str(raw, "product_id"),
                description=opt_str(raw, "description"),
                weight=weight_res.value,
                marks=marks_res.unwrap(),
                references=refs_res.unwrap(),
                dates=dates_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class WarehouseTotals940:
    """Total ordered units, weight, and volume from X12 940 `W76`."""

    total_quantity: float | None = None
    weight: WeightQuantity | None = None
    volume: VolumeQuantity | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.total_quantity is not None:
            out["total_quantity"] = self.total_quantity
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[WarehouseTotals940, CanonicalMappingError]:
        doc_type = WarehouseShippingOrder940.DOCUMENT_TYPE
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
                total_quantity=opt_float(raw, "total_quantity"),
                weight=weight_res.value,
                volume=vol_res.value,
            )
        )


@dataclass(frozen=True, kw_only=True)
class WarehouseShippingOrder940:
    """Canonical Business JSON root document for Warehouse Shipping Order (X12 940)."""

    DOCUMENT_TYPE: ClassVar[str] = "warehouse_shipping_order"
    TRANSACTION_TYPE: ClassVar[str] = "940"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION
    STANDARD: ClassVar[EdiStandard] = EdiStandard.X12

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str = TRANSACTION_TYPE
    standard: str = STANDARD.value
    standard_version: str | None = None

    action: str
    depositor_order_number: str
    purchase_order_number: str | None = None
    master_reference: str | None = None
    payment_method: str | None = None
    carrier_info: TransportRouteLeg | None = None

    parties: tuple[Party, ...] = ()
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    notes: tuple[Note, ...] = ()
    line_items: tuple[WarehouseOrderLine940, ...] = ()
    totals: WarehouseTotals940 | None = None

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields for X12 940."""
        meta: dict[str, JsonValue] = {
            "depositor_order_number": self.depositor_order_number,
            "business_reference": self.depositor_order_number,
        }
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
        out["action"] = self.action
        out["depositor_order_number"] = self.depositor_order_number
        put_str(out, "purchase_order_number", self.purchase_order_number)
        put_str(out, "master_reference", self.master_reference)
        put_str(out, "payment_method", self.payment_method)
        if self.carrier_info is not None:
            c_dict = self.carrier_info.to_dict()
            if c_dict:
                out["carrier_info"] = c_dict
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
    def from_dict(cls, raw: JsonDict) -> Result[WarehouseShippingOrder940, CanonicalMappingError]:
        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=cls.STANDARD,
            expected_transaction_type=cls.TRANSACTION_TYPE,
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        act_res = req_str(raw, "action", document_type=cls.DOCUMENT_TYPE, field_path="action")
        if act_res.is_err:
            return Result.fail(act_res.unwrap_err())
        raw_act = act_res.unwrap()
        if not WAREHOUSE_ORDER_ACTIONS.is_known(raw_act):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Unsupported warehouse order action '{raw_act}'.",
                    details={"field_path": "action", "document_type": cls.DOCUMENT_TYPE},
                )
            )
        norm_action = WAREHOUSE_ORDER_ACTIONS.to_label(WAREHOUSE_ORDER_ACTIONS.to_code(raw_act))

        ord_res = req_str(
            raw,
            "depositor_order_number",
            document_type=cls.DOCUMENT_TYPE,
            field_path="depositor_order_number",
        )
        if ord_res.is_err:
            return Result.fail(ord_res.unwrap_err())

        collections_res = cls._parse_collections(raw)
        if collections_res.is_err:
            return Result.fail(collections_res.unwrap_err())
        carrier_info, parties, refs, dates, notes, lines, totals = collections_res.unwrap()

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
                action=norm_action,
                depositor_order_number=ord_res.unwrap(),
                purchase_order_number=opt_str(raw, "purchase_order_number"),
                master_reference=opt_str(raw, "master_reference"),
                payment_method=pay_val,
                carrier_info=carrier_info,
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
            tuple[Party, ...],
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Note, ...],
            tuple[WarehouseOrderLine940, ...],
            WarehouseTotals940 | None,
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
            parser=lambda item, idx: WarehouseOrderLine940.from_dict(item, index=idx),
        )
        if lines_res.is_err:
            return Result.fail(lines_res.unwrap_err())
        totals_res = parse_optional_dict(
            raw,
            "totals",
            parser=WarehouseTotals940.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="totals",
        )
        if totals_res.is_err:
            return Result.fail(totals_res.unwrap_err())
        return Result.ok(
            (
                carrier_res.value,
                parties_res.unwrap(),
                refs_res.unwrap(),
                dates_res.unwrap(),
                notes_res.unwrap(),
                lines_res.unwrap(),
                totals_res.value,
            )
        )
