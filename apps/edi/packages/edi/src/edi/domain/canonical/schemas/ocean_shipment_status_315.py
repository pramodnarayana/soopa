"""Canonical Ocean Shipment Status Details (X12 315) Business JSON domain schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.envelope import (
    CANONICAL_SCHEMA_VERSION,
    DateEvent,
    Reference,
    format_iso_date,
    opt_str,
    parse_canonical_envelope,
    parse_dict_list,
    parse_optional_dict,
    parse_optional_str_list,
    put_list,
    put_str,
    req_str,
)
from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.canonical.x12_codes import SHIPMENT_STATUS_EVENTS
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "OceanPortCall",
    "OceanShipmentStatus315",
    "OceanVesselVoyage",
]


@dataclass(frozen=True, kw_only=True)
class OceanPortCall:
    """Port / terminal call stop from X12 `R4` or EDIFACT `LOC` (`304`/`315`/`IFTMIN`)."""

    port_function: str
    location_qualifier: str | None = None
    port_code: str | None = None
    port_name: str | None = None
    country: str | None = None
    terminal_name: str | None = None
    state: str | None = None
    dates: tuple[DateEvent, ...] = ()

    def to_dict(self) -> JsonDict:
        out: JsonDict = {"port_function": self.port_function}
        for key, val in (
            ("location_qualifier", self.location_qualifier),
            ("port_code", self.port_code),
            ("port_name", self.port_name),
            ("country", self.country),
            ("terminal_name", self.terminal_name),
            ("state", self.state),
        ):
            put_str(out, key, val)
        put_list(out, "dates", [d.to_dict() for d in self.dates])
        return out

    @classmethod
    def from_dict(
        cls, raw: JsonDict, *, document_type: str, field_path: str
    ) -> Result[OceanPortCall, CanonicalMappingError]:
        fn_res = req_str(
            raw,
            "port_function",
            document_type=document_type,
            field_path=f"{field_path}.port_function",
        )
        if fn_res.is_err:
            return Result.fail(fn_res.unwrap_err())
        dates_res = parse_dict_list(
            raw,
            "dates",
            document_type=document_type,
            parser=lambda item, idx: DateEvent.from_dict(
                item, document_type=document_type, field_path=f"{field_path}.dates[{idx}]"
            ),
        )
        if dates_res.is_err:
            return Result.fail(dates_res.unwrap_err())
        return Result.ok(
            cls(
                port_function=fn_res.unwrap(),
                location_qualifier=opt_str(raw, "location_qualifier"),
                port_code=opt_str(raw, "port_code"),
                port_name=opt_str(raw, "port_name"),
                country=opt_str(raw, "country"),
                terminal_name=opt_str(raw, "terminal_name"),
                state=opt_str(raw, "state"),
                dates=dates_res.unwrap(),
            )
        )


@dataclass(frozen=True, kw_only=True)
class OceanVesselVoyage:
    """Vessel & voyage identification (`Q2` / `V1` / `TDT`)."""

    vessel_code: str | None = None
    vessel_name: str | None = None
    voyage_number: str | None = None
    carrier_scac: str | None = None
    country: str | None = None

    def to_dict(self) -> JsonDict:
        out: JsonDict = {}
        for key, val in (
            ("vessel_code", self.vessel_code),
            ("vessel_name", self.vessel_name),
            ("voyage_number", self.voyage_number),
            ("carrier_scac", self.carrier_scac),
            ("country", self.country),
        ):
            put_str(out, key, val)
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[OceanVesselVoyage, CanonicalMappingError]:
        return Result.ok(
            cls(
                vessel_code=opt_str(raw, "vessel_code"),
                vessel_name=opt_str(raw, "vessel_name"),
                voyage_number=opt_str(raw, "voyage_number"),
                carrier_scac=opt_str(raw, "carrier_scac"),
                country=opt_str(raw, "country"),
            )
        )


@dataclass(frozen=True, kw_only=True)
class OceanShipmentStatus315:
    """Canonical Business JSON root document for Ocean Shipment Status (X12 315)."""

    DOCUMENT_TYPE: ClassVar[str] = "ocean_shipment_status"
    TRANSACTION_TYPE: ClassVar[str] = "315"
    SCHEMA_VERSION: ClassVar[str] = CANONICAL_SCHEMA_VERSION
    STANDARD: ClassVar[EdiStandard] = EdiStandard.X12

    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_type: str = DOCUMENT_TYPE
    transaction_type: str = TRANSACTION_TYPE
    standard: str = STANDARD.value
    standard_version: str | None = None

    status: str
    status_date: str | None = None
    status_time: str | None = None
    location_code: str | None = None
    location_name: str | None = None
    equipment_initial: str | None = None
    equipment_number: str | None = None
    equipment_status: str | None = None
    equipment_type: str | None = None

    references: tuple[Reference, ...] = ()
    vessel: OceanVesselVoyage | None = None
    ports: tuple[OceanPortCall, ...] = ()
    status_events: tuple[str, ...] = ()

    def extract_search_metadata(self) -> dict[str, JsonValue]:
        """Extract canonical search metadata fields for X12 315."""
        meta: dict[str, JsonValue] = {}
        ref = next(
            (r.value for r in self.references if r.type in {"Bill of Lading", "Booking Number"}),
            None,
        )
        b_ref = ref or self.equipment_number
        if b_ref is not None:
            meta["business_reference"] = b_ref
        if self.equipment_number is not None:
            meta["equipment_number"] = self.equipment_number
        return meta

    def to_dict(self) -> JsonDict:
        out: JsonDict = {
            "schema_version": self.schema_version,
            "document_type": self.document_type,
            "transaction_type": self.transaction_type,
            "standard": self.standard,
        }
        put_str(out, "standard_version", self.standard_version)
        out["status"] = self.status
        for key, val in (
            ("status_date", self.status_date),
            ("status_time", self.status_time),
            ("location_code", self.location_code),
            ("location_name", self.location_name),
            ("equipment_initial", self.equipment_initial),
            ("equipment_number", self.equipment_number),
            ("equipment_status", self.equipment_status),
            ("equipment_type", self.equipment_type),
        ):
            put_str(out, key, val)
        put_list(out, "references", [r.to_dict() for r in self.references])
        if self.vessel is not None:
            v_dict = self.vessel.to_dict()
            if v_dict:
                out["vessel"] = v_dict
        put_list(out, "ports", [p.to_dict() for p in self.ports])
        if self.status_events:
            out["status_events"] = list(self.status_events)
        return out

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[OceanShipmentStatus315, CanonicalMappingError]:
        env_res = parse_canonical_envelope(
            raw,
            expected_document_type=cls.DOCUMENT_TYPE,
            expected_standard=cls.STANDARD,
            expected_transaction_type=cls.TRANSACTION_TYPE,
        )
        if env_res.is_err:
            return Result.fail(env_res.unwrap_err())
        env = env_res.unwrap()

        st_res = req_str(raw, "status", document_type=cls.DOCUMENT_TYPE, field_path="status")
        if st_res.is_err:
            return Result.fail(st_res.unwrap_err())
        raw_st = st_res.unwrap()
        st_val = (
            SHIPMENT_STATUS_EVENTS.to_label(SHIPMENT_STATUS_EVENTS.to_code(raw_st))
            if SHIPMENT_STATUS_EVENTS.is_known(raw_st)
            else raw_st
        )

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
        events_res = parse_optional_str_list(
            raw, "status_events", document_type=cls.DOCUMENT_TYPE, field_path="status_events"
        )
        if events_res.is_err:
            return Result.fail(events_res.unwrap_err())

        st_date_raw = opt_str(raw, "status_date")
        st_date = format_iso_date(st_date_raw) if st_date_raw else None
        return Result.ok(
            cls(
                schema_version=env.schema_version,
                document_type=env.document_type,
                transaction_type=env.transaction_type,
                standard=env.standard,
                standard_version=env.standard_version,
                status=st_val,
                status_date=st_date,
                status_time=opt_str(raw, "status_time"),
                location_code=opt_str(raw, "location_code"),
                location_name=opt_str(raw, "location_name"),
                equipment_initial=opt_str(raw, "equipment_initial"),
                equipment_number=opt_str(raw, "equipment_number"),
                equipment_status=opt_str(raw, "equipment_status"),
                equipment_type=opt_str(raw, "equipment_type"),
                references=refs_res.unwrap(),
                vessel=vessel_res.value,
                ports=ports_res.unwrap(),
                status_events=events_res.unwrap(),
            )
        )
