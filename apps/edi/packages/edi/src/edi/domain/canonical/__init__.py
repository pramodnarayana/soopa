"""Pure Domain Canonical Business JSON schemas, format detection, and mappers."""

from __future__ import annotations

from edi.domain.canonical.format_detector import (
    detect_outbound_payload_format,
    is_business_json_dict,
    normalize_outbound_batch,
)
from edi.domain.canonical.outcome import (
    CanonicalMapOutcome,
    CanonicalMappedDocument,
    CanonicalMappingError,
    MapperNotRegistered,
)
from edi.domain.canonical.registry import (
    CanonicalDocumentMapper,
    CanonicalMapperRegistry,
    build_default_canonical_registry,
)
from edi.domain.canonical.schemas import (
    CommodityLine204,
    Equipment204,
    HandlingUnit204,
    InterlineCarrier204,
    LoadTender204,
    LoadTenderTotals204,
    Order204,
    PalletInfo204,
    ProductIdentifier204,
    Stop204,
)

__all__ = [
    "CanonicalDocumentMapper",
    "CanonicalMapOutcome",
    "CanonicalMappedDocument",
    "CanonicalMapperRegistry",
    "CanonicalMappingError",
    "CommodityLine204",
    "Equipment204",
    "HandlingUnit204",
    "InterlineCarrier204",
    "LoadTender204",
    "LoadTenderTotals204",
    "MapperNotRegistered",
    "Order204",
    "PalletInfo204",
    "ProductIdentifier204",
    "Stop204",
    "build_default_canonical_registry",
    "detect_outbound_payload_format",
    "is_business_json_dict",
    "normalize_outbound_batch",
]
