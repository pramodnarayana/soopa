"""SOOPA Integration Platform Solution SDK (ip-sdk).

Exposes zero-dependency HTTP request builders and pure scalar transform helpers
for authoring plain Python vertical solution logic.
"""

from __future__ import annotations

from ip.sdk.builder import RequestBuilder
from ip.sdk.contracts import HttpRequestBody, RequestSpec
from ip.sdk.transforms import map_enum, parse_iso_datetime, safe_float, safe_int


def build_json_headers(
    content_type: str = "application/json",
    accept: str = "application/json",
) -> dict[str, str]:
    """Standardized HTTP JSON headers helper."""
    return {
        "Content-Type": content_type,
        "Accept": accept,
    }


__all__ = [
    "HttpRequestBody",
    "RequestBuilder",
    "RequestSpec",
    "build_json_headers",
    "map_enum",
    "parse_iso_datetime",
    "safe_float",
    "safe_int",
]
