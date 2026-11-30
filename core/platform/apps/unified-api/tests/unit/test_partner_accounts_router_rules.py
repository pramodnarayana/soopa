"""Unit tests verifying HTTP <-> Domain InboundRoute ContentMatchRule discriminated-union translation."""

from __future__ import annotations

from edi.domain.routing.content_match_rule import JsonPathRule, SegmentQualifierRule

from unified_api.adapters.inbound.http.edi.dtos.inbound_routes import (
    CreateInboundRouteRequest,
    JsonPathRulePayload,
    SegmentQualifierRulePayload,
)
from unified_api.adapters.inbound.http.edi.routers.inbound_routes import (
    _payload_to_rule,
    _rule_to_payload,
)


def test_segment_qualifier_rule_roundtrip() -> None:
    req = CreateInboundRouteRequest.model_validate(
        {
            "name": "Blue Buffalo 204",
            "trading_partner_id": "tp_1",
            "partner_account_id": "edi_acct_bb",
            "isa_sender_id": "OPENAS2EDI",
            "isa_receiver_id": "GLTP",
            "transaction_type": "204",
            "webhook_id": "wh_1",
            "content_match_rule": {
                "rule_type": "SEGMENT_QUALIFIER",
                "transaction_type": "204",
                "segment": "l11",
                "qualifier_element": "l1102",
                "qualifier_value": "CR",
                "value_element": "l1101",
                "equals": "BLUEBUFFALO",
            },
        }
    )
    assert isinstance(req.content_match_rule, SegmentQualifierRulePayload)

    domain = _payload_to_rule(req.content_match_rule)
    assert isinstance(domain, SegmentQualifierRule)
    assert domain.segment == "L11"
    assert domain.qualifier_element == "L1102"
    assert domain.value_element == "L1101"

    back = _rule_to_payload(domain)
    assert isinstance(back, SegmentQualifierRulePayload)
    assert back.segment == "L11"


def test_jsonpath_rule_roundtrip() -> None:
    payload = JsonPathRulePayload(
        transaction_type="*",
        path=" $.N1.N104 ",
        equals=" WEST-01 ",
    )
    domain = _payload_to_rule(payload)
    assert isinstance(domain, JsonPathRule)
    assert domain.path == "$.N1.N104"
    assert domain.equals == "WEST-01"

    back = _rule_to_payload(domain)
    assert isinstance(back, JsonPathRulePayload)
    assert back.path == "$.N1.N104"
