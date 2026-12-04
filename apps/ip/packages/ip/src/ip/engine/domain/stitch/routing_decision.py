"""Domain entity auditing Hub-to-Stitch routing decisions (MATCHED vs FILTERED)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar

from seedwork.utils import generate_id

from ip.engine.domain.enums import IpIdPrefix


class StitchRoutingOutcome(StrEnum):
    """Outcome of evaluating an active Stitch arrow against a canonical Hub event."""

    MATCHED = "MATCHED"
    FILTERED = "FILTERED"
    FAILED = "FAILED"


@dataclass(frozen=True, kw_only=True)
class StitchRoutingDecision:
    """Immutable Support-First audit entry recording why a Stitch arrow fired or was filtered."""

    ID_PREFIX: ClassVar[str] = IpIdPrefix.STITCH_ROUTING_DECISION.value

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    stitch_id: str
    canonical_event_type: str
    outcome: StitchRoutingOutcome
    reason: str | None = None
    workflow_run_id: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trace_id: str,
        correlation_id: str | None = None,
        stitch_id: str,
        canonical_event_type: str,
        outcome: StitchRoutingOutcome,
        reason: str | None = None,
        workflow_run_id: str | None = None,
        now: datetime | None = None,
    ) -> StitchRoutingDecision:
        return cls(
            id=generate_id(cls.ID_PREFIX),
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            stitch_id=stitch_id,
            canonical_event_type=canonical_event_type,
            outcome=outcome,
            reason=reason,
            workflow_run_id=workflow_run_id,
            created_at=now or datetime.now(UTC),
        )


__all__ = [
    "StitchRoutingDecision",
    "StitchRoutingOutcome",
]
