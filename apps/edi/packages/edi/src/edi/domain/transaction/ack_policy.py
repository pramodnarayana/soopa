"""Pure Domain Policy governing automated X12 997 Functional Acknowledgment eligibility."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from edi.domain.routing.enums import FunctionalAckMode
from edi.domain.transaction.enums import EdiStandard, EdiTransactionType

_FUNCTIONAL_GROUP_FA = "FA"

FUNCTIONAL_ACK_TRANSACTION_TYPES: frozenset[str] = frozenset(
    {
        EdiTransactionType.X12_997.value,
        EdiTransactionType.X12_999.value,
        EdiTransactionType.CONTRL.value,
    }
)


def is_functional_acknowledgment(
    transaction_type: str | None,
    *,
    gs_functional_id: str | None = None,
) -> bool:
    """Return True when transaction headers identify a protocol/functional ACK (997, 999, CONTRL)."""
    if transaction_type is not None:
        normalized = transaction_type.strip().upper()
        if normalized in FUNCTIONAL_ACK_TRANSACTION_TYPES:
            return True
    return gs_functional_id is not None and gs_functional_id.strip().upper() == _FUNCTIONAL_GROUP_FA


@dataclass(frozen=True, kw_only=True)
class FunctionalAckDecision:
    """Structured domain decision indicating whether to issue an automated 997."""

    should_issue: bool
    skip_reason: str | None = None
    is_rejection: bool = False


def resolve_effective_functional_ack_mode(
    *,
    route_mode: FunctionalAckMode | None,
    partner_mode: FunctionalAckMode,
) -> FunctionalAckMode:
    """Resolve hierarchical 997 policy: explicit route override wins, else inherit partner default."""
    return route_mode if route_mode is not None else partner_mode


def should_issue_x12_997(
    *,
    ack_mode: FunctionalAckMode,
    standard: str | None,
    transaction_types: Sequence[str],
    transform_succeeded: bool,
    gs_functional_id: str | None = None,
) -> FunctionalAckDecision:
    """Evaluate route policy, X12 standard, and loop-prevention invariants for Auto-997."""
    norm_standard = (standard or "").strip().lower()
    if norm_standard != EdiStandard.X12.value:
        return FunctionalAckDecision(
            should_issue=False,
            skip_reason="non_x12_standard",
        )

    is_ack_doc = any(
        is_functional_acknowledgment(t, gs_functional_id=gs_functional_id)
        for t in transaction_types
    ) or is_functional_acknowledgment(None, gs_functional_id=gs_functional_id)
    if is_ack_doc:
        return FunctionalAckDecision(
            should_issue=False,
            skip_reason="inbound_is_already_997",
        )

    if ack_mode == FunctionalAckMode.NONE:
        return FunctionalAckDecision(
            should_issue=False,
            skip_reason="ack_mode_disabled",
        )

    if not transform_succeeded and ack_mode == FunctionalAckMode.ON_ACCEPT:
        return FunctionalAckDecision(
            should_issue=False,
            skip_reason="transform_failed_under_on_accept_policy",
        )

    return FunctionalAckDecision(
        should_issue=True,
        is_rejection=not transform_succeeded,
    )


__all__ = [
    "FUNCTIONAL_ACK_TRANSACTION_TYPES",
    "FunctionalAckDecision",
    "is_functional_acknowledgment",
    "resolve_effective_functional_ack_mode",
    "should_issue_x12_997",
]
