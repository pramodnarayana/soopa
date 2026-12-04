"""Normalization, GEM, and canonical domain enumerations."""

from enum import StrEnum


class NormalizationOutcome(StrEnum):
    """Result of normalizing an L2 replica snapshot into canonical domain records."""

    NORMALIZED = "NORMALIZED"
    REJECTED = "REJECTED"
    SKIPPED_STALE = "SKIPPED_STALE"
    TOMBSTONED = "TOMBSTONED"
    SKIPPED_NO_NORMALIZER = "SKIPPED_NO_NORMALIZER"


class RuleSeverity(StrEnum):
    """Action severity for a canonical entity quality validation rule."""

    REJECT = "REJECT"
    FLAG = "FLAG"


class NormalizationRejectionReason(StrEnum):
    """Typed failure code for a canonical normalization or validation rejection."""

    MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
    SCHEMA_VALIDATION_FAILED = "SCHEMA_VALIDATION_FAILED"
    QUALITY_RULE_REJECTED = "QUALITY_RULE_REJECTED"
    NORMALIZER_ERROR = "NORMALIZER_ERROR"
    UNRESOLVED_REFERENCE = "UNRESOLVED_REFERENCE"


class PendingReferenceStatus(StrEnum):
    """Resolution status of a late-arriving canonical source reference."""

    PENDING = "PENDING"
    RESOLVED = "RESOLVED"


class CanonicalAction(StrEnum):
    """Mutation action applied to a canonical domain record."""

    UPSERT = "UPSERT"
    TOMBSTONE = "TOMBSTONE"


class GemMatchStatus(StrEnum):
    """Reconciliation state of a GlobalEntityMap (GEM) crosswalk link."""

    AUTO_MATCHED = "AUTO_MATCHED"
    CONFIRMED = "CONFIRMED"
    UNMATCHED = "UNMATCHED"
