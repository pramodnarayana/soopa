"""Canonical Ocean/Multimodal Shipping Instructions (X12 304 & EDIFACT IFTMIN) schema."""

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
    VolumeQuantity,
    WeightQuantity,
    opt_int,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_dict,
    parse_volume_field,
    parse_weight_field,
    put_list,
    put_str,
    req_str,
    resolve_multi_standard,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.schemas.ocean_shipment_status_315 import (
    OceanPortCall,
    OceanVesselVoyage,
)
from edi.domain.canonical.x12_codes import PACKAGING_TYPES, PAYMENT_METHODS, PURPOSE_TYPES
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "ShippingGoodsItem",
    "ShippingInstructions",
]

_STANDARD_TO_TXN: dict[EdiStandard, str] = {
    EdiStandard.X12: "304",
    EdiStandard.EDIFACT: "IFTMIN",
}


@dataclass(frozen=True, kw_only=True)
class ShippingGoodsItem:
    """Cargo / goods line item inside X12 304 (`L5`) or EDIFACT IFTMIN (`loop_GID`)."""

    item_number: str | None = None
    package_count: int | None = None
    packaging: str | None = None
    description: str | None = None
    commodity_code: str | None = None
    weight: WeightQuantity | None = None
    volume: VolumeQuantity | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        put_str(out, "item_number", self.item_number)
        if self.package_count is not None:
            out["package_count"] = self.package_count
        put_str(out, "packaging", self.packaging)
        put_str(out, "description", self.description)
        put_str(out, "commodity_code", self.commodity_code)
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[ShippingGoodsItem, CanonicalMappingError]:
        weight_res = parse_weight_field(
            raw, key="weight", document_type=document_type, field_path=f"{field_path}.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        vol_res = parse_volume_field(
            raw, key="volume", document_type=document_type, field_path=f"{field_path}.volume"
        )
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        raw_pkg = opt_str(raw, "packaging")
        pkg_val = (
            PACKAGING_TYPES.to_label(PACKAGING_TYPES.to_code(raw_pkg))
            if raw_pkg and PACKAGING_TYPES.is_known(raw_pkg)
            else raw_pkg
        )
        return Result.ok(
            cls(
                item_number=opt_str(raw, "item_number"),
                package_count=opt_int(raw, "package_count"),
                packaging=pkg_val,
                description=opt_str(raw, "description"),
                commodity_code=opt_str(raw, "commodity_code"),
                weight=weight_res.value,
                volume=vol_res.value,
            )
        )


@dataclass(frozen=True, kw_only=True)
class ShippingInstructions:
    """Canonical Business JSON root document for `304` and `IFTMIN`."""

    DOCUMENT_TYPE: ClassVar[str] = "shipping_instructions"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str
    standard: str
    standard_version: str | None = None

    shipment_id: str
    carrier_scac: str | None = None
    payment_method: str | None = None
    purpose: str | None = None

    vessel: OceanVesselVoyage | None = None
    ports: tuple[OceanPortCall, ...] = ()
    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    parties: tuple[Party, ...] = ()
    notes: tuple[Note, ...] = ()
    equipment: tuple[EquipmentRef, ...] = ()
    goods_items: tuple[ShippingGoodsItem, ...] = ()
    total_weight: WeightQuantity | None = None
    total_packages: int | None = None

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields for X12 304 / EDIFACT IFTMIN."""
        meta: dict[str, JsonValue] = {
            "shipment_id": self.shipment_id,
            "business_reference": self.shipment_id,
        }
        if self.carrier_scac is not None:
            meta["carrier_scac"] = self.carrier_scac
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["shipment_id"] = self.shipment_id
        put_str(out, "carrier_scac", self.carrier_scac)
        put_str(out, "payment_method", self.payment_method)
        put_str(out, "purpose", self.purpose)
        if self.vessel is not None:
            v_dict = self.vessel.to_dict()
            if v_dict:
                out["vessel"] = v_dict
        put_list(out, "ports", [p.to_dict() for p in self.ports])
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "parties", [p.to_dict() for p in self.parties])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        put_list(out, "equipment", [eq.to_dict() for eq in self.equipment])
        put_list(out, "goods_items", [gi.to_dict() for gi in self.goods_items])
        if self.total_weight is not None:
            out["total_weight"] = self.total_weight.to_dict()
        if self.total_packages is not None:
            out["total_packages"] = self.total_packages
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, expected_standard: EdiStandard | None = None
    ) -> Result[ShippingInstructions, CanonicalMappingError]:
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

        ship_res = req_str(
            raw, "shipment_id", document_type=cls.DOCUMENT_TYPE, field_path="shipment_id"
        )
        if ship_res.is_err:
            return Result.fail(ship_res.unwrap_err())

        collections_res = cls._parse_collections(raw)
        if collections_res.is_err:
            return Result.fail(collections_res.unwrap_err())
        vessel, ports, refs, dates, parties, notes, equip, goods, tot_w = collections_res.unwrap()

        pay_raw = opt_str(raw, "payment_method")
        pay_val = (
            PAYMENT_METHODS.to_label(PAYMENT_METHODS.to_code(pay_raw))
            if pay_raw and PAYMENT_METHODS.is_known(pay_raw)
            else pay_raw
        )
        purp_raw = opt_str(raw, "purpose")
        purp_val = (
            PURPOSE_TYPES.to_label(PURPOSE_TYPES.to_code(purp_raw))
            if purp_raw and PURPOSE_TYPES.is_known(purp_raw)
            else purp_raw
        )
        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                shipment_id=ship_res.unwrap(),
                carrier_scac=opt_str(raw, "carrier_scac"),
                payment_method=pay_val,
                purpose=purp_val,
                vessel=vessel,
                ports=ports,
                references=refs,
                dates=dates,
                parties=parties,
                notes=notes,
                equipment=equip,
                goods_items=goods,
                total_weight=tot_w,
                total_packages=opt_int(raw, "total_packages"),
            )
        )

    @classmethod
    def _parse_collections(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            OceanVesselVoyage | None,
            tuple[OceanPortCall, ...],
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Party, ...],
            tuple[Note, ...],
            tuple[EquipmentRef, ...],
            tuple[ShippingGoodsItem, ...],
            WeightQuantity | None,
        ],
        CanonicalMappingError,
    ]:
        vessel_res = parse_optional_dict(
            raw,
            "vessel",
            parser=OceanVesselVoyage.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="vessel",
        )
        if vessel_res.is_err:
            return Result.fail(vessel_res.unwrap_err())
        ports_res = parse_dict_list(
            raw,
            "ports",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: OceanPortCall.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"ports[{idx}]"
            ),
        )
        if ports_res.is_err:
            return Result.fail(ports_res.unwrap_err())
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
        goods_res = parse_dict_list(
            raw,
            "goods_items",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: ShippingGoodsItem.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path=f"goods_items[{idx}]"
            ),
        )
        if goods_res.is_err:
            return Result.fail(goods_res.unwrap_err())
        tot_w_res = parse_weight_field(
            raw, key="total_weight", document_type=cls.DOCUMENT_TYPE, field_path="total_weight"
        )
        if tot_w_res.is_err:
            return Result.fail(tot_w_res.unwrap_err())
        return Result.ok(
            (
                vessel_res.value,
                ports_res.unwrap(),
                refs_res.unwrap(),
                dates_res.unwrap(),
                parties_res.unwrap(),
                notes_res.unwrap(),
                equip_res.unwrap(),
                goods_res.unwrap(),
                tot_w_res.value,
            )
        )
