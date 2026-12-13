"""Canonical Schema Value Objects for X12 204 (Motor Carrier Load Tender)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict

from edi.domain.canonical.envelope import (
    DateEvent,
    Note,
    Party,
    Reference,
    VolumeQuantity,
    WeightQuantity,
    json_number,
    opt_float,
    opt_int,
    opt_str,
    parse_dict_list,
    parse_optional_dict,
    parse_optional_str_list,
    req_str,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import WEIGHT_UNITS
from edi.domain.constants import CANONICAL_SCHEMA_VERSION
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "CommodityLine204",
    "Equipment204",
    "HandlingUnit204",
    "InterlineCarrier204",
    "LoadTender204",
    "LoadTenderTotals204",
    "Order204",
    "PalletInfo204",
    "ProductIdentifier204",
    "Stop204",
]

_DOC_TYPE = "load_tender"


def _parse_weight_field(
    raw: JsonDict,
    key: str,
    *,
    field_path: str,
) -> Result[WeightQuantity | None, CanonicalMappingError]:
    return parse_optional_dict(
        raw,
        key,
        parser=lambda w_dict: WeightQuantity.from_dict(
            w_dict, document_type=_DOC_TYPE, field_path=field_path
        ),
        document_type=_DOC_TYPE,
        field_path=field_path,
    )


def _parse_volume_field(
    raw: JsonDict,
    *,
    field_path: str,
) -> Result[VolumeQuantity | None, CanonicalMappingError]:
    return parse_optional_dict(
        raw,
        "volume",
        parser=lambda v_dict: VolumeQuantity.from_dict(
            v_dict, document_type=_DOC_TYPE, field_path=field_path
        ),
        document_type=_DOC_TYPE,
        field_path=field_path,
    )


def _put_number(out: JsonDict, key: str, value: float | None) -> None:
    if value is not None:
        out[key] = json_number(value)


def _put_str(out: JsonDict, key: str, value: str | None) -> None:
    if value is not None:
        out[key] = value


def _put_list(out: JsonDict, key: str, items: list[JsonDict]) -> None:
    if items:
        out[key] = list(items)


@dataclass(frozen=True, kw_only=True)
class ProductIdentifier204:
    """Product identifier attached to a handling unit (e.g. SKU, UPC, Lot Number)."""

    type: str
    value: str

    def to_dict(self) -> JsonDict:
        return {"type": self.type, "value": self.value}

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[ProductIdentifier204, CanonicalMappingError]:
        type_res = req_str(raw, "type", document_type=_DOC_TYPE, field_path=f"{field_path}.type")
        if type_res.is_err:
            return Result.fail(type_res.unwrap_err())
        val_res = req_str(raw, "value", document_type=_DOC_TYPE, field_path=f"{field_path}.value")
        if val_res.is_err:
            return Result.fail(val_res.unwrap_err())
        return Result.ok(cls(type=type_res.unwrap(), value=val_res.unwrap()))


@dataclass(frozen=True, kw_only=True)
class PalletInfo204:
    """Pallet count, exchange status, and pallet weight."""

    quantity: int
    exchange: str | None = None
    weight: WeightQuantity | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"quantity": self.quantity}
        _put_str(out, "exchange", self.exchange)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[PalletInfo204, CanonicalMappingError]:
        quantity = opt_int(raw, "quantity")
        if quantity is None or quantity < 0:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.quantity",
                    document_type=_DOC_TYPE,
                )
            )
        weight_res = _parse_weight_field(raw, "weight", field_path=f"{field_path}.weight")
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        return Result.ok(
            cls(
                quantity=quantity,
                exchange=opt_str(raw, "exchange"),
                weight=weight_res.value,
            )
        )


@dataclass(frozen=True, kw_only=True)
class HandlingUnit204:
    """Packaging/handling unit detail (pallets, cartons, cases) for a stop or order."""

    packaging: str | None = None
    quantity: float | None = None
    unit_weight: WeightQuantity | None = None
    weight: WeightQuantity | None = None
    product_ids: tuple[ProductIdentifier204, ...] = ()
    description: str | None = None
    declared_value: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        _put_str(out, "packaging", self.packaging)
        _put_number(out, "quantity", self.quantity)
        if self.unit_weight is not None:
            out["unit_weight"] = self.unit_weight.to_dict()
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.product_ids:
            out["product_ids"] = [pid.to_dict() for pid in self.product_ids]
        _put_str(out, "description", self.description)
        _put_str(out, "declared_value", self.declared_value)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[HandlingUnit204, CanonicalMappingError]:
        unit_w_res = _parse_weight_field(raw, "unit_weight", field_path=f"{field_path}.unit_weight")
        if unit_w_res.is_err:
            return Result.fail(unit_w_res.unwrap_err())
        weight_res = _parse_weight_field(raw, "weight", field_path=f"{field_path}.weight")
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        pids_res = parse_dict_list(
            raw,
            "product_ids",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, idx: ProductIdentifier204.from_dict(
                item, field_path=f"{field_path}.product_ids[{idx}]"
            ),
        )
        if pids_res.is_err:
            return Result.fail(pids_res.unwrap_err())

        return Result.ok(
            cls(
                packaging=opt_str(raw, "packaging"),
                quantity=opt_float(raw, "quantity"),
                unit_weight=unit_w_res.value,
                weight=weight_res.value,
                product_ids=pids_res.unwrap(),
                description=opt_str(raw, "description"),
                declared_value=opt_str(raw, "declared_value"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class CommodityLine204:
    """Freight commodity item description, classification, weight, and quantity."""

    line_number: str | None = None
    description: str | None = None
    commodity_code: str | None = None
    commodity_code_type: str | None = None
    packaging: str | None = None
    marks_and_numbers: str | None = None
    marks_type: str | None = None
    weight: WeightQuantity | None = None
    quantity: float | None = None
    volume: VolumeQuantity | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        _put_str(out, "line_number", self.line_number)
        _put_str(out, "description", self.description)
        _put_str(out, "commodity_code", self.commodity_code)
        _put_str(out, "commodity_code_type", self.commodity_code_type)
        _put_str(out, "packaging", self.packaging)
        _put_str(out, "marks_and_numbers", self.marks_and_numbers)
        _put_str(out, "marks_type", self.marks_type)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        _put_number(out, "quantity", self.quantity)
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[CommodityLine204, CanonicalMappingError]:
        weight_res = _parse_weight_field(raw, "weight", field_path=f"{field_path}.weight")
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = _parse_volume_field(raw, field_path=f"{field_path}.volume")
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())

        line_no_raw = raw.get("line_number")
        line_number: str | None = None
        if isinstance(line_no_raw, int) and not isinstance(line_no_raw, bool):
            line_number = str(line_no_raw)
        elif isinstance(line_no_raw, str) and line_no_raw.strip():
            line_number = line_no_raw.strip()

        return Result.ok(
            cls(
                line_number=line_number,
                description=opt_str(raw, "description"),
                commodity_code=opt_str(raw, "commodity_code"),
                commodity_code_type=opt_str(raw, "commodity_code_type"),
                packaging=opt_str(raw, "packaging"),
                marks_and_numbers=opt_str(raw, "marks_and_numbers"),
                marks_type=opt_str(raw, "marks_type"),
                weight=weight_res.value,
                quantity=opt_float(raw, "quantity"),
                volume=vol_res.value,
            )
        )


@dataclass(frozen=True, kw_only=True)
class Order204:
    """Customer/purchase order attached to a stop."""

    order_id: str | None = None
    purchase_order_number: str | None = None
    reference_id: str | None = None
    packaging: str | None = None
    quantity: float | None = None
    weight: WeightQuantity | None = None
    volume: VolumeQuantity | None = None
    dates: tuple[DateEvent, ...] = ()
    handling_units: tuple[HandlingUnit204, ...] = ()
    commodities: tuple[CommodityLine204, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        _put_str(out, "order_id", self.order_id)
        _put_str(out, "purchase_order_number", self.purchase_order_number)
        _put_str(out, "reference_id", self.reference_id)
        _put_str(out, "packaging", self.packaging)
        _put_number(out, "quantity", self.quantity)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        for key, items in (
            ("dates", [d.to_dict() for d in self.dates]),
            ("handling_units", [hu.to_dict() for hu in self.handling_units]),
            ("commodities", [c.to_dict() for c in self.commodities]),
        ):
            _put_list(out, key, items)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[Order204, CanonicalMappingError]:
        weight_res = _parse_weight_field(raw, "weight", field_path=f"{field_path}.weight")
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = _parse_volume_field(raw, field_path=f"{field_path}.volume")
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, d_idx: DateEvent.from_dict(
                item, document_type=_DOC_TYPE, field_path=f"{field_path}.dates[{d_idx}]"
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())
        hu_res = parse_dict_list(
            raw,
            "handling_units",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, h_idx: HandlingUnit204.from_dict(
                item, field_path=f"{field_path}.handling_units[{h_idx}]"
            ),
        )
        if hu_res.is_err:
            return Result.fail(hu_res.unwrap_err())
        comms_res = parse_dict_list(
            raw,
            "commodities",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, c_idx: CommodityLine204.from_dict(
                item, field_path=f"{field_path}.commodities[{c_idx}]"
            ),
        )
        if comms_res.is_err:
            return Result.fail(comms_res.unwrap_err())

        return Result.ok(
            cls(
                order_id=opt_str(raw, "order_id"),
                purchase_order_number=opt_str(raw, "purchase_order_number"),
                reference_id=opt_str(raw, "reference_id"),
                packaging=opt_str(raw, "packaging"),
                quantity=opt_float(raw, "quantity"),
                weight=weight_res.value,
                volume=vol_res.value,
                dates=dates_res.unwrap(),
                handling_units=hu_res.unwrap(),
                commodities=comms_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class Equipment204:
    """Trailer or container equipment details and seals."""

    initial: str | None = None
    number: str
    equipment_type: str | None = None
    owner_scac: str | None = None
    length: float | None = None
    weight: WeightQuantity | None = None
    volume: VolumeQuantity | None = None
    seal_numbers: tuple[str, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        _put_str(out, "initial", self.initial)
        out["number"] = self.number
        _put_str(out, "equipment_type", self.equipment_type)
        _put_str(out, "owner_scac", self.owner_scac)
        _put_number(out, "length", self.length)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        if self.seal_numbers:
            out["seal_numbers"] = list(self.seal_numbers)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[Equipment204, CanonicalMappingError]:
        num_res = req_str(raw, "number", document_type=_DOC_TYPE, field_path=f"{field_path}.number")
        if num_res.is_err:
            return Result.fail(num_res.unwrap_err())
        weight_res = _parse_weight_field(raw, "weight", field_path=f"{field_path}.weight")
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = _parse_volume_field(raw, field_path=f"{field_path}.volume")
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        seals_res = parse_optional_str_list(
            raw, "seal_numbers", document_type=_DOC_TYPE, field_path=f"{field_path}.seal_numbers"
        )
        if seals_res.is_err:
            return Result.fail(seals_res.unwrap_err())
        return Result.ok(
            cls(
                initial=opt_str(raw, "initial"),
                number=num_res.unwrap(),
                equipment_type=opt_str(raw, "equipment_type"),
                owner_scac=opt_str(raw, "owner_scac"),
                length=opt_float(raw, "length"),
                weight=weight_res.value,
                volume=vol_res.value,
                seal_numbers=seals_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class InterlineCarrier204:
    """Interline / connecting carrier routing instruction."""

    scac: str
    routing_sequence: str
    city: str | None = None
    state: str | None = None
    transport_method: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "scac": self.scac,
            "routing_sequence": self.routing_sequence,
        }
        _put_str(out, "city", self.city)
        _put_str(out, "state", self.state)
        _put_str(out, "transport_method", self.transport_method)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[InterlineCarrier204, CanonicalMappingError]:
        scac_res = req_str(raw, "scac", document_type=_DOC_TYPE, field_path=f"{field_path}.scac")
        if scac_res.is_err:
            return Result.fail(scac_res.unwrap_err())
        seq_res = req_str(
            raw,
            "routing_sequence",
            document_type=_DOC_TYPE,
            field_path=f"{field_path}.routing_sequence",
        )
        if seq_res.is_err:
            return Result.fail(seq_res.unwrap_err())
        return Result.ok(
            cls(
                scac=scac_res.unwrap(),
                routing_sequence=seq_res.unwrap(),
                city=opt_str(raw, "city"),
                state=opt_str(raw, "state"),
                transport_method=opt_str(raw, "transport_method"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class Stop204:
    """Stop-off details including appointments, location, orders, handling units, and commodities."""

    sequence: int
    stop_type: str
    description: str | None = None
    weight: WeightQuantity | None = None
    quantity: float | None = None
    quantity_unit: str | None = None
    volume: VolumeQuantity | None = None
    pallets: PalletInfo204 | None = None
    appointments: tuple[DateEvent, ...] = ()
    references: tuple[Reference, ...] = ()
    notes: tuple[Note, ...] = ()
    location: Party | None = None
    orders: tuple[Order204, ...] = ()
    handling_units: tuple[HandlingUnit204, ...] = ()
    commodities: tuple[CommodityLine204, ...] = ()
    equipment: tuple[Equipment204, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "sequence": self.sequence,
            "stop_type": self.stop_type,
        }
        _put_str(out, "description", self.description)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        _put_number(out, "quantity", self.quantity)
        _put_str(out, "quantity_unit", self.quantity_unit)
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        if self.pallets is not None:
            out["pallets"] = self.pallets.to_dict()
        if self.location is not None:
            out["location"] = self.location.to_dict()
        for key, items in (
            ("appointments", [a.to_dict() for a in self.appointments]),
            ("references", [r.to_dict() for r in self.references]),
            ("notes", [n.to_dict() for n in self.notes]),
            ("orders", [o.to_dict() for o in self.orders]),
            ("handling_units", [hu.to_dict() for hu in self.handling_units]),
            ("commodities", [c.to_dict() for c in self.commodities]),
            ("equipment", [eq.to_dict() for eq in self.equipment]),
        ):
            _put_list(out, key, items)
        return out

    @classmethod
    def _parse_required_stop_header(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[tuple[int, str], CanonicalMappingError]:
        sequence = opt_int(raw, "sequence")
        if sequence is None or sequence <= 0:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.sequence",
                    document_type=_DOC_TYPE,
                )
            )
        stop_type = opt_str(raw, "stop_type")
        if stop_type is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_path}.stop_type",
                    document_type=_DOC_TYPE,
                )
            )
        return Result.ok((sequence, stop_type))

    @classmethod
    def _parse_stop_metrics_and_meta(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[
        tuple[
            WeightQuantity | None,
            VolumeQuantity | None,
            PalletInfo204 | None,
            tuple[DateEvent, ...],
            tuple[Reference, ...],
            tuple[Note, ...],
            Party | None,
        ],
        CanonicalMappingError,
    ]:
        weight_res = _parse_weight_field(raw, "weight", field_path=f"{field_path}.weight")
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = _parse_volume_field(raw, field_path=f"{field_path}.volume")
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        pallets_res = parse_optional_dict(
            raw,
            "pallets",
            parser=lambda p_dict: PalletInfo204.from_dict(
                p_dict, field_path=f"{field_path}.pallets"
            ),
            document_type=_DOC_TYPE,
            field_path=f"{field_path}.pallets",
        )
        if pallets_res.is_err:
            return Result.fail(pallets_res.unwrap_err())
        appt_res = parse_dict_list(
            raw,
            "appointments",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, a_idx: DateEvent.from_dict(
                item, document_type=_DOC_TYPE, field_path=f"{field_path}.appointments[{a_idx}]"
            ),
        )
        if appt_res.is_err:
            return Result.fail(appt_res.unwrap_err())
        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, r_idx: Reference.from_dict(
                item, document_type=_DOC_TYPE, field_path=f"{field_path}.references[{r_idx}]"
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())
        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, n_idx: Note.from_dict(
                item, document_type=_DOC_TYPE, field_path=f"{field_path}.notes[{n_idx}]"
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())
        loc_res = parse_optional_dict(
            raw,
            "location",
            parser=lambda l_dict: Party.from_dict(
                l_dict, document_type=_DOC_TYPE, field_path=f"{field_path}.location"
            ),
            document_type=_DOC_TYPE,
            field_path=f"{field_path}.location",
        )
        if loc_res.is_err:
            return Result.fail(loc_res.unwrap_err())
        return Result.ok(
            (
                weight_res.value,
                vol_res.value,
                pallets_res.value,
                appt_res.unwrap(),
                refs_res.unwrap(),
                notes_res.unwrap(),
                loc_res.value,
            )
        )

    @classmethod
    def _parse_stop_cargo(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[
        tuple[
            tuple[Order204, ...],
            tuple[HandlingUnit204, ...],
            tuple[CommodityLine204, ...],
            tuple[Equipment204, ...],
        ],
        CanonicalMappingError,
    ]:
        orders_res = parse_dict_list(
            raw,
            "orders",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, o_idx: Order204.from_dict(
                item, field_path=f"{field_path}.orders[{o_idx}]"
            ),
        )
        if orders_res.is_err:
            return Result.fail(orders_res.unwrap_err())
        hu_res = parse_dict_list(
            raw,
            "handling_units",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, h_idx: HandlingUnit204.from_dict(
                item, field_path=f"{field_path}.handling_units[{h_idx}]"
            ),
        )
        if hu_res.is_err:
            return Result.fail(hu_res.unwrap_err())
        comms_res = parse_dict_list(
            raw,
            "commodities",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, c_idx: CommodityLine204.from_dict(
                item, field_path=f"{field_path}.commodities[{c_idx}]"
            ),
        )
        if comms_res.is_err:
            return Result.fail(comms_res.unwrap_err())
        equip_res = parse_dict_list(
            raw,
            "equipment",
            document_type=_DOC_TYPE,
            field_prefix=field_path,
            parser=lambda item, e_idx: Equipment204.from_dict(
                item, field_path=f"{field_path}.equipment[{e_idx}]"
            ),
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        return Result.ok(
            (orders_res.unwrap(), hu_res.unwrap(), comms_res.unwrap(), equip_res.unwrap())
        )

    @classmethod
    def from_dict(cls, raw: JsonDict, *, index: int) -> Result[Stop204, CanonicalMappingError]:
        field_path = f"stops[{index}]"
        header_res = cls._parse_required_stop_header(raw, field_path=field_path)
        if header_res.is_err:
            return Result.fail(header_res.unwrap_err())
        sequence, stop_type = header_res.unwrap()

        meta_res = cls._parse_stop_metrics_and_meta(raw, field_path=field_path)
        if meta_res.is_err:
            return Result.fail(meta_res.unwrap_err())
        cargo_res = cls._parse_stop_cargo(raw, field_path=field_path)
        if cargo_res.is_err:
            return Result.fail(cargo_res.unwrap_err())
        weight, volume, pallets, appts, refs, notes, location = meta_res.unwrap()
        orders, handling_units, commodities, equipment = cargo_res.unwrap()

        return Result.ok(
            cls(
                sequence=sequence,
                stop_type=stop_type,
                description=opt_str(raw, "description"),
                weight=weight,
                quantity=opt_float(raw, "quantity"),
                quantity_unit=opt_str(raw, "quantity_unit"),
                volume=volume,
                pallets=pallets,
                appointments=appts,
                references=refs,
                notes=notes,
                location=location,
                orders=orders,
                handling_units=handling_units,
                commodities=commodities,
                equipment=equipment,
            )
        )


@dataclass(frozen=True, kw_only=True)
class LoadTenderTotals204:
    """Shipment-level total weight, volume, lading quantity, and charges."""

    weight: WeightQuantity | None = None
    lading_quantity: int | None = None
    charge: str | None = None
    freight_rate: str | None = None
    rate_type: str | None = None
    volume: VolumeQuantity | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.lading_quantity is not None:
            out["lading_quantity"] = self.lading_quantity
        _put_str(out, "charge", self.charge)
        _put_str(out, "freight_rate", self.freight_rate)
        _put_str(out, "rate_type", self.rate_type)
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[LoadTenderTotals204, CanonicalMappingError]:
        raw_weight = raw.get("weight")
        weight: WeightQuantity | None = None
        if isinstance(raw_weight, dict):
            w_res = _parse_weight_field(raw, "weight", field_path="totals.weight")
            if w_res.is_err:
                return Result.fail(w_res.unwrap_err())
            weight = w_res.value
        elif (
            isinstance(raw_weight, (int, float))
            and not isinstance(raw_weight, bool)
            and math.isfinite(float(raw_weight))
        ):
            unit_raw = opt_str(raw, "weight_unit") or "Pounds"
            unit = WEIGHT_UNITS.to_label(WEIGHT_UNITS.to_code(unit_raw))
            weight = WeightQuantity(
                value=float(raw_weight),
                unit=unit,
                type=opt_str(raw, "weight_type"),
            )
        elif raw_weight is not None:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message="Expected object for 'totals.weight'.",
                    details={"field_path": "totals.weight", "document_type": _DOC_TYPE},
                )
            )

        vol_res = _parse_volume_field(raw, field_path="totals.volume")
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())

        return Result.ok(
            cls(
                weight=weight,
                lading_quantity=opt_int(raw, "lading_quantity"),
                charge=opt_str(raw, "charge"),
                freight_rate=opt_str(raw, "freight_rate"),
                rate_type=opt_str(raw, "rate_type"),
                volume=vol_res.value,
            )
        )


@dataclass(frozen=True, kw_only=True)
class LoadTender204:
    """Canonical Business JSON domain document for X12 204 Motor Carrier Load Tender."""

    DOCUMENT_TYPE = _DOC_TYPE
    SCHEMA_VERSION = CANONICAL_SCHEMA_VERSION
    STANDARD = EdiStandard.X12
    TRANSACTION_TYPE = "204"

    schema_version: str = SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str = TRANSACTION_TYPE
    standard: str = STANDARD.value
    standard_version: str | None = None

    shipment_id: str
    carrier_scac: str | None = None
    purpose: str | None = None
    application_type: str | None = None
    payment_method: str | None = None

    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    notes: tuple[Note, ...] = ()
    handling_instructions: tuple[str, ...] = ()
    parties: tuple[Party, ...] = ()
    equipment: tuple[Equipment204, ...] = ()
    interline_carriers: tuple[InterlineCarrier204, ...] = ()
    stops: tuple[Stop204, ...] = ()
    commodities: tuple[CommodityLine204, ...] = ()
    handling_units: tuple[HandlingUnit204, ...] = ()
    totals: LoadTenderTotals204 | None = None

    def extract_search_metadata(self) -> JsonDict:
        """Return indexed GIN business_metadata matching X12_204_MAPPING."""
        return {
            "load_number": self.shipment_id,
            "business_reference": self.shipment_id,
        }

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        _put_str(out, "standard_version", self.standard_version)
        out["shipment_id"] = self.shipment_id
        for key, val in (
            ("carrier_scac", self.carrier_scac),
            ("purpose", self.purpose),
            ("application_type", self.application_type),
            ("payment_method", self.payment_method),
        ):
            _put_str(out, key, val)
        for key, items in (
            ("references", [r.to_dict() for r in self.references]),
            ("dates", [d.to_dict() for d in self.dates]),
            ("notes", [n.to_dict() for n in self.notes]),
        ):
            _put_list(out, key, items)
        if self.handling_instructions:
            out["handling_instructions"] = list(self.handling_instructions)
        for key, items in (
            ("parties", [p.to_dict() for p in self.parties]),
            ("equipment", [eq.to_dict() for eq in self.equipment]),
            ("interline_carriers", [ic.to_dict() for ic in self.interline_carriers]),
        ):
            _put_list(out, key, items)
        out["stops"] = [st.to_dict() for st in self.stops]
        _put_list(out, "commodities", [c.to_dict() for c in self.commodities])
        _put_list(out, "handling_units", [hu.to_dict() for hu in self.handling_units])
        if self.totals is not None:
            totals_dict = self.totals.to_dict()
            if totals_dict:
                out["totals"] = totals_dict
        return out

    @classmethod
    def _validate_envelope_header(cls, raw: JsonDict) -> Result[str, CanonicalMappingError]:
        doc_type = opt_str(raw, "document_type")
        if doc_type is None or doc_type.lower() != cls.DOCUMENT_TYPE:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="document_type",
                    document_type=cls.DOCUMENT_TYPE,
                )
            )
        if "schema_version" in raw and raw["schema_version"] is not None:
            schema_ver = opt_str(raw, "schema_version")
            if schema_ver != cls.SCHEMA_VERSION:
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=(
                            f"Unsupported schema_version '{raw['schema_version']}' for "
                            f"'{cls.DOCUMENT_TYPE}'; expected '{cls.SCHEMA_VERSION}'."
                        ),
                        details={
                            "field_path": "schema_version",
                            "document_type": cls.DOCUMENT_TYPE,
                        },
                    )
                )
        std = opt_str(raw, "standard")
        if std is not None and std.lower() != cls.STANDARD.value:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Expected standard '{cls.STANDARD.value}' for '{cls.DOCUMENT_TYPE}', got '{std}'.",
                    details={"standard": std, "document_type": cls.DOCUMENT_TYPE},
                )
            )
        txn_type = opt_str(raw, "transaction_type") or cls.TRANSACTION_TYPE
        if txn_type.upper() != cls.TRANSACTION_TYPE:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Expected transaction_type '{cls.TRANSACTION_TYPE}' for '{cls.DOCUMENT_TYPE}', got '{txn_type}'.",
                    details={"transaction_type": txn_type, "document_type": cls.DOCUMENT_TYPE},
                )
            )
        return req_str(
            raw, "shipment_id", document_type=cls.DOCUMENT_TYPE, field_path="shipment_id"
        )

    @classmethod
    def _parse_stops(cls, raw: JsonDict) -> Result[tuple[Stop204, ...], CanonicalMappingError]:
        stops_raw = raw.get("stops")
        if not isinstance(stops_raw, list) or not stops_raw:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="stops",
                    document_type=cls.DOCUMENT_TYPE,
                )
            )
        stops: list[Stop204] = []
        for idx, stop_item in enumerate(stops_raw):
            if not isinstance(stop_item, dict):
                return Result.fail(
                    CanonicalMappingError.missing_field(
                        field_path=f"stops[{idx}]",
                        document_type=cls.DOCUMENT_TYPE,
                    )
                )
            stop_res = Stop204.from_dict(stop_item, index=idx)
            if stop_res.is_err:
                return Result.fail(stop_res.unwrap_err())
            stops.append(stop_res.unwrap())
        return Result.ok(tuple(stops))

    @classmethod
    def _parse_header_metadata_lists(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Note, ...],
            tuple[str, ...],
            tuple[Party, ...],
        ],
        CanonicalMappingError,
    ]:
        refs_res = parse_dict_list(
            raw,
            "references",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, r_idx: Reference.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"references[{r_idx}]"
            ),
        )
        if refs_res.is_err:
            return Result.fail(refs_res.unwrap_err())
        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, d_idx: DateEvent.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"dates[{d_idx}]"
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())
        notes_res = parse_dict_list(
            raw,
            "notes",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, n_idx: Note.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"notes[{n_idx}]"
            ),
        )
        if notes_res.is_err:
            return Result.fail(notes_res.unwrap_err())
        instr_res = parse_optional_str_list(
            raw,
            "handling_instructions",
            document_type=cls.DOCUMENT_TYPE,
            field_path="handling_instructions",
        )
        if instr_res.is_err:
            return Result.fail(instr_res.unwrap_err())
        parties_res = parse_dict_list(
            raw,
            "parties",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, p_idx: Party.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"parties[{p_idx}]"
            ),
        )
        if parties_res.is_err:
            return Result.fail(parties_res.unwrap_err())
        return Result.ok(
            (
                refs_res.unwrap(),
                dates_res.unwrap(),
                notes_res.unwrap(),
                instr_res.unwrap(),
                parties_res.unwrap(),
            )
        )

    @classmethod
    def _parse_shipment_cargo_and_carriers(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            tuple[Equipment204, ...],
            tuple[InterlineCarrier204, ...],
            tuple[CommodityLine204, ...],
            tuple[HandlingUnit204, ...],
            LoadTenderTotals204 | None,
        ],
        CanonicalMappingError,
    ]:
        equip_res = parse_dict_list(
            raw,
            "equipment",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, e_idx: Equipment204.from_dict(
                item, field_path=f"equipment[{e_idx}]"
            ),
        )
        if equip_res.is_err:
            return Result.fail(equip_res.unwrap_err())
        interline_res = parse_dict_list(
            raw,
            "interline_carriers",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, i_idx: InterlineCarrier204.from_dict(
                item, field_path=f"interline_carriers[{i_idx}]"
            ),
        )
        if interline_res.is_err:
            return Result.fail(interline_res.unwrap_err())
        comms_res = parse_dict_list(
            raw,
            "commodities",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, c_idx: CommodityLine204.from_dict(
                item, field_path=f"commodities[{c_idx}]"
            ),
        )
        if comms_res.is_err:
            return Result.fail(comms_res.unwrap_err())
        hu_res = parse_dict_list(
            raw,
            "handling_units",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, h_idx: HandlingUnit204.from_dict(
                item, field_path=f"handling_units[{h_idx}]"
            ),
        )
        if hu_res.is_err:
            return Result.fail(hu_res.unwrap_err())
        totals_res = parse_optional_dict(
            raw,
            "totals",
            parser=LoadTenderTotals204.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="totals",
        )
        if totals_res.is_err:
            return Result.fail(totals_res.unwrap_err())
        return Result.ok(
            (
                equip_res.unwrap(),
                interline_res.unwrap(),
                comms_res.unwrap(),
                hu_res.unwrap(),
                totals_res.value,
            )
        )

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[LoadTender204, CanonicalMappingError]:
        shipment_id_res = cls._validate_envelope_header(raw)
        if shipment_id_res.is_err:
            return Result.fail(shipment_id_res.unwrap_err())
        stops_res = cls._parse_stops(raw)
        if stops_res.is_err:
            return Result.fail(stops_res.unwrap_err())
        meta_res = cls._parse_header_metadata_lists(raw)
        if meta_res.is_err:
            return Result.fail(meta_res.unwrap_err())
        cargo_res = cls._parse_shipment_cargo_and_carriers(raw)
        if cargo_res.is_err:
            return Result.fail(cargo_res.unwrap_err())
        refs, dates, notes, instructions, parties = meta_res.unwrap()
        equipment, interline, commodities, handling_units, totals = cargo_res.unwrap()

        return Result.ok(
            cls(
                schema_version=opt_str(raw, "schema_version") or cls.SCHEMA_VERSION,
                document_type=cls.DOCUMENT_TYPE,
                transaction_type=cls.TRANSACTION_TYPE,
                standard=cls.STANDARD.value,
                standard_version=opt_str(raw, "standard_version"),
                shipment_id=shipment_id_res.unwrap(),
                carrier_scac=opt_str(raw, "carrier_scac"),
                purpose=opt_str(raw, "purpose"),
                application_type=opt_str(raw, "application_type"),
                payment_method=opt_str(raw, "payment_method"),
                references=refs,
                dates=dates,
                notes=notes,
                handling_instructions=instructions,
                parties=parties,
                equipment=equipment,
                interline_carriers=interline,
                stops=stops_res.unwrap(),
                commodities=commodities,
                handling_units=handling_units,
                totals=totals,
            )
        )
