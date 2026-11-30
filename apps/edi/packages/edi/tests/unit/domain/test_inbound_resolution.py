"""Pure Domain Unit Tests for Unified InboundRoute & Account Resolution."""

from __future__ import annotations

from edi.domain.routing.content_match_rule import JsonPathRule, SegmentQualifierRule
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)


def _cand(
    route_id: str,
    *,
    active: bool = True,
    trading_partner_id: str = "tp_1",
    partner_account_id: str | None = None,
    isa_sender_id: str | None = None,
    isa_receiver_id: str | None = None,
    gs_sender_id: str | None = None,
    gs_receiver_id: str | None = None,
    transaction_type: str | None = "*",
    content_match_rule: SegmentQualifierRule | JsonPathRule | None = None,
) -> InboundRouteCandidate:
    return InboundRouteCandidate(
        route_id=route_id,
        tenant_id="ten_1",
        name=route_id,
        active=active,
        trading_partner_id=trading_partner_id,
        partner_account_id=partner_account_id,
        isa_sender_id=isa_sender_id,
        isa_receiver_id=isa_receiver_id,
        gs_sender_id=gs_sender_id,
        gs_receiver_id=gs_receiver_id,
        transaction_type=transaction_type,
        content_match_rule=content_match_rule,
    )


def test_content_rule_with_headers_resolves_account_over_catchall() -> None:
    l11_bb = SegmentQualifierRule(
        transaction_type="204",
        segment="L11",
        qualifier_element="L1102",
        qualifier_value="CR",
        value_element="L1101",
        equals="BLUEBUFFALO",
    )
    l11_mf = SegmentQualifierRule(
        transaction_type="204",
        segment="L11",
        qualifier_element="L1102",
        qualifier_value="CR",
        value_element="L1101",
        equals="MORGAN",
    )
    candidates = [
        _cand("r_catchall", trading_partner_id="tp_openas2", transaction_type="*"),
        _cand(
            "r_bb",
            trading_partner_id="tp_openas2",
            partner_account_id="edi_acct_bb",
            isa_sender_id="OPENAS2EDI",
            isa_receiver_id="GLTP",
            gs_sender_id="OPENAS2EDI",
            gs_receiver_id="GLTP",
            transaction_type="204",
            content_match_rule=l11_bb,
        ),
        _cand(
            "r_mf",
            trading_partner_id="tp_openas2",
            partner_account_id="edi_acct_mf",
            isa_sender_id="OPENAS2EDI",
            isa_receiver_id="GLTP",
            gs_sender_id="OPENAS2EDI",
            gs_receiver_id="GLTP",
            transaction_type="204",
            content_match_rule=l11_mf,
        ),
    ]

    # Pre-parse (payload=None): defers cleanly to content rule evaluation
    pre = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_openas2",
        isa_sender="OPENAS2EDI",
        isa_receiver="GLTP",
        gs_sender="OPENAS2EDI",
        gs_receiver="GLTP",
        transaction_type="204",
    )
    assert pre.status == InboundRouteResolutionStatus.DEFERRED_TO_CONTENT_RULE
    assert set(pre.matched_route_ids) == {"r_bb", "r_mf"}

    # Post-parse with Blue Buffalo L11 segment -> resolves r_bb + edi_acct_bb
    post = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_openas2",
        isa_sender="OPENAS2EDI",
        isa_receiver="GLTP",
        gs_sender="OPENAS2EDI",
        gs_receiver="GLTP",
        transaction_type="204",
        payload={"L11": [{"L1101": "BLUEBUFFALO", "L1102": "CR"}]},
    )
    assert post.status == InboundRouteResolutionStatus.ACTIVE
    assert post.route_id == "r_bb"
    assert post.partner_account_id == "edi_acct_bb"


