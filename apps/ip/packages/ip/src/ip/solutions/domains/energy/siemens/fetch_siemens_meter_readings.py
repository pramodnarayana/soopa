"""Siemens EnergyIP HES interval meter reading connector endpoint."""

from __future__ import annotations

from ip.sdk import RequestBuilder, RequestSpec
from ip.solutions.domains.energy.commands import MeterReadingExtractCommand
from ip.solutions.domains.energy.siemens.siemens_headers import build_siemens_headers
from ip.solutions.domains.energy.siemens.siemens_payloads import build_siemens_query_payload


def fetch_siemens_meter_readings(cmd: MeterReadingExtractCommand) -> RequestSpec:
    """Pure request builder for Siemens EnergyIP interval readings."""
    return (
        RequestBuilder.post("/energyip/api/v1/meter-readings/intervals")
        .with_headers(build_siemens_headers())
        .with_body(build_siemens_query_payload(cmd))
        .build()
    )


__all__ = ["fetch_siemens_meter_readings"]
