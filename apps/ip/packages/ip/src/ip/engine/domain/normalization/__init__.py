"""Normalization and canonical domain package."""

from ip.engine.domain.normalization.policies import DefaultNormalizationErrorPolicy
from ip.engine.domain.normalization.registries import (
    GENERIC_SCHEMA_NORMALIZER_ID,
    CanonicalEntityRegistry,
    CanonicalTypeIdentifiable,
    CanonicalWriterRegistry,
    GenericSchemaNormalizer,
    StreamNormalizerRegistry,
)

__all__ = [
    "GENERIC_SCHEMA_NORMALIZER_ID",
    "CanonicalEntityRegistry",
    "CanonicalTypeIdentifiable",
    "CanonicalWriterRegistry",
    "DefaultNormalizationErrorPolicy",
    "GenericSchemaNormalizer",
    "StreamNormalizerRegistry",
]
