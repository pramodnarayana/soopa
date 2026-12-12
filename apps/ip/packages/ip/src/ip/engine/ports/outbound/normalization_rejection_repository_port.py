"""NormalizationRejectionRepositoryPort for recording L3 normalization and validation rejections."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.normalization.ledger import NormalizationRejectionEntry


class NormalizationRejectionRepositoryPort(Protocol):
    """Port for recording normalization rejections on tenant shards."""

    async def record_rejection(self, rejection: NormalizationRejectionEntry) -> None:
        """Persist a normalization rejection entry."""
        ...

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[NormalizationRejectionEntry]:
        """Retrieves normalization rejections associated with a trace ID."""
        _ = limit
        return ()
