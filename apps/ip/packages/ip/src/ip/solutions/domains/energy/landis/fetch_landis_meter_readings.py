"""Landis+Gyr HES interval meter reading connector endpoint."""

from __future__ import annotations

from ip.sdk import RequestBuilder, RequestSpec
from ip.solutions.domains.energy.commands import MeterReadingExtractCommand
from ip.solutions.domains.energy.landis.landis_headers import build_landis_headers
from ip.solutions.domains.energy.landis.landis_payloads import build_landis_query_payload


def fetch_landis_meter_readings(cmd: MeterReadingExtractCommand) -> RequestSpec:
    """Pure request builder for Landis+Gyr interval readings."""
    return (
        RequestBuilder.post("/api/v2/meter-readings/query")
        .with_headers(build_landis_headers())
        .with_body(build_landis_query_payload(cmd))
        .build()
    )


__all__ = ["fetch_landis_meter_readings"]
