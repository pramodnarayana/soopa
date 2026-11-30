"""Unified Pure Tenant-Scoped Inbound Route & Account Resolution Engine.

Matches incoming EDI traffic against tenant InboundRoutes using explicit Inbound EDI Headers
(`isa_sender_id`, `isa_receiver_id`, `gs_sender_id`, `gs_receiver_id`), `transaction_type`,
and optional `content_match_rule` (`SEGMENT_QUALIFIER` or `JSONPATH`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from seedwork.domain.types import JsonValue

from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.content_match_rule import ContentMatchRule, matches_content_rule

__all__ = [
    "InboundRouteCandidate",
    "InboundRouteResolution",
    "InboundRouteResolutionStatus",
    "resolve_inbound_route_candidates",
]


class InboundRouteResolutionStatus(StrEnum):
    """Structured outcome for tenant-scoped inbound EDI route resolution."""

    ACTIVE = "ACTIVE"
    DEFERRED_TO_CONTENT_RULE = "DEFERRED_TO_CONTENT_RULE"
    INACTIVE = "INACTIVE"
    NOT_FOUND = "NOT_FOUND"
    AMBIGUOUS = "AMBIGUOUS"


@dataclass(frozen=True)
class InboundRouteCandidate:
    """Pure projection of a non-deleted, partner-scoped InboundRoute within a single tenant."""

    route_id: str
    tenant_id: str
    name: str | None
    active: bool
    trading_partner_id: str
    partner_account_id: str | None = None
    isa_sender_id: str | None = None
    isa_receiver_id: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    transaction_type: str | None = None
    content_match_rule: ContentMatchRule | None = None


@dataclass(frozen=True)
class InboundRouteResolution:
    """Deterministic result of unified tenant-scoped inbound route resolution."""

    status: InboundRouteResolutionStatus
    route_id: str | None = None
    partner_account_id: str | None = None
    matched_tier: int | None = None
    matched_route_ids: tuple[str, ...] = ()
    inactive_route_ids: tuple[str, ...] = ()
    inactive_route_names: tuple[str, ...] = ()


def _norm(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip().upper()
    return stripped or None


def _matches_isa(
    candidate: InboundRouteCandidate,
    *,
    isa_sender: str | None,
    isa_receiver: str | None,
) -> bool:
    if candidate.isa_sender_id is None and candidate.isa_receiver_id is None:
        return False
    return (
        _norm(isa_sender) is not None
        and _norm(isa_receiver) is not None
        and _norm(candidate.isa_sender_id) == _norm(isa_sender)
        and _norm(candidate.isa_receiver_id) == _norm(isa_receiver)
    )


def _has_gs_constraint(candidate: InboundRouteCandidate) -> bool:
    return bool(_norm(candidate.gs_sender_id) or _norm(candidate.gs_receiver_id))


def _matches_gs(
    candidate: InboundRouteCandidate,
    *,
    gs_sender: str | None,
    gs_receiver: str | None,
    allow_missing_incoming: bool,
) -> bool:
    cand_gs_sender = _norm(candidate.gs_sender_id)
    cand_gs_receiver = _norm(candidate.gs_receiver_id)
    if cand_gs_sender is not None:
        inc_gs_sender = _norm(gs_sender)
        if inc_gs_sender is None:
            if not allow_missing_incoming:
                return False
        elif inc_gs_sender != cand_gs_sender:
            return False
    if cand_gs_receiver is not None:
        inc_gs_receiver = _norm(gs_receiver)
        if inc_gs_receiver is None:
            if not allow_missing_incoming:
                return False
        elif inc_gs_receiver != cand_gs_receiver:
            return False
    return True


def _header_specificity(
    candidate: InboundRouteCandidate,
    *,
    isa_sender: str | None,
    isa_receiver: str | None,
    gs_sender: str | None,
    gs_receiver: str | None,
) -> int | None:
    """Return header match quality: 0 = ISA+GS, 1 = ISA-only, 2 = GS-only, 3 = header-wildcard, None = mismatch."""
    isa_constrained = candidate.isa_sender_id is not None or candidate.isa_receiver_id is not None
    gs_constrained = _has_gs_constraint(candidate)

    if isa_constrained and not _matches_isa(
        candidate, isa_sender=isa_sender, isa_receiver=isa_receiver
    ):
        return None
    if gs_constrained and not _matches_gs(
        candidate,
        gs_sender=gs_sender,
        gs_receiver=gs_receiver,
        allow_missing_incoming=False,
    ):
        return None

    if isa_constrained and gs_constrained:
        return 0
    if isa_constrained:
        return 1
    if gs_constrained:
        return 2
    return 3


def _matches_transaction_type(
    candidate: InboundRouteCandidate,
    transaction_type: str | None,
) -> tuple[bool, bool]:
    """Return (matched, is_exact)."""
    cand_tx = _norm(candidate.transaction_type)
    if cand_tx is None or cand_tx == WILDCARD_TRANSACTION_TYPE:
        return True, False
    inc_tx = _norm(transaction_type)
    if inc_tx is not None and cand_tx == inc_tx:
        return True, True
    return False, False


def _matches_pre_parse_deferred_candidate(
    candidate: InboundRouteCandidate,
    *,
    trading_partner_id: str | None,
    partner_account_id: str | None,
    isa_sender: str | None,
    isa_receiver: str | None,
    gs_sender: str | None,
    gs_receiver: str | None,
    transaction_type: str | None,
) -> bool:
    """Check whether an active route requires post-parse evaluation (content rule or missing GS)."""
    if not candidate.active:
        return False
    if trading_partner_id is None or candidate.trading_partner_id != trading_partner_id:
        return False

    if partner_account_id is not None and candidate.partner_account_id not in (
        partner_account_id,
        None,
    ):
        return False

    isa_constrained = candidate.isa_sender_id is not None or candidate.isa_receiver_id is not None
    if isa_constrained and not _matches_isa(
        candidate, isa_sender=isa_sender, isa_receiver=isa_receiver
    ):
        return False

    if not _matches_gs(
        candidate,
        gs_sender=gs_sender,
        gs_receiver=gs_receiver,
        allow_missing_incoming=True,
    ):
        return False

    tx_matched, _ = _matches_transaction_type(candidate, transaction_type)
    if not tx_matched and _norm(transaction_type) is not None:
        return False

    needs_content_eval = candidate.content_match_rule is not None
    needs_gs_eval = _has_gs_constraint(candidate) and (
        (_norm(candidate.gs_sender_id) is not None and _norm(gs_sender) is None)
        or (_norm(candidate.gs_receiver_id) is not None and _norm(gs_receiver) is None)
    )
    return needs_content_eval or needs_gs_eval


def _score_partner_tier(
    *,
    has_content_rule: bool,
    has_explicit_headers: bool,
    tx_exact: bool,
) -> int:
    if has_content_rule:
        if has_explicit_headers:
            return 1 if tx_exact else 2
        return 3 if tx_exact else 4
    if has_explicit_headers:
        return 5 if tx_exact else 6
    return 7 if tx_exact else 8


def _account_tier_offset(
    candidate: InboundRouteCandidate, partner_account_id: str | None
) -> int | None:
    if partner_account_id is None:
        return 0
    if candidate.partner_account_id == partner_account_id:
        return 0
    if candidate.partner_account_id is None:
        return 20
    return None


def _content_rule_passes(
    candidate: InboundRouteCandidate,
    *,
    partner_account_id: str | None,
    transaction_type: str | None,
    payload: JsonValue,
) -> bool:
    if candidate.content_match_rule is None:
        return True
    if payload is None:
        return partner_account_id is not None
    return matches_content_rule(
        candidate.content_match_rule,
        transaction_type=transaction_type,
        payload=payload,
    )


def _classify_tier(
    candidate: InboundRouteCandidate,
    *,
    trading_partner_id: str | None,
    partner_account_id: str | None,
    isa_sender: str | None,
    isa_receiver: str | None,
    gs_sender: str | None,
    gs_receiver: str | None,
    transaction_type: str | None,
    payload: JsonValue,
) -> tuple[int, int] | None:
    """Return deterministic (major_tier, header_rank) where lower is more specific (Tiers 1-8), or None."""
    if trading_partner_id is None or candidate.trading_partner_id != trading_partner_id:
        return None

    account_offset = _account_tier_offset(candidate, partner_account_id)
    if account_offset is None:
        return None

    header_rank = _header_specificity(
        candidate,
        isa_sender=isa_sender,
        isa_receiver=isa_receiver,
        gs_sender=gs_sender,
        gs_receiver=gs_receiver,
    )
    if header_rank is None:
        return None

    tx_matched, tx_exact = _matches_transaction_type(candidate, transaction_type)
    if not tx_matched:
        return None

    if not _content_rule_passes(
        candidate,
        partner_account_id=partner_account_id,
        transaction_type=transaction_type,
        payload=payload,
    ):
        return None

    base_tier = _score_partner_tier(
        has_content_rule=candidate.content_match_rule is not None,
        has_explicit_headers=header_rank < 3,
        tx_exact=tx_exact,
    )
    return (base_tier + account_offset, header_rank)


def resolve_inbound_route_candidates(
    candidates: Sequence[InboundRouteCandidate],
    *,
    trading_partner_id: str | None = None,
    partner_account_id: str | None = None,
    isa_sender: str | None = None,
    isa_receiver: str | None = None,
    gs_sender: str | None = None,
    gs_receiver: str | None = None,
    transaction_type: str | None = None,
    payload: JsonValue = None,
) -> InboundRouteResolution:
    """Deterministically resolve the highest-specificity InboundRoute (and its Account) within a tenant."""
    # Pre-parse ingestion (payload is None, account not yet resolved):
    # if any active header-compatible route uses a content_match_rule (or requires GS not yet extracted),
    # defer exact route selection to post-parse Orchestrator classification so content rules always win.
    if payload is None and partner_account_id is None:
        deferred = [
            c
            for c in candidates
            if _matches_pre_parse_deferred_candidate(
                c,
                trading_partner_id=trading_partner_id,
                partner_account_id=partner_account_id,
                isa_sender=isa_sender,
                isa_receiver=isa_receiver,
                gs_sender=gs_sender,
                gs_receiver=gs_receiver,
                transaction_type=transaction_type,
            )
        ]
        if deferred:
            return InboundRouteResolution(
                status=InboundRouteResolutionStatus.DEFERRED_TO_CONTENT_RULE,
                matched_route_ids=tuple(sorted(c.route_id for c in deferred)),
            )

    active_by_rank: dict[tuple[int, int], list[InboundRouteCandidate]] = {}
    inactive_matches: list[InboundRouteCandidate] = []

    for candidate in candidates:
        rank = _classify_tier(
            candidate,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender=isa_sender,
            isa_receiver=isa_receiver,
            gs_sender=gs_sender,
            gs_receiver=gs_receiver,
            transaction_type=transaction_type,
            payload=payload,
        )
        if rank is None:
            continue
        if candidate.active:
            active_by_rank.setdefault(rank, []).append(candidate)
        else:
            inactive_matches.append(candidate)

    for rank in sorted(active_by_rank):
        tier_routes = active_by_rank[rank]
        if len(tier_routes) == 1:
            winner = tier_routes[0]
            return InboundRouteResolution(
                status=InboundRouteResolutionStatus.ACTIVE,
                route_id=winner.route_id,
                partner_account_id=winner.partner_account_id,
                matched_tier=rank[0],
                matched_route_ids=(winner.route_id,),
            )
        return InboundRouteResolution(
            status=InboundRouteResolutionStatus.AMBIGUOUS,
            matched_tier=rank[0],
            matched_route_ids=tuple(sorted(r.route_id for r in tier_routes)),
        )

    if inactive_matches:
        return InboundRouteResolution(
            status=InboundRouteResolutionStatus.INACTIVE,
            inactive_route_ids=tuple(sorted(r.route_id for r in inactive_matches)),
            inactive_route_names=tuple(
                sorted(r.name.strip() for r in inactive_matches if r.name and r.name.strip())
            ),
        )

    return InboundRouteResolution(status=InboundRouteResolutionStatus.NOT_FOUND)
