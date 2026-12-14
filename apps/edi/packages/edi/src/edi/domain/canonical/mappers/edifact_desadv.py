"""Bidirectional Canonical Mapper for EDIFACT DESADV (Despatch Advice)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.edifact_codes import EDIFACT_UNIT_CODES
from edi.domain.canonical.envelope import (
    format_compact_number,
    opt_dict,
    opt_dict_list,
    opt_float,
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
    tdt_leg_to_bots,
)
from edi.domain.canonical.mappers._x12_common import put_if
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.advance_ship_notice import (
    AdvanceShipNotice,
    AsnHierarchyNode,
    AsnProductIdentifier,
)
from edi.domain.canonical.x12_codes import PRODUCT_ID_TYPES
from edi.domain.transaction.enums import EdiStandard

__all__ = ["EdifactDesadvMapper"]


def _extract_cps_packaging(
    cps_item: JsonDict,
) -> tuple[str | None, int | None, tuple[str, ...]]:
    pac_items = opt_loop_or_segment_list(cps_item, "PAC")
    packaging: str | None = None
    package_count: int | None = None
    marks: list[str] = []
    for pac_item in pac_items:
        pac = opt_dict(pac_item, "PAC")
        if package_count is None:
            package_count = opt_int(pac, "7224")
        if packaging is None:
            packaging = opt_str(pac, "C202.7065")
        for pci_item in opt_loop_or_segment_list(pac_item, "PCI"):
            for gin_item in opt_loop_or_segment_list(pci_item, "GIN"):
                gin = opt_dict(gin_item, "GIN")
                for col_idx in (1, 2):
                    val = opt_str(gin, f"C208#1.7402#{col_idx}")
                    if val:
                        marks.append(val)
    return packaging, package_count, tuple(marks)


def _extract_lin_products(lin_item: JsonDict) -> tuple[AsnProductIdentifier, ...]:
    pids: list[AsnProductIdentifier] = []
    lin = opt_dict(lin_item, "LIN")
    code_val = opt_str(lin, "C212.7140")
    code_type = opt_str(lin, "C212.7143")
    if code_val:
        label = PRODUCT_ID_TYPES.to_label(code_type) if code_type else "Item Number"
        pids.append(AsnProductIdentifier(type=label, value=code_val))
    for pia in opt_dict_list(lin_item, "PIA"):
        for slot in range(1, 6):
            p_val = opt_str(pia, f"C212#{slot}.7140")
            p_type = opt_str(pia, f"C212#{slot}.7143")
            if p_val:
                label = PRODUCT_ID_TYPES.to_label(p_type) if p_type else "Seller Part"
                pids.append(AsnProductIdentifier(type=label, value=p_val))
    return tuple(pids)


def _extract_lin_description(lin_item: JsonDict) -> str | None:
    for imd in opt_dict_list(lin_item, "IMD"):
        text = opt_str(imd, "C273.7008#1")
        if text:
            return text
    return None


def _extract_lin_quantity(lin_item: JsonDict) -> tuple[float | None, str | None]:
    for qty in opt_dict_list(lin_item, "QTY"):
        q_val = opt_float(qty, "C186.6060")
        if q_val is not None:
            u_code = opt_str(qty, "C186.6411")
            return q_val, EDIFACT_UNIT_CODES.to_label(u_code) if u_code else None
    return None, None


def _lin_node_to_bots(node: AsnHierarchyNode) -> JsonDict:
    lin: JsonDict = {}
    put_if(lin, "1082", node.line_number)
    if node.product_ids:
        primary = node.product_ids[0]
        lin["C212.7140"] = primary.value
        lin["C212.7143"] = PRODUCT_ID_TYPES.to_code(primary.type)
    entry: JsonDict = {"LIN": lin}
    if len(node.product_ids) > 1:
        pia: JsonDict = {"4347": "1"}
        for idx, pid in enumerate(node.product_ids[1:6], start=1):
            pia[f"C212#{idx}.7140"] = pid.value
            pia[f"C212#{idx}.7143"] = PRODUCT_ID_TYPES.to_code(pid.type)
        entry["PIA"] = [pia]
    if node.description:
        entry["IMD"] = [{"7077": "F", "C273.7008#1": node.description}]
    if node.quantity_shipped is not None:
        qty: JsonDict = {
            "C186.6063": "12",
            "C186.6060": format_compact_number(node.quantity_shipped),
        }
        if node.quantity_unit:
            qty["C186.6411"] = EDIFACT_UNIT_CODES.to_code(node.quantity_unit)
        entry["QTY"] = [qty]
    if node.references:
        entry["loop_RFF"] = rff_references_to_bots(node.references, as_loop=True)
    if node.dates:
        entry["DTM"] = dtm_events_to_bots(node.dates)
    if node.notes:
        entry["FTX"] = ftx_notes_to_bots(node.notes)
    return entry


def _node_to_cps_entry(node: AsnHierarchyNode) -> JsonDict:
    cps_seg: JsonDict = {"7164": node.id}
    put_if(cps_seg, "7166", node.parent_id)
    cps_entry: JsonDict = {"CPS": cps_seg}
    if node.marks or node.package_count is not None or node.packaging:
        pac: JsonDict = {}
        if node.package_count is not None:
            pac["7224"] = str(node.package_count)
        put_if(pac, "C202.7065", node.packaging)
        pac_entry: JsonDict = {"PAC": pac}
        if node.marks:
            pac_entry["loop_PCI"] = [
                {
                    "PCI": {"4233": "33E"},
                    "loop_GIN": [{"GIN": {"7405": "BJ", "C208#1.7402#1": m}} for m in node.marks],
                }
            ]
        cps_entry["loop_PAC"] = [pac_entry]
    return cps_entry


def _build_cps_loops(nodes: tuple[AsnHierarchyNode, ...]) -> list[JsonValue]:
    cps_list: list[JsonDict] = []
    cps_by_id: dict[str, JsonDict] = {}
    item_nodes: list[AsnHierarchyNode] = []

    for node in nodes:
        if node.level == "Item":
            item_nodes.append(node)
            continue
        cps_entry = _node_to_cps_entry(node)
        cps_list.append(cps_entry)
        cps_by_id[node.id] = cps_entry

    if not cps_list:
        default_cps: JsonDict = {"CPS": {"7164": "1"}}
        cps_list.append(default_cps)
        cps_by_id["1"] = default_cps

    for item in item_nodes:
        target = (cps_by_id.get(item.parent_id) if item.parent_id else None) or cps_list[-1]
        lin_list = target.setdefault("loop_LIN", [])
        if isinstance(lin_list, list):
            lin_list.append(_lin_node_to_bots(item))
    return list(cps_list)


class EdifactDesadvMapper:
    """Bidirectional pure domain mapper for EDIFACT DESADV <-> AdvanceShipNotice."""

    standard: EdiStandard = EdiStandard.EDIFACT
    transaction_type: str = "DESADV"
    document_type: str = AdvanceShipNotice.DOCUMENT_TYPE
    schema_version: str = AdvanceShipNotice.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots EDIFACT DESADV AST dict into canonical AdvanceShipNotice."""
        bgm = opt_dict(ast_dict, "BGM")
        asn_id = bgm_document_number(bgm)
        if asn_id is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="BGM.C106.1004", document_type=self.document_type
                )
            )
        cps_items = opt_loop_or_segment_list(ast_dict, "CPS")
        if not cps_items:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="loop_CPS", document_type=self.document_type
                )
            )

        nodes: list[AsnHierarchyNode] = []
        for idx, cps_item in enumerate(cps_items, start=1):
            cps = opt_dict(cps_item, "CPS")
            cps_id = opt_str(cps, "7164") or str(idx)
            parent_id = opt_str(cps, "7166")
            pkg_code, pkg_count, marks = _extract_cps_packaging(cps_item)
            nodes.append(
                AsnHierarchyNode(
                    id=cps_id,
                    parent_id=parent_id,
                    level="Pack / Carton" if marks or pkg_count else "Shipment",
                    packaging=pkg_code,
                    package_count=pkg_count,
                    marks=marks,
                    notes=tuple(collect_ftx_notes(cps_item)),
                )
            )
            for l_idx, lin_item in enumerate(opt_loop_or_segment_list(cps_item, "LIN"), start=1):
                lin = opt_dict(lin_item, "LIN")
                qty_val, qty_unit = _extract_lin_quantity(lin_item)
                measures = [
                    parsed[1]
                    for mea in opt_dict_list(lin_item, "MEA")
                    if (parsed := parse_mea_quantity(mea)) is not None
                ]
                nodes.append(
                    AsnHierarchyNode(
                        id=f"{cps_id}.{l_idx}",
                        parent_id=cps_id,
                        level="Item",
                        line_number=opt_str(lin, "1082") or str(l_idx),
                        product_ids=_extract_lin_products(lin_item),
                        description=_extract_lin_description(lin_item),
                        quantity_shipped=qty_val,
                        quantity_unit=qty_unit,
                        references=tuple(collect_rff_references(lin_item)),
                        dates=tuple(collect_dtm_events(lin_item)),
                        measurements=tuple(measures),
                        notes=tuple(collect_ftx_notes(lin_item)),
                    )
                )

        cnt_rows = opt_dict_list(ast_dict, "CNT")
        totals_qty = opt_float(cnt_rows[0], "C270.6066") if cnt_rows else None
        doc = AdvanceShipNotice(
            standard=self.standard.value,
            transaction_type=self.transaction_type,
            standard_version=standard_version,
            asn_id=asn_id,
            purpose=bgm_function_label(bgm),
            totals_quantity=totals_qty,
            dates=tuple(collect_dtm_events(ast_dict)),
            references=tuple(collect_rff_references(ast_dict)),
            parties=tuple(collect_nad_parties(ast_dict)),
            transport_legs=tuple(collect_tdt_legs(ast_dict)),
            equipment=tuple(collect_eqd_equipment(ast_dict)),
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
        """Validate a Business JSON payload dict against EDIFACT DESADV rules."""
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
        """Convert canonical AdvanceShipNotice payload back into Bots EDIFACT DESADV AST."""
        doc_res = AdvanceShipNotice.from_dict(business_payload, expected_standard=self.standard)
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
                doc_code="351",
                doc_number=doc.asn_id,
                function_label=doc.purpose,
                version_family=version_family,
            )
        }
        if doc.dates:
            ast_out["DTM"] = dtm_events_to_bots(doc.dates)
        if doc.references:
            ast_out["loop_RFF"] = rff_references_to_bots(doc.references, as_loop=True)
        if doc.parties:
            ast_out["loop_NAD"] = [nad_party_to_bots(p) for p in doc.parties]
        if doc.transport_legs:
            ast_out["loop_TDT"] = [tdt_leg_to_bots(leg) for leg in doc.transport_legs]
        if doc.equipment:
            ast_out["loop_EQD"] = [eqd_to_bots(eq) for eq in doc.equipment]

        ast_out["loop_CPS"] = _build_cps_loops(doc.hierarchy_nodes)
        if doc.totals_quantity is not None:
            ast_out["CNT"] = [
                {"C270.6069": "2", "C270.6066": format_compact_number(doc.totals_quantity)}
            ]
        return Result.ok(ast_out)
