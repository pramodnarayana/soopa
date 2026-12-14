"""Bidirectional Canonical Mapper for ANSI X12 315 (Ocean Status Details)."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    format_iso_date,
    format_iso_time,
    opt_dict,
    opt_dict_list,
    opt_loop_or_segment_list,
    opt_str,
    unformat_x12_date,
    unformat_x12_time,
)
from edi.domain.canonical.mappers._x12_common import (
    collect_dtm_segments,
    collect_references,
    dtm_segments_to_bots,
    put_if,
    references_to_n9,
    resolve_x12_version_family,
)
from edi.domain.canonical.outcome import CanonicalMappedDocument, CanonicalMappingError
from edi.domain.canonical.schemas.ocean_shipment_status_315 import (
    OceanPortCall,
    OceanShipmentStatus315,
    OceanVesselVoyage,
)
from edi.domain.canonical.x12_codes import (
    CONTAINER_STATUS_CODES,
    PORT_FUNCTIONS,
    SHIPMENT_STATUS_EVENTS,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = ["X12OceanStatus315Mapper"]


def _parse_r4_ports(
    container: JsonDict, *, document_type: str
) -> Result[tuple[OceanPortCall, ...], CanonicalMappingError]:
    ports: list[OceanPortCall] = []
    for idx, r4_item in enumerate(opt_loop_or_segment_list(container, "R4")):
        r4 = opt_dict(r4_item, "R4")
        fn = opt_str(r4, "R401")
        if fn is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path=f"loop_R4[{idx}].R4.R401", document_type=document_type
                )
            )
        ports.append(
            OceanPortCall(
                port_function=PORT_FUNCTIONS.to_label(fn) if PORT_FUNCTIONS.is_known(fn) else fn,
                location_qualifier=opt_str(r4, "R402"),
                port_code=opt_str(r4, "R403"),
                port_name=opt_str(r4, "R404"),
                country=opt_str(r4, "R405"),
                terminal_name=opt_str(r4, "R406"),
                state=opt_str(r4, "R408"),
                dates=tuple(collect_dtm_segments(r4_item)),
            )
        )
    return Result.ok(tuple(ports))


def _r4_ports_to_bots(
    ports: tuple[OceanPortCall, ...], *, document_type: str = "ocean_shipment_status"
) -> Result[list[JsonValue], CanonicalMappingError]:
    rows: list[JsonValue] = []
    for idx, port in enumerate(ports):
        if not PORT_FUNCTIONS.is_known(port.port_function):
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Unsupported port_function '{port.port_function}' "
                        f"at 'ports[{idx}].port_function'."
                    ),
                    details={
                        "field_path": f"ports[{idx}].port_function",
                        "document_type": document_type,
                    },
                )
            )
        r4: JsonDict = {"R401": PORT_FUNCTIONS.to_code(port.port_function)}
        put_if(r4, "R402", port.location_qualifier)
        put_if(r4, "R403", port.port_code)
        put_if(r4, "R404", port.port_name)
        put_if(r4, "R405", port.country)
        put_if(r4, "R406", port.terminal_name)
        put_if(r4, "R408", port.state)
        entry: JsonDict = {"R4": r4}
        if port.dates:
            entry["DTM"] = dtm_segments_to_bots(port.dates)
        rows.append(entry)
    return Result.ok(rows)


class X12OceanStatus315Mapper:
    """Bidirectional pure domain mapper for X12 315 <-> OceanShipmentStatus315."""

    standard: EdiStandard = EdiStandard.X12
    transaction_type: str = OceanShipmentStatus315.TRANSACTION_TYPE
    document_type: str = OceanShipmentStatus315.DOCUMENT_TYPE
    schema_version: str = OceanShipmentStatus315.SCHEMA_VERSION

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Convert a Bots X12 315 AST dict into canonical OceanShipmentStatus315."""
        b4 = opt_dict(ast_dict, "B4")
        status_code = opt_str(b4, "B403")
        if status_code is None:
            return Result.fail(
                CanonicalMappingError.missing_field(
                    field_path="B4.B403", document_type=self.document_type
                )
            )
        ports_res = _parse_r4_ports(ast_dict, document_type=self.document_type)
        if ports_res.is_err:
            return Result.fail(ports_res.unwrap_err())

        q2 = opt_dict(ast_dict, "Q2")
        vessel = (
            OceanVesselVoyage(
                vessel_code=opt_str(q2, "Q201"),
                country=opt_str(q2, "Q202"),
                voyage_number=opt_str(q2, "Q209"),
                carrier_scac=opt_str(q2, "Q211"),
                vessel_name=opt_str(q2, "Q213"),
            )
            if q2
            else None
        )
        v9_events = tuple(
            ev
            for v9 in opt_dict_list(ast_dict, "V9")
            if (ev := opt_str(v9, "V901") or opt_str(v9, "V902")) is not None
        )
        eq_status = opt_str(b4, "B409")
        doc = OceanShipmentStatus315(
            standard_version=standard_version,
            status=SHIPMENT_STATUS_EVENTS.to_label(status_code),
            status_date=format_iso_date(opt_str(b4, "B404")),
            status_time=format_iso_time(opt_str(b4, "B405")),
            location_code=opt_str(b4, "B406"),
            location_name=opt_str(b4, "B411"),
            equipment_initial=opt_str(b4, "B407"),
            equipment_number=opt_str(b4, "B408"),
            equipment_status=(
                CONTAINER_STATUS_CODES.to_label(eq_status)
                if eq_status and CONTAINER_STATUS_CODES.is_known(eq_status)
                else eq_status
            ),
            equipment_type=opt_str(b4, "B410"),
            references=tuple(collect_references(ast_dict)),
            vessel=vessel,
            ports=ports_res.unwrap(),
            status_events=v9_events,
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
        """Validate a Business JSON payload dict against OceanShipmentStatus315 rules."""
        doc_res = OceanShipmentStatus315.from_dict(business_payload)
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
        """Convert canonical OceanShipmentStatus315 back into Bots X12 315 AST."""
        doc_res = OceanShipmentStatus315.from_dict(business_payload)
        if doc_res.is_err:
            return Result.fail(doc_res.unwrap_err())
        doc = doc_res.unwrap()

        effective_version = (
            doc.standard_version if doc.standard_version is not None else standard_version
        )
        ver_res = resolve_x12_version_family(effective_version, document_type=self.document_type)
        if ver_res.is_err:
            return Result.fail(ver_res.unwrap_err())

        validation_res = _validate_315_codes(doc, document_type=self.document_type)
        if validation_res.is_err:
            return Result.fail(validation_res.unwrap_err())

        b4: JsonDict = {"B403": SHIPMENT_STATUS_EVENTS.to_code(doc.status)}
        put_if(b4, "B404", unformat_x12_date(doc.status_date))
        put_if(b4, "B405", unformat_x12_time(doc.status_time))
        put_if(b4, "B406", doc.location_code)
        put_if(b4, "B407", doc.equipment_initial)
        put_if(b4, "B408", doc.equipment_number)
        put_if(
            b4,
            "B409",
            CONTAINER_STATUS_CODES.to_code(doc.equipment_status) if doc.equipment_status else None,
        )
        put_if(b4, "B410", doc.equipment_type)
        put_if(b4, "B411", doc.location_name)
        ast_out: JsonDict = {"B4": b4}

        if doc.references:
            ast_out["N9"] = references_to_n9(doc.references)
        if doc.vessel is not None:
            q2 = _q2_vessel_to_bots(doc.vessel)
            if q2:
                ast_out["Q2"] = q2
        if doc.ports:
            r4_res = _r4_ports_to_bots(doc.ports, document_type=self.document_type)
            if r4_res.is_err:
                return Result.fail(r4_res.unwrap_err())
            ast_out["loop_R4"] = r4_res.unwrap()
        if doc.status_events:
            ast_out["V9"] = [{"V901": ev} for ev in doc.status_events]
        return Result.ok(ast_out)


def _q2_vessel_to_bots(vessel: OceanVesselVoyage) -> JsonDict:
    q2: JsonDict = {}
    put_if(q2, "Q201", vessel.vessel_code)
    put_if(q2, "Q202", vessel.country)
    put_if(q2, "Q209", vessel.voyage_number)
    put_if(q2, "Q211", vessel.carrier_scac)
    put_if(q2, "Q213", vessel.vessel_name)
    return q2


def _validate_315_codes(
    doc: OceanShipmentStatus315, *, document_type: str
) -> Result[None, CanonicalMappingError]:
    if not SHIPMENT_STATUS_EVENTS.is_known(doc.status):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Unsupported X12 315 status '{doc.status}'.",
                details={"field_path": "status", "document_type": document_type},
            )
        )
    if doc.equipment_status is not None and not CONTAINER_STATUS_CODES.is_known(
        doc.equipment_status
    ):
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"Unsupported equipment_status '{doc.equipment_status}'.",
                details={"field_path": "equipment_status", "document_type": document_type},
            )
        )
    return Result.ok(None)