def test_explicit_inbound_gs_sender_differentiates_accounts() -> None:
    candidates = [
        _cand(
            "r_saia",
            trading_partner_id="tp_1",
            partner_account_id="edi_acct_saia",
            isa_sender_id="SAIA_IN",
            isa_receiver_id="GLTP",
            gs_sender_id="SAIA_GS_204",
            gs_receiver_id="GLTP",
            transaction_type="204",
        ),
        _cand(
            "r_other_gs",
            trading_partner_id="tp_1",
            partner_account_id="edi_acct_other",
            isa_sender_id="SAIA_IN",
            isa_receiver_id="GLTP",
            gs_sender_id="OTHER_GS",
            gs_receiver_id="GLTP",
            transaction_type="204",
        ),
    ]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_1",
        isa_sender="saia_in ",
        isa_receiver=" GLTP",
        gs_sender="SAIA_GS_204",
        gs_receiver="GLTP",
        transaction_type="204",
    )
    assert res.status == InboundRouteResolutionStatus.ACTIVE
    assert res.route_id == "r_saia"
    assert res.partner_account_id == "edi_acct_saia"


def test_exact_partner_isa_txn_wins_over_lower_tiers() -> None:
    candidates = [
        _cand("r_wildcard", trading_partner_id="tp_1", transaction_type="*"),
        _cand("r_partner_txn", trading_partner_id="tp_1", transaction_type="850"),
        _cand(
            "r_exact",
            trading_partner_id="tp_1",
            isa_sender_id="WMT",
            isa_receiver_id="ME",
            transaction_type="850",
        ),
    ]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_1",
        isa_sender="WMT",
        isa_receiver="ME",
        transaction_type="850",
    )
    assert res.status == InboundRouteResolutionStatus.ACTIVE
    assert res.route_id == "r_exact"


def test_partner_txn_wins_without_isa_configured() -> None:
    candidates = [
        _cand("r_partner_wild", trading_partner_id="tp_1", transaction_type="*"),
        _cand("r_partner_850", trading_partner_id="tp_1", transaction_type="850"),
    ]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_1",
        isa_sender="ANY_ISA",
        isa_receiver="ANY_RECV",
        transaction_type="850",
    )
    assert res.status == InboundRouteResolutionStatus.ACTIVE
    assert res.route_id == "r_partner_850"


def test_partner_wildcard_matches_any_transaction() -> None:
    candidates = [_cand("r_partner_wild", trading_partner_id="tp_1", transaction_type="*")]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_1",
        isa_sender="WMT",
        isa_receiver="ME",
        transaction_type="204",
    )
    assert res.status == InboundRouteResolutionStatus.ACTIVE
    assert res.route_id == "r_partner_wild"


def test_route_does_not_match_different_trading_partner_even_with_matching_isa() -> None:
    candidates = [
        _cand(
            "r_partner_a_850",
            trading_partner_id="tp_a",
            isa_sender_id="WMT",
            isa_receiver_id="ME",
            transaction_type="850",
        )
    ]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_b",
        isa_sender="WMT",
        isa_receiver="ME",
        transaction_type="850",
    )
    assert res.status == InboundRouteResolutionStatus.NOT_FOUND


def test_ambiguous_same_tier_routes_return_ambiguous() -> None:
    candidates = [
        _cand("r_1", trading_partner_id="tp_1", transaction_type="850"),
        _cand("r_2", trading_partner_id="tp_1", transaction_type="850"),
    ]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_1",
        transaction_type="850",
    )
    assert res.status == InboundRouteResolutionStatus.AMBIGUOUS
    assert set(res.matched_route_ids) == {"r_1", "r_2"}


def test_inactive_route_returns_inactive_status() -> None:
    candidates = [_cand("r_off", active=False, trading_partner_id="tp_1", transaction_type="*")]
    res = resolve_inbound_route_candidates(
        candidates,
        trading_partner_id="tp_1",
        transaction_type="850",
    )
    assert res.status == InboundRouteResolutionStatus.INACTIVE
    assert res.inactive_route_ids == ("r_off",)
