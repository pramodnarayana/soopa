from datetime import UTC, datetime

import pytest

from edi.adapters.outbound.database.control_plane.inbound_route_repository import (
    SqlAlchemyInboundRouteRepository,
)
from edi.adapters.outbound.database.models.control_plane import InboundRoute
from edi.domain.enums import FunctionalAckMode


def test_domain_mapping_uses_defaults_for_presentation_only_fields() -> None:
    timestamp = datetime.now(UTC)
    record = InboundRoute(
        id="route-1",
        tenant_id="tenant-1",
        name="Primary inbound route",
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        active=True,
        created_at=timestamp,
        updated_at=timestamp,
        trading_partner_id="partner-1",
        gs_sender_id=None,
        gs_receiver_id=None,
        transaction_type="850",
        processing_mode="TRANSFORM",
        webhook_id="webhook-1",
        as2_connection_id=None,
        sftp_connection_id=None,
        connection_type="API",
    )

    route = SqlAlchemyInboundRouteRepository._to_domain_model(record)

    assert route.direction == "INBOUND"
    assert route.destination_name is None
    assert route.webhook_id == "webhook-1"
    assert route.functional_ack_mode is None

    overridden = SqlAlchemyInboundRouteRepository._to_domain_model(
        InboundRoute(
            id="route-2",
            tenant_id="tenant-1",
            name="Override ack route",
            isa_sender_id="SENDER1",
            isa_receiver_id="RECEIVER1",
            active=True,
            created_at=timestamp,
            updated_at=timestamp,
            trading_partner_id="partner-1",
            transaction_type="850",
            processing_mode="TRANSFORM",
            webhook_id="webhook-1",
            connection_type="WEBHOOK",
            functional_ack_mode="ALWAYS",
        )
    )
    assert overridden.functional_ack_mode == FunctionalAckMode.ALWAYS


def test_domain_mapping_fails_closed_on_corrupt_content_match_rule() -> None:
    timestamp = datetime.now(UTC)
    record = InboundRoute(
        id="route-corrupt",
        tenant_id="tenant-1",
        name="Corrupt rule route",
        isa_sender_id="SENDER1",
        isa_receiver_id="RECEIVER1",
        active=True,
        created_at=timestamp,
        updated_at=timestamp,
        trading_partner_id="partner-1",
        transaction_type="204",
        content_match_rule={"rule_type": "UNSUPPORTED_TYPE"},
        processing_mode="TRANSFORM",
        webhook_id="webhook-1",
        connection_type="WEBHOOK",
    )

    with pytest.raises(ValueError, match="Corrupt content_match_rule"):
        SqlAlchemyInboundRouteRepository._to_domain_model(record)
