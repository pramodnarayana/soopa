"""Landis+Gyr HES power outage events request builder."""

from __future__ import annotations

from ip.sdk import RequestBuilder, RequestSpec
from ip.solutions.domains.energy.building_blocks.query_parameters import build_query_params
from ip.solutions.domains.energy.commands import OutageQueryCommand
from ip.solutions.domains.energy.landis.landis_headers import build_landis_headers


def fetch_landis_outages(cmd: OutageQueryCommand) -> RequestSpec:
    """Builds a standard HTTP GET request with query parameters for Landis outage events."""
    params = build_query_params(
        {
            "fromTimestamp": cmd.from_timestamp,
            "toTimestamp": cmd.to_timestamp,
            "severity": cmd.severity,
            "meterList": ",".join(cmd.meter_serials) if cmd.meter_serials else None,
        }
    )

    return (
        RequestBuilder.get("/api/v2/events/outages")
        .with_headers(build_landis_headers())
        .with_params(params)
        .build()
    )


__all__ = ["fetch_landis_outages"]
