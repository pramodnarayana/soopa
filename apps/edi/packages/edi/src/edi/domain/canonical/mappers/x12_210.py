"""Bidirectional Canonical Mapper for ANSI X12 210 (Motor Carrier Freight Invoice)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    MoneyAmount,
    TransportRouteLeg,
    WeightQuantity,
    format_compact_number,
    format_iso_date,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_int,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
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
    party_to_bots,
    put_if,
    references_to_n9,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.freight_invoice_210 import (
    FreightChargeLine210,
    FreightInvoice210,
    FreightLineItem210,
    InvoicePaymentTerms210,
    InvoiceTotals210,
)
from edi.domain.canonical.x12_codes import (
    FREIGHT_RATE_QUALIFIERS,
    PACKAGING_TYPES,
    PAYMENT_METHODS,
    SPECIAL_CHARGE_CODES,
    TRANSPORT_METHODS,
    VOLUME_UNITS,
    WEIGHT_TYPES,
    WEIGHT_UNITS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12FreightInvoice210Mapper"]


def _parse_money(
    raw_amount: str | None,
    *,
    currency: str | None,
    document_type: str,
    field_path: str,
) -> Result[MoneyAmount | None, CanonicalMappingError]:
    if raw_amount is None:
        return Result.ok(None)
    payload: JsonDict = {"amount": raw_amount}
    if currency is not None:
        payload["currency"] = currency
    res = MoneyAmount.from_dict(payload, document_type=document_type, field_path=field_path)
    if res.is_err:
        return Result.fail(res.unwrap_err())
    return Result.ok(res.unwrap())


def _parse_itd(itd: JsonDict) -> InvoicePaymentTerms210 | None:
    if not itd:
        return None
    return InvoicePaymentTerms210(
        terms_type=opt_str(itd, "ITD01"),
        discount_percent=opt_str(itd, "ITD03"),
        net_due_date=format_iso_date(opt_str(itd, "ITD06")),
        net_days=opt_int(itd, "ITD07"),
        description=opt_str(itd, "ITD12"),
    )


def _itd_to_bots(terms: InvoicePaymentTerms210 | None) -> JsonDict:
    if terms is None:
        return {}
    itd: JsonDict = {}
    put_if(itd, "ITD01", terms.terms_type)
    put_if(itd, "ITD03", terms.discount_percent)
    put_if(itd, "ITD06", unformat_x12_date(terms.net_due_date))
    if terms.net_days is not None:
        itd["ITD07"] = str(terms.net_days)
    put_if(itd, "ITD12", terms.description)
    return itd


def _collect_r3_legs(ast_dict: JsonDict) -> list[TransportRouteLeg]:
    legs: list[TransportRouteLeg] = []
    for r3 in opt_dict_list(ast_dict, "R3"):
        tm_code = opt_str(r3, "R304")
        legs.append(
            TransportRouteLeg(
                carrier_scac=opt_str(r3, "R301"),
                sequence=opt_str(r3, "R302"),
                city=opt_str(r3, "R303"),
                routing_method=TRANSPORT_METHODS.to_label(tm_code) if tm_code else None,
                service_level=opt_str(r3, "R307"),
            )
        )
    return legs


def _r3_legs_to_bots(legs: tuple[TransportRouteLeg, ...]) -> list[JsonValue]:
    rows: list[JsonValue] = []
    for leg in legs:
        r3: JsonDict = {}
        put_if(r3, "R301", leg.carrier_scac)
        put_if(r3, "R302", leg.sequence)
        put_if(r3, "R303", leg.city)
        put_if(
            r3,
            "R304",
            TRANSPORT_METHODS.to_code(leg.routing_method) if leg.routing_method else None,
        )
        put_if(r3, "R307", leg.service_level)
        if r3:
            rows.append(r3)
    return rows


def _parse_lx_line_item(
    lx_item: JsonDict,
    *,
    fallback_seq: int,
    currency: str | None,
    document_type: str,
    field_path: str,
) -> Result[FreightLineItem210, CanonicalMappingError]:
    lx = opt_dict(lx_item, "LX")
    line_num = opt_int(lx, "LX01") or fallback_seq
    l5_rows = opt_dict_list(lx_item, "L5")
    l0_rows = opt_dict_list(lx_item, "L0")
    l1_rows = opt_dict_list(lx_item, "L1")
    l7_rows = opt_dict_list(lx_item, "L7")
    l5 = l5_rows[0] if l5_rows else {}
    l0 = l0_rows[0] if l0_rows else {}
    l7 = l7_rows[0] if l7_rows else {}

    charges: list[FreightChargeLine210] = []
    for l1_idx, l1 in enumerate(l1_rows):
        charge_res = _parse_money(
            opt_str(l1, "L104"),
            currency=currency,
            document_type=document_type,
            field_path=f"{field_path}.L1[{l1_idx}].L104",
        )
        if charge_res.is_err:
            return Result.fail(charge_res.unwrap_err())
        rq_code = opt_str(l1, "L103")
        sc_code = opt_str(l1, "L108")
        charges.append(
            FreightChargeLine210(
                line_number=opt_int(l1, "L101"),
                freight_rate=opt_str(l1, "L102"),
                rate_qualifier=FREIGHT_RATE_QUALIFIERS.to_label(rq_code) if rq_code else None,
                amount=charge_res.value,
                charge_type=SPECIAL_CHARGE_CODES.to_label(sc_code) if sc_code else None,
                description=opt_str(l1, "L112"),
            )
        )

    pkg_code = opt_str(l0, "L009")
    return Result.ok(
        FreightLineItem210(
            line_number=line_num,
            description=opt_str(l5, "L502"),
            commodity_code=opt_str(l5, "L503"),
            billed_quantity=opt_float(l0, "L002"),
            billed_qualifier=opt_str(l0, "L003"),
            weight=build_weight(
                l0, value_key="L004", unit_key="L011", type_key="L005", default_unit_code="L"
            ),
            lading_quantity=opt_int(l0, "L008"),
            packaging=PACKAGING_TYPES.to_label(pkg_code) if pkg_code else None,
            charges=tuple(charges),
            freight_class=opt_str(l7, "L707"),
            references=tuple(collect_references(lx_item)),
            notes=tuple(collect_notes(lx_item)),
        )
    )


def _l0_line_to_bots(line: FreightLineItem210) -> JsonDict:
    l0: JsonDict = {"L001": str(line.line_number)}
    if line.billed_quantity is not None:
        l0["L002"] = format_compact_number(line.billed_quantity)
    put_if(l0, "L003", line.billed_qualifier)
    if line.weight is not None:
        l0["L004"] = format_compact_number(line.weight.value)
        put_if(
            l0,
            "L005",
            WEIGHT_TYPES.to_code(line.weight.type) if line.weight.type else None,
        )
        l0["L011"] = WEIGHT_UNITS.to_code(line.weight.unit)
    if line.lading_quantity is not None:
        l0["L008"] = str(line.lading_quantity)
    put_if(l0, "L009", PACKAGING_TYPES.to_code(line.packaging) if line.packaging else None)
    return l0


def _l1_charges_to_bots(charges: tuple[FreightChargeLine210, ...]) -> list[JsonValue]:
    l1_rows: list[JsonValue] = []
    for idx, ch in enumerate(charges, start=1):
        l1: JsonDict = {"L101": str(ch.line_number or idx)}
        put_if(l1, "L102", ch.freight_rate)
        put_if(
            l1,
            "L103",
            FREIGHT_RATE_QUALIFIERS.to_code(ch.rate_qualifier) if ch.rate_qualifier else None,
        )
        if ch.amount is not None:
            l1["L104"] = ch.amount.amount
        put_if(
            l1,
            "L108",
            SPECIAL_CHARGE_CODES.to_code(ch.charge_type) if ch.charge_type else None,
        )
        put_if(l1, "L112", ch.description)
        l1_rows.append(l1)
    return l1_rows


def _line_item_to_lx_bots(line: FreightLineItem210) -> JsonDict:
    lx_out: JsonDict = {"LX": {"LX01": str(line.line_number)}}
    if line.references:
        lx_out["N9"] = references_to_n9(line.references)
    if line.description or line.commodity_code:
        l5: JsonDict = {"L501": str(line.line_number)}
        put_if(l5, "L502", line.description)
        put_if(l5, "L503", line.commodity_code)
        lx_out["L5"] = [l5]
    if any(
        val is not None
        for val in (line.billed_quantity, line.weight, line.lading_quantity, line.packaging)
    ):
        lx_out["L0"] = [_l0_line_to_bots(line)]
    if line.charges:
        lx_out["L1"] = _l1_charges_to_bots(line.charges)
    if line.freight_class:
        lx_out["L7"] = [{"L701": str(line.line_number), "L707": line.freight_class}]
    if line.notes:
        lx_out["K1"] = notes_to_k1(line.notes)
    return lx_out


def _parse_l3_totals(
    l3: JsonDict,
    *,
    currency: str | None,
    document_type: str,
) -> Result[InvoiceTotals210 | None, CanonicalMappingError]:
    if not l3:
        return Result.ok(None)
    charge_res = _parse_money(
        opt_str(l3, "L305"),
        currency=currency,
        document_type=document_type,
        field_path="L3.L305",
    )
    if charge_res.is_err:
        return Result.fail(charge_res.unwrap_err())
    w_val = opt_float(l3, "L301")
    w_unit = opt_str(l3, "L312") or "L"
    w_qual = opt_str(l3, "L302")
    weight = (
        WeightQuantity(
            value=w_val,
            unit=WEIGHT_UNITS.to_label(w_unit),
            type=WEIGHT_TYPES.to_label(w_qual) if w_qual else None,
        )
        if w_val is not None
        else None
    )
    rq_code = opt_str(l3, "L304")
    return Result.ok(
        InvoiceTotals210(
            weight=weight,
            total_charge=charge_res.value,
            freight_rate=opt_str(l3, "L303"),
            rate_qualifier=FREIGHT_RATE_QUALIFIERS.to_label(rq_code) if rq_code else None,
            volume=build_volume(l3, value_key="L309", unit_key="L310"),
            lading_quantity=opt_int(l3, "L311"),
        )
    )


def _l3_totals_to_bots(totals: InvoiceTotals210 | None) -> JsonDict:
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
        l3["L312"] = WEIGHT_UNITS.to_code(totals.weight.unit)
    put_if(l3, "L303", totals.freight_rate)
    put_if(
        l3,
        "L304",
        FREIGHT_RATE_QUALIFIERS.to_code(totals.rate_qualifier) if totals.rate_qualifier else None,
    )
    if totals.total_charge is not None:
        l3["L305"] = totals.total_charge.amount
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


class X12FreightInvoice210Mapper:
    """Bidirectional pure domain mapper for X12 210 <-> FreightInvoice210."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = FreightInvoice210.TRANSACTION_TYPE
    document_type: str = FreightInvoice210.DOCUMENT_TYPE
    schema_version: str = FreightInvoice210.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 210 AST dict into a canonical FreightInvoice210 document."""
        b3 = opt_dict(ast_dict, "B3")
        invoice_number = opt_str(b3, "B302")
        if invoice_number is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B3.B302",
                    document_type=self.document_type,
                )
            )
        c3 = opt_dict(ast_dict, "C3")
        currency = opt_str(c3, "C301")

        net_res = _parse_money(
            opt_str(b3, "B307"),
            currency=currency,
            document_type=self.document_type,
            field_path="B3.B307",
        )
        if net_res.is_err:
            return Result.fail(net_res.unwrap_err())

        lines: list[FreightLineItem210] = []
        for idx, lx_item in enumerate(opt_loop_or_segment_list(ast_dict, "LX"), start=1):
            li_res = _parse_lx_line_item(
                lx_item,
                fallback_seq=idx,
                currency=currency,
                document_type=self.document_type,
                field_path=f"loop_LX[{idx - 1}]",
            )
            if li_res.is_err:
                return Result.fail(li_res.unwrap_err())
            lines.append(li_res.unwrap())

        totals_res = _parse_l3_totals(
            opt_dict(ast_dict, "L3"),
            currency=currency,
            document_type=self.document_type,
        )
        if totals_res.is_err:
            return Result.fail(totals_res.unwrap_err())

        pay_code = opt_str(b3, "B304")
        instructions = tuple(
            val
            for h3 in opt_dict_list(ast_dict, "H3")
            if (val := opt_str(h3, "H302") or opt_str(h3, "H301")) is not None
        )
        doc = FreightInvoice210(
            standard_version=standard_version,
            invoice_number=invoice_number,
            shipment_id=opt_str(b3, "B303"),
            carrier_scac=opt_str(b3, "B311"),
            payment_method=PAYMENT_METHODS.to_label(pay_code) if pay_code else None,
            invoice_date=format_iso_date(opt_str(b3, "B306")),
            currency=currency,
            net_amount_due=net_res.value,
            payment_terms=_parse_itd(opt_dict(ast_dict, "ITD")),
            references=tuple(collect_references(ast_dict)),
            dates=tuple(collect_date_events(ast_dict)),
            notes=tuple(collect_notes(ast_dict)),
            handling_instructions=instructions,
            transport_legs=tuple(_collect_r3_legs(ast_dict)),
            parties=tuple(collect_parties(ast_dict)),
            equipment=tuple(collect_equipment_refs(ast_dict)),
            line_items=tuple(lines),
            totals=totals_res.value,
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
        """Validate a Business JSON payload dict against FreightInvoice210 rules."""
        doc_res = FreightInvoice210.from_dict(business_payload)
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
        """Convert a canonical FreightInvoice210 payload back into Bots X12 210 AST."""
        doc_res = FreightInvoice210.from_dict(business_payload)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        b3: JsonDict = {"B302": doc.invoice_number}
        put_if(b3, "B303", doc.shipment_id)
        put_if(
            b3,
            "B304",
            PAYMENT_METHODS.to_code(doc.payment_method) if doc.payment_method else None,
        )
        put_if(b3, "B306", unformat_x12_date(doc.invoice_date))
        if doc.net_amount_due is not None:
            b3["B307"] = doc.net_amount_due.amount
        put_if(b3, "B311", doc.carrier_scac)

        ast_out: JsonDict = {"B3": b3}
        self._populate_optional_sections(doc, ast_out)
        return Result.ok(ast_out)

    @staticmethod
    def _populate_optional_sections(doc: FreightInvoice210, ast_out: JsonDict) -> None:
        if doc.currency:
            ast_out["C3"] = {"C301": doc.currency}
        itd = _itd_to_bots(doc.payment_terms)
        if itd:
            ast_out["ITD"] = itd
        if doc.references:
            ast_out["N9"] = references_to_n9(doc.references)
        if doc.dates:
            ast_out["G62"] = date_events_to_bots(doc.dates)
        if doc.transport_legs:
            r3_rows = _r3_legs_to_bots(doc.transport_legs)
            if r3_rows:
                ast_out["R3"] = r3_rows
        if doc.handling_instructions:
            ast_out["H3"] = [{"H302": instr} for instr in doc.handling_instructions]
        X12FreightInvoice210Mapper._populate_collection_sections(doc, ast_out)

    @staticmethod
    def _populate_collection_sections(doc: FreightInvoice210, ast_out: JsonDict) -> None:
        if doc.notes:
            ast_out["K1"] = notes_to_k1(doc.notes)
        if doc.parties:
            ast_out["loop_N1"] = [party_to_bots(p) for p in doc.parties]
        if doc.equipment:
            ast_out["loop_N7"] = [equipment_ref_to_bots(eq) for eq in doc.equipment]
        if doc.line_items:
            ast_out["loop_LX"] = [_line_item_to_lx_bots(li) for li in doc.line_items]
        l3 = _l3_totals_to_bots(doc.totals)
        if l3:
            ast_out["L3"] = l3
