"""Itron OpenWay Collection Engine interval meter reading request builder."""

from __future__ import annotations

from ip.sdk import RequestBuilder, RequestSpec
from ip.solutions.domains.energy.building_blocks.soap_envelopes import build_soap_envelope
from ip.solutions.domains.energy.commands import MeterReadingExtractCommand
from ip.solutions.domains.energy.itron.itron_headers import build_itron_soap_headers
from ip.solutions.domains.energy.itron.itron_payloads import build_itron_extract_payload


def fetch_itron_meter_readings(cmd: MeterReadingExtractCommand) -> RequestSpec:
    """Pure request builder constructing a standard SOAP 1.2 POST request for Itron OpenWay meter extraction."""
    soap_body = build_soap_envelope(
        service_namespace="http://itron.com/openway/collection/v1",
        operation_name="ExtractIntervalData",
        payload_xml=build_itron_extract_payload(cmd),
    )

    return (
        RequestBuilder.post("/AsynchronousCollection/v1/Extract")
        .with_headers(build_itron_soap_headers("ExtractIntervalData"))
        .with_body(soap_body)
        .build()
    )


__all__ = ["fetch_itron_meter_readings"]
