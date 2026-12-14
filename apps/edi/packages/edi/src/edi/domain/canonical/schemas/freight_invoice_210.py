"""Canonical Motor Carrier Freight Invoice (X12 210) Business JSON domain schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    EquipmentRef,
    MoneyAmount,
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
    FREIGHT_RATE_QUALIFIERS,
    PACKAGING_TYPES,
    PAYMENT_METHODS,
    SPECIAL_CHARGE_CODES,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "FreightChargeLine210",
    "FreightInvoice210",
    "FreightLineItem210",
    "InvoicePaymentTerms210",
    "InvoiceTotals210",
]


@dataclass(frozen=True, kw_only=True)
class FreightChargeLine210:
    """Rate & charge breakdown line from X12 210 `L1`."""

    line_number: int | None = None
    freight_rate: str | None = None
    rate_qualifier: str | None = None
    amount: MoneyAmount | None = None
    charge_type: str | None = None
    description: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.line_number is not None:
            out["line_number"] = self.line_number
        put_str(out, "freight_rate", self.freight_rate)
        put_str(out, "rate_qualifier", self.rate_qualifier)
        if self.amount is not None:
            out["amount"] = self.amount.to_dict()
        put_str(out, "charge_type", self.charge_type)
        put_str(out, "description", self.description)
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, field_path: str
    ) -> Result[FreightChargeLine210, CanonicalMappingError]:
        doc_type = FreightInvoice210.DOCUMENT_TYPE
        amt_res = parse_optional_dict(
            raw,
            "amount",
            parser=lambda item: MoneyAmount.from_dict(
                item, document_type=doc_type, field_path=f"{field_path}.amount"
            ),
            document_type=doc_type,
            field_path=f"{field_path}.amount",
        )
        if amt_res.is_err:
            return Result.fail(amt_res.unwrap_err())
        raw_rq = opt_str(raw, "rate_qualifier")
        rq_val = (
            FREIGHT_RATE_QUALIFIERS.to_label(FREIGHT_RATE_QUALIFIERS.to_code(raw_rq))
            if raw_rq and FREIGHT_RATE_QUALIFIERS.is_known(raw_rq)
            else raw_rq
        )
        raw_ct = opt_str(raw, "charge_type")
        ct_val = (
            SPECIAL_CHARGE_CODES.to_label(SPECIAL_CHARGE_CODES.to_code(raw_ct))
            if raw_ct and SPECIAL_CHARGE_CODES.is_known(raw_ct)
            else raw_ct
        )
        return Result.ok(
            cls(
                line_number=opt_int(raw, "line_number"),
                freight_rate=opt_str(raw, "freight_rate"),
                rate_qualifier=rq_val,
                amount=amt_res.value,
                charge_type=ct_val,
                description=opt_str(raw, "description"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class InvoicePaymentTerms210:
    """Payment terms details from X12 210 `ITD`."""

    terms_type: str | None = None
    discount_percent: str | None = None
    net_due_date: str | None = None
    net_days: int | None = None
    description: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        put_str(out, "terms_type", self.terms_type)
        put_str(out, "discount_percent", self.discount_percent)
        put_str(out, "net_due_date", self.net_due_date)
        if self.net_days is not None:
            out["net_days"] = self.net_days
        put_str(out, "description", self.description)
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[InvoicePaymentTerms210, CanonicalMappingError]:
        doc_type = FreightInvoice210.DOCUMENT_TYPE
        due_raw = opt_str(raw, "net_due_date")
        due_date = format_iso_date(due_raw) if due_raw else None
        if due_raw and due_date is None:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Invalid net_due_date '{due_raw}'.",
                    details={"field_path": "payment_terms.net_due_date", "document_type": doc_type},
                )
            )
        return Result.ok(
            cls(
                terms_type=opt_str(raw, "terms_type"),
                discount_percent=opt_str(raw, "discount_percent"),
                net_due_date=due_date,
                net_days=opt_int(raw, "net_days"),
                description=opt_str(raw, "description"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class FreightLineItem210:
    """Billed freight or accessorial line item from X12 210 `loop_LX`."""

    line_number: int
    description: str | None = None
    commodity_code: str | None = None
    billed_quantity: float | None = None
    billed_qualifier: str | None = None
    weight: WeightQuantity | None = None
    lading_quantity: int | None = None
    packaging: str | None = None
    charges: tuple[FreightChargeLine210, ...] = ()
    freight_class: str | None = None
    references: tuple[Reference, ...] = ()
    notes: tuple[Note, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"line_number": self.line_number}
        for key, val in (
            ("description", self.description),
            ("commodity_code", self.commodity_code),
            ("billed_qualifier", self.billed_qualifier),
            ("packaging", self.packaging),
            ("freight_class", self.freight_class),
        ):
            put_str(out, key, val)
        if self.billed_quantity is not None:
            out["billed_quantity"] = self.billed_quantity
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.lading_quantity is not None:
            out["lading_quantity"] = self.lading_quantity
        put_list(out, "charges", [c.to_dict() for c in self.charges])
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, index: int
    ) -> Result[FreightLineItem210, CanonicalMappingError]:
        doc_type = FreightInvoice210.DOCUMENT_TYPE
        field_prefix = f"line_items[{index}]"
        line_num = opt_int(raw, "line_number")
        if line_num is None or line_num <= 0:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"{field_prefix}.line_number",
                    document_type=doc_type,
                )
            )
        weight_res = parse_weight_field(
            raw, key="weight", document_type=doc_type, field_path=f"{field_prefix}.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())

        charges_res = parse_dict_list(
            raw,
            "charges",
            document_type=doc_type,
            parser=lambda item, idx: FreightChargeLine210.from_dict(
                item, field_path=f"{field_prefix}.charges[{idx}]"
            ),
        )
        if charges_res.is_err:
            return Result.fail(charges_res.unwrap_err())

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

        raw_pkg = opt_str(raw, "packaging")
        pkg_val = (
            PACKAGING_TYPES.to_label(PACKAGING_TYPES.to_code(raw_pkg))
            if raw_pkg and PACKAGING_TYPES.is_known(raw_pkg)
            else raw_pkg
        )
        return Result.ok(
            cls(
                line_number=line_num,
                description=opt_str(raw, "description"),
                commodity_code=opt_str(raw, "commodity_code"),
                billed_quantity=opt_float(raw, "billed_quantity"),
                billed_qualifier=opt_str(raw, "billed_qualifier"),
                weight=weight_res.value,
                lading_quantity=opt_int(raw, "lading_quantity"),
                packaging=pkg_val,
                charges=charges_res.unwrap(),
                freight_class=opt_str(raw, "freight_class"),
                references=refs_res.unwrap(),
                notes=notes_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class InvoiceTotals210:
    """Shipment-level weight and charge summary from X12 210 `L3`."""

    weight: WeightQuantity | None = None
    total_charge: MoneyAmount | None = None
    freight_rate: str | None = None
    rate_qualifier: str | None = None
    volume: VolumeQuantity | None = None
    lading_quantity: int | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        if self.weight is not None:
            out["weight"] = self.weight.to_dict()
        if self.total_charge is not None:
            out["total_charge"] = self.total_charge.to_dict()
        put_str(out, "freight_rate", self.freight_rate)
        put_str(out, "rate_qualifier", self.rate_qualifier)
        if self.volume is not None:
            out["volume"] = self.volume.to_dict()
        if self.lading_quantity is not None:
            out["lading_quantity"] = self.lading_quantity
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[InvoiceTotals210, CanonicalMappingError]:
        doc_type = FreightInvoice210.DOCUMENT_TYPE
        weight_res = parse_weight_field(
            raw, key="weight", document_type=doc_type, field_path="totals.weight"
        )
        if weight_res.is_err:
            return Result.fail(weight_res.unwrap_err())
        charge_res = parse_optional_dict(
            raw,
            "total_charge",
            parser=lambda item: MoneyAmount.from_dict(
                item, document_type=doc_type, field_path="totals.total_charge"
            ),
            document_type=doc_type,
            field_path="totals.total_charge",
        )
        if charge_res.is_err:
            return Result.fail(charge_res.unwrap_err())
        vol_res = parse_volume_field(
            raw, key="volume", document_type=doc_type, field_path="totals.volume"
        )
        if vol_res.is_err:
            return Result.fail(vol_res.unwrap_err())
        return Result.ok(
            cls(
                weight=weight_res.value,
                total_charge=charge_res.value,
                freight_rate=opt_str(raw, "freight_rate"),
                rate_qualifier=opt_str(raw, "rate_qualifier"),
                volume=vol_res.value,
                lading_quantity=opt_int(raw, "lading_quantity"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class FreightInvoice210:
    """Canonical Business JSON root document for Motor Carrier Freight Invoice (X12 210)."""

    DOCUMENT_TYPE: ClassVar[str] = "freight_invoice"
    TRANSACTION_TYPE: ClassVar[str] = "210"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION
    STANDARD: ClassVar[EdiStandard] = EdiStandard.X12

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str = TRANSACTION_TYPE
    standard: str = STANDARD.value
    standard_version: str | None = None

    invoice_number: str
    shipment_id: str | None = None
    carrier_scac: str | None = None
    payment_method: str | None = None
    invoice_date: str | None = None
    currency: str | None = None
    net_amount_due: MoneyAmount | None = None
    payment_terms: InvoicePaymentTerms210 | None = None

    references: tuple[Reference, ...] = ()
    dates: tuple[DateEvent, ...] = ()
    notes: tuple[Note, ...] = ()
    handling_instructions: tuple[str, ...] = ()
    transport_legs: tuple[TransportRouteLeg, ...] = ()
    parties: tuple[Party, ...] = ()
    equipment: tuple[EquipmentRef, ...] = ()
    line_items: tuple[FreightLineItem210, ...] = ()
    totals: InvoiceTotals210 | None = None

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields aligned with X12_210_MAPPING."""
        meta: dict[str, JsonValue] = {
            "invoice_number": self.invoice_number,
            "business_reference": self.invoice_number,
        }
        if self.carrier_scac is not None:
            meta["carrier_scac"] = self.carrier_scac
        if self.shipment_id is not None:
            meta["load_number"] = self.shipment_id
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["invoice_number"] = self.invoice_number
        for key, val in (
            ("shipment_id", self.shipment_id),
            ("carrier_scac", self.carrier_scac),
            ("payment_method", self.payment_method),
            ("invoice_date", self.invoice_date),
            ("currency", self.currency),
        ):
            put_str(out, key, val)
        if self.net_amount_due is not None:
            out["net_amount_due"] = self.net_amount_due.to_dict()
        if self.payment_terms is not None:
            terms_dict = self.payment_terms.to_dict()
            if terms_dict:
                out["payment_terms"] = terms_dict
        put_list(out, "references", [r.to_dict() for r in self.references])
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        put_list(out, "notes", [n.to_dict() for n in self.notes])
        if self.handling_instructions:
            out["handling_instructions"] = list(self.handling_instructions)
        put_list(out, "transport_legs", [leg.to_dict() for leg in self.transport_legs])
        put_list(out, "parties", [p.to_dict() for p in self.parties])
        put_list(out, "equipment", [eq.to_dict() for eq in self.equipment])
        put_list(out, "line_items", [li.to_dict() for li in self.line_items])
        if self.totals is not None:
            totals_dict = self.totals.to_dict()
            if totals_dict:
                out["totals"] = totals_dict
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[FreightInvoice210, CanonicalMappingError]:
        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=cls.STANDARD,
            expected_transaction_type=cls.TRANSACTION_TYPE,
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        inv_res = req_str(
            raw, "invoice_number", document_type=cls.DOCUMENT_TYPE, field_path="invoice_number"
        )
        if inv_res.is_err:
            return Result.fail(inv_res.unwrap_err())

        inv_date_raw = opt_str(raw, "invoice_date")
        inv_date = format_iso_date(inv_date_raw) if inv_date_raw else None
        if inv_date_raw and inv_date is None:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=f"Invalid invoice_date '{inv_date_raw}'.",
                    details={"field_path": "invoice_date", "document_type": cls.DOCUMENT_TYPE},
                )
            )

        net_res = parse_optional_dict(
            raw,
            "net_amount_due",
            parser=lambda item: MoneyAmount.from_dict(
                item, document_type=cls.DOCUMENT_TYPE, field_path="net_amount_due"
            ),
            document_type=cls.DOCUMENT_TYPE,
            field_path="net_amount_due",
        )
        if net_res.is_err:
            return Result.fail(net_res.unwrap_err())
        terms_res = parse_optional_dict(
            raw,
            "payment_terms",
            parser=InvoicePaymentTerms210.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="payment_terms",
        )
        if terms_res.is_err:
            return Result.fail(terms_res.unwrap_err())
        children_res = cls._parse_children(raw)
        if children_res.is_err:
            return Result.fail(children_res.unwrap_err())
        refs, dates, notes, instr, legs, parties, equipment, lines, totals = children_res.unwrap()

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
                invoice_number=inv_res.unwrap(),
                shipment_id=opt_str(raw, "shipment_id"),
                carrier_scac=opt_str(raw, "carrier_scac"),
                payment_method=pay_val,
                invoice_date=inv_date,
                currency=opt_str(raw, "currency"),
                net_amount_due=net_res.value,
                payment_terms=terms_res.value,
                references=refs,
                dates=dates,
                notes=notes,
                handling_instructions=instr,
                transport_legs=legs,
                parties=parties,
                equipment=equipment,
                line_items=lines,
                totals=totals,
            )
        )

    @classmethod
    def _parse_children(
        cls, raw: JsonDict
    ) -> Result[
        tuple[
            tuple[Reference, ...],
            tuple[DateEvent, ...],
            tuple[Note, ...],
            tuple[str, ...],
            tuple[TransportRouteLeg, ...],
            tuple[Party, ...],
            tuple[EquipmentRef, ...],
            tuple[FreightLineItem210, ...],
            InvoiceTotals210 | None,
        ],
        CanonicalMappingError,
    ]:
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
        instr_res = parse_optional_str_list(
            raw,
            "handling_instructions",
            document_type=cls.DOCUMENT_TYPE,
            field_path="handling_instructions",
        )
        if instr_res.is_err:
            return Result.fail(instr_res.unwrap_err())
        legs_res = parse_dict_list(
            raw,
            "transport_legs",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, _idx: TransportRouteLeg.from_dict(item),
        )
        if legs_res.is_err:
            return Result.fail(legs_res.unwrap_err())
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
        lines_res = parse_dict_list(
            raw,
            "line_items",
            document_type=cls.DOCUMENT_TYPE,
            parser=lambda item, idx: FreightLineItem210.from_dict(item, index=idx),
        )
        if lines_res.is_err:
            return Result.fail(lines_res.unwrap_err())
        totals_res = parse_optional_dict(
            raw,
            "totals",
            parser=InvoiceTotals210.from_dict,
            document_type=cls.DOCUMENT_TYPE,
            field_path="totals",
        )
        if totals_res.is_err:
            return Result.fail(totals_res.unwrap_err())
        return Result.ok(
            (
                refs_res.unwrap(),
                dates_res.unwrap(),
                notes_res.unwrap(),
                instr_res.unwrap(),
                legs_res.unwrap(),
                parties_res.unwrap(),
                equip_res.unwrap(),
                lines_res.unwrap(),
                totals_res.value,
            )
        )
