"""Outbound query port for the Tenant IP Operations Dashboard Data Plane aggregation."""

from __future__ import annotations

from typing import Protocol

from ip.engine.domain.trace.dashboard import IpDashboardCriteria, IpTraceDashboardAggregation


class TraceDashboardQueryPort(Protocol):
    """Read-only SQL aggregation port for Tenant IP Data Plane operational metrics."""

    async def get_dashboard_summary(
        self, criteria: IpDashboardCriteria
    ) -> IpTraceDashboardAggregation:
        """Aggregates deduplicated trace KPIs, series, entity mix, and recent/attention feeds."""
        ...


__all__ = ["TraceDashboardQueryPort"]
