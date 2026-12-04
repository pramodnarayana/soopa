"""L3 Normalization Domain Protocols and Abstract Interfaces."""

from __future__ import annotations

from typing import Protocol

from seedwork.domain.types import JsonDict

from ip.engine.domain.normalization.dtos import (
    ReplicaSnapshot,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.enums import RuleSeverity


class QualityRule(Protocol):
    """Protocol for pure business and data quality validation rules."""

    @property
    def code(self) -> str: ...

    @property
    def severity(self) -> RuleSeverity: ...

    def evaluate(self, fields: JsonDict) -> str | None: ...


class StreamNormalizerProtocol(Protocol):
    """Pure unversioned domain protocol for deterministic Layer 3 stream normalizers."""

    @property
    def normalizer_id(self) -> str: ...

    @property
    def target_types(self) -> tuple[str, ...]: ...

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult: ...


__all__ = [
    "QualityRule",
    "StreamNormalizerProtocol",
]
