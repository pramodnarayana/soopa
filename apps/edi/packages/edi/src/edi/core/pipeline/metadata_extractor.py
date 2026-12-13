import structlog
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.json_extractor import GenericJsonExtractor

from edi.domain.canonical.outcome import CanonicalMappedDocument
from edi.domain.canonical.registry import (
    CanonicalMapperRegistry,
    build_default_canonical_registry,
)
from edi.domain.metadata.extractors import EXTRACTOR_CONFIG

logger = structlog.get_logger(__name__)


class MetadataExtractorService:
    """Service responsible for extracting indexed business metadata from EDI or Business JSON."""

    def __init__(
        self,
        config: dict[str, dict[str, str]] | None = None,
        canonical_registry: CanonicalMapperRegistry | None = None,
    ) -> None:
        self.config: dict[str, dict[str, str]] = config or EXTRACTOR_CONFIG
        self._canonical_registry = canonical_registry or build_default_canonical_registry()

    def extract(self, transaction_type: str, payload: JsonValue) -> dict[str, JsonValue]:
        """Extract metadata fields from Bots/EDI JSON payload based on transaction_type."""
        if not transaction_type or transaction_type not in self.config:
            logger.debug(
                "metadata_extractor.config_not_found",
                transaction_type=transaction_type,
            )
            return {}

        return GenericJsonExtractor.extract_payload(self.config[transaction_type], payload)

    def extract_from_mapped_document(self, mapped: CanonicalMappedDocument) -> JsonDict:
        """Extract indexed search metadata directly from a validated CanonicalMappedDocument."""
        return dict(mapped.search_metadata)

    def extract_from_business_json(self, payload: JsonDict) -> JsonDict:
        """Extract normalized search metadata directly from a Canonical Business JSON dict."""
        res = self._canonical_registry.validate_business_json(payload)
        if res.is_err:
            logger.debug(
                "canonical_metadata_extraction_skipped",
                error_code=res.unwrap_err().code.value,
            )
            return {}
        return dict(res.unwrap().search_metadata)
