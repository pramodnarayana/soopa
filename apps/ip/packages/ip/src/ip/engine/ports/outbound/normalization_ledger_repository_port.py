"""NormalizationLedgerRepositoryPort for L3 normalization lineage and idempotency guard."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    ProducedCanonicalRef,
)


class NormalizationLedgerRepositoryPort(Protocol):
    """Port for recording and querying normalization audit ledger entries on tenant shards."""

    async def get_latest_version(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> int | None:
        """Retrieve the highest processed replica version for this replica and normalizer."""
        ...

    async def get_produced_refs(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        """Retrieve the canonical references produced by the most recent normalization run."""
        ...

    async def record_entry(self, entry: NormalizationLedgerEntry) -> None:
        """Persist an append-only normalization ledger execution entry."""
        ...

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizationLedgerEntry]:
        """Returns normalization ledger entries associated with a trace_id."""
        ...

    async def list_canonical_refs_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        """Returns deduplicated canonical references produced during normalization for a trace."""
        ...

    async def list_canonical_types_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[str, ...]:
        """Returns deduplicated canonical entity types produced during normalization for a trace."""
        ...
