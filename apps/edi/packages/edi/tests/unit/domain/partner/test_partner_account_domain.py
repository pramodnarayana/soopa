"""Pure domain unit tests for PartnerAccount, ContentMatchRule, InboundRoute, and OutboundRoute."""

from __future__ import annotations

from datetime import UTC, datetime

from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.enums import PartnerAccountStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.routing.content_match_rule import (
    JsonPathRule,
    SegmentQualifierRule,
    matches_content_rule,
    parse_content_match_rule,
)
from edi.domain.routing.enums import EdiDirection, ProcessingMode
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute, select_outbound_route

TENANT_ID = "ten_1"
PARTNER_ID = "edi_tp_openas2"


def test_partner_account_create_pure_identity_succeeds() -> None:
    res = PartnerAccount.create(
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="bluebuffalo",
        name="Blue Buffalo",
    )
    assert res.is_ok
    acct = res.unwrap()
    assert acct.id.startswith("edi_acct_")
    assert acct.account_id == "bluebuffalo"
    assert acct.name == "Blue Buffalo"
    assert acct.status == PartnerAccountStatus.ACTIVE
    assert len(acct.domain_events) == 1


def test_partner_account_rejects_empty_account_id() -> None:
    res = PartnerAccount.create(
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="   ",
        name="Blue Buffalo",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED


def test_content_match_rule_rejects_jsonpath_without_dollar_prefix() -> None:
    res = parse_content_match_rule(
        {"rule_type": "JSONPATH", "path": "L11.L1101", "equals": "BLUEBUFFALO"}
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CONTENT_MATCH_RULE


def test_inbound_route_rejects_partner_account_without_trading_partner() -> None:
    res = InboundRoute.create(
        tenant_id=TENANT_ID,
        trading_partner_id="",
        name="Orphan Account Route",
        isa_sender_id="OPENAS2EDI",
        isa_receiver_id="GLTP",
        partner_account_id="edi_acct_blue",
        webhook_id="wh_1",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_MATCHING_CRITERIA


def test_inbound_route_rejects_passthrough_with_content_match_rule() -> None:
    res = InboundRoute.create(
        tenant_id=TENANT_ID,
        name="Invalid Passthrough",
        trading_partner_id=PARTNER_ID,
        partner_account_id="edi_acct_blue",
        processing_mode=ProcessingMode.PASSTHROUGH,
        content_match_rule=SegmentQualifierRule(
            segment="L11",
            qualifier_element="L1102",
            qualifier_value="CR",
            value_element="L1101",
            equals="BLUEBUFFALO",
        ),
        as2_connection_id="as2_1",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CONTENT_MATCH_RULE


def test_content_match_rule_matches_l11_segment_qualifier() -> None:
    rule = SegmentQualifierRule(
        transaction_type="204",
        segment="L11",
        qualifier_element="L1102",
        qualifier_value="CR",
        value_element="L1101",
        equals="BLUEBUFFALO",
    )
    parsed_204_ast = {
        "ST": {"ST01": "204", "ST02": "0001"},
        "B2": {"B204": "SHIP-9988"},
        "L11": [
            {"L1101": "BOL-1234", "L1102": "BM"},
            {"L1101": "BLUEBUFFALO", "L1102": "CR"},
        ],
    }
    assert matches_content_rule(rule, transaction_type="204", payload=parsed_204_ast)
    assert not matches_content_rule(rule, transaction_type="990", payload=parsed_204_ast)


def test_content_match_rule_matches_jsonpath() -> None:
    rule = JsonPathRule(path="$.N1.N104", equals="WEST-01")
    assert matches_content_rule(
        rule,
        transaction_type="850",
        payload={"N1": {"N101": "BT", "N104": "WEST-01"}},
    )


def test_inbound_resolution_prefers_account_specific_route_when_account_known() -> None:
    shared_route = InboundRouteCandidate(
        route_id="rt_shared",
        tenant_id=TENANT_ID,
        name="Shared Webhook",
        active=True,
        trading_partner_id=PARTNER_ID,
        partner_account_id=None,
        transaction_type="*",
    )
    account_route = InboundRouteCandidate(
        route_id="rt_blue",
        tenant_id=TENANT_ID,
        name="Blue Buffalo Webhook",
        active=True,
        trading_partner_id=PARTNER_ID,
        partner_account_id="edi_acct_blue",
        transaction_type="204",
    )

    res_blue = resolve_inbound_route_candidates(
        [shared_route, account_route],
        trading_partner_id=PARTNER_ID,
        partner_account_id="edi_acct_blue",
        transaction_type="204",
    )
    assert res_blue.status == InboundRouteResolutionStatus.ACTIVE
    assert res_blue.route_id == "rt_blue"

    res_morgan = resolve_inbound_route_candidates(
        [shared_route, account_route],
        trading_partner_id=PARTNER_ID,
        partner_account_id="edi_acct_morgan",
        transaction_type="204",
    )
    assert res_morgan.status == InboundRouteResolutionStatus.ACTIVE
    assert res_morgan.route_id == "rt_shared"


def test_inbound_resolution_defers_to_content_rule_pre_parse() -> None:
    blue_route = InboundRouteCandidate(
        route_id="rt_blue",
        tenant_id=TENANT_ID,
        name="Blue Buffalo 204",
        active=True,
        trading_partner_id=PARTNER_ID,
        partner_account_id="edi_acct_blue",
        isa_sender_id="OPENAS2EDI",
        isa_receiver_id="GLTP",
        transaction_type="204",
        content_match_rule=SegmentQualifierRule(
            transaction_type="204",
            segment="L11",
            qualifier_element="L1102",
            qualifier_value="CR",
            value_element="L1101",
            equals="BLUEBUFFALO",
        ),
    )
    morgan_route = InboundRouteCandidate(
        route_id="rt_morgan",
        tenant_id=TENANT_ID,
        name="Morgan Foods 204",
        active=True,
        trading_partner_id=PARTNER_ID,
        partner_account_id="edi_acct_morgan",
        isa_sender_id="OPENAS2EDI",
        isa_receiver_id="GLTP",
        transaction_type="204",
        content_match_rule=SegmentQualifierRule(
            transaction_type="204",
            segment="L11",
            qualifier_element="L1102",
            qualifier_value="CR",
            value_element="L1101",
            equals="MORGAN",
        ),
    )

    pre_parse = resolve_inbound_route_candidates(
        [blue_route, morgan_route],
        trading_partner_id=PARTNER_ID,
        isa_sender="OPENAS2EDI",
        isa_receiver="GLTP",
        transaction_type="204",
    )
    assert pre_parse.status == InboundRouteResolutionStatus.DEFERRED_TO_CONTENT_RULE
    assert pre_parse.matched_route_ids == ("rt_blue", "rt_morgan")


def test_select_outbound_route_enforces_four_tier_precedence() -> None:
    now = datetime.now(UTC)

    def _route(rid: str, acct: str | None, tx: str) -> OutboundRoute:
        return OutboundRoute(
            id=rid,
            tenant_id=TENANT_ID,
            trading_partner_id=PARTNER_ID,
            partner_account_id=acct,
            name=rid,
            transaction_type=tx,
            active=True,
            created_at=now,
            updated_at=now,
            direction=EdiDirection.OUTBOUND,
            as2_connection_id="as2_1",
        )

    r_shared_star = _route("r_shared_star", None, "*")
    r_shared_204 = _route("r_shared_204", None, "204")
    r_acct_star = _route("r_acct_star", "edi_acct_bb", "*")
    r_acct_204 = _route("r_acct_204", "edi_acct_bb", "204")

    assert (
        select_outbound_route(
            [r_shared_star, r_shared_204, r_acct_star, r_acct_204],
            transaction_type="204",
            partner_account_id="edi_acct_bb",
        )
        is r_acct_204
    )
    assert (
        select_outbound_route(
            [r_shared_star, r_shared_204, r_acct_star],
            transaction_type="204",
            partner_account_id="edi_acct_bb",
        )
        is r_acct_star
    )
    assert (
        select_outbound_route(
            [r_shared_star, r_shared_204],
            transaction_type="204",
            partner_account_id="edi_acct_bb",
        )
        is r_shared_204
    )
    assert (
        select_outbound_route(
            [r_shared_star],
            transaction_type="214",
            partner_account_id="edi_acct_bb",
        )
        is r_shared_star
    )
