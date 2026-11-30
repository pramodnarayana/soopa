"""Outbound Port for unified CQRS transaction list and dashboard queries."""

from __future__ import annotations

from typing import Protocol

from edi.domain.transaction.dashboard import (
    TransactionDashboardCriteria,
    TransactionDashboardSummary,
)
from edi.domain.transaction.summary import TransactionListCriteria, TransactionPage


class TransactionQueryRepositoryPort(Protocol):
    """Read-only CQRS projection port returning interchange-level transaction summaries."""

    async def list_transactions(self, criteria: TransactionListCriteria) -> TransactionPage: ...

    async def get_dashboard_summary(
        self, criteria: TransactionDashboardCriteria
    ) -> TransactionDashboardSummary: ...


__all__ = ["TransactionQueryRepositoryPort"]
