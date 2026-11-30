"""Unit tests for RoutingResolutionUseCase against V1 single-aggregate repositories."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from seedwork.domain.types import JsonDict

from edi.application.responses import EdiJsonDTO, EdiMessageDTO
from edi.application.use_cases.routing_resolution_use_case import (
    ResolvedRoutingContextDTO,
    ResolveRoutingContextQuery,
    RoutingResolutionUseCase,
)
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.enums import ConnectionType
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.routing.webhook import Webhook
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork

TENANT_ID = "tenant-001"


def _make_edi_json(
    trace_id: str = "trace-001",
    direction: str = "OUTBOUND",
    trading_partner_id: str | None = "tp-001",
    transaction_type: str | None = "850",
    business_metadata: JsonDict | None = None,
) -> EdiJsonDTO:
    now = datetime.now(UTC)
    return EdiJsonDTO(
        id="json-001",
        trace_id=trace_id,
        direction=direction,
        trading_partner_id=trading_partner_id,
        transaction_type=transaction_type,
        business_metadata=business_metadata,
        created_at=now,
        updated_at=now,
    )


def _make_edi_message(
    trace_id: str = "trace-001",
    direction: str = "OUTBOUND",
    trading_partner_id: str | None = "tp-001",
    connection_type: str | None = "AS2",
) -> EdiMessageDTO:
    now = datetime.now(UTC)
    return EdiMessageDTO(
        id="msg-001",
        trace_id=trace_id,
        direction=direction,
        trading_partner_id=trading_partner_id,
        connection_type=connection_type,
        created_at=now,
        updated_at=now,
    )


def _seed_trading_partner(uow: FakeControlPlaneUnitOfWork, *, partner_id: str, name: str) -> None:
    now = datetime.now(UTC)
    uow.trading_partners.partners[partner_id] = TradingPartner(
        id=partner_id,
        tenant_id=TENANT_ID,
        name=name,
        created_at=now,
        updated_at=now,
    )


def _seed_sftp_connection(
    uow: FakeControlPlaneUnitOfWork, *, connection_id: str, partner_id: str, name: str
) -> None:
    now = datetime.now(UTC)
    uow.sftp_connections.connections[connection_id] = SftpConnection(
        id=connection_id,
        tenant_id=TENANT_ID,
        trading_partner_id=partner_id,
        name=name,
        host="sftp.example.com",
        port=22,
        username="edi",
        active=True,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_outbound_replay_resolves_via_metadata_partner_id() -> None:
    uow = FakeControlPlaneUnitOfWork()
    now = datetime.now(UTC)
    _seed_trading_partner(uow, partner_id="tp-001", name="Acme Corp")
    uow.outbound_routes.outbound_routes["route-1"] = OutboundRoute(
        id="route-1",
        tenant_id=TENANT_ID,
        trading_partner_id="tp-001",
        name="Acme Outbound",
        active=True,
        as2_connection_id="as2c-001",
        created_at=now,
        updated_at=now,
    )

    use_case = RoutingResolutionUseCase(uow)
    edi_json = _make_edi_json(
        direction="OUTBOUND",
        business_metadata={"_routing": {"trading_partner_id": "tp-001"}},
    )
    result = await use_case.execute(
        ResolveRoutingContextQuery(tenant_id=TENANT_ID, edi_message=None, edi_jsons=(edi_json,))
    )
    assert result == ResolvedRoutingContextDTO(
        trading_partner_id="tp-001",
        trading_partner_name="Acme Corp",
        connection_type=ConnectionType.AS2.value,
    )


@pytest.mark.asyncio
async def test_outbound_resolves_sftp_connection_enriches_message() -> None:
    uow = FakeControlPlaneUnitOfWork()
    now = datetime.now(UTC)
    _seed_trading_partner(uow, partner_id="tp-001", name="Partner A")
    uow.outbound_routes.outbound_routes["route-sftp"] = OutboundRoute(
        id="route-sftp",
        tenant_id=TENANT_ID,
        trading_partner_id="tp-001",
        name="Partner A Route",
        active=True,
        sftp_connection_id="sftpc-1",
        created_at=now,
        updated_at=now,
    )

    use_case = RoutingResolutionUseCase(uow)
    msg = _make_edi_message(trading_partner_id="tp-001", connection_type="UNKNOWN")
    result = await use_case.execute(
        ResolveRoutingContextQuery(tenant_id=TENANT_ID, edi_message=msg, edi_jsons=())
    )
    enriched = result.enrich_message(msg)
    assert result.trading_partner_name == "Partner A"
    assert result.connection_type == ConnectionType.SFTP.value
    assert enriched is not None
    assert enriched.connection_type == "SFTP"


@pytest.mark.asyncio
async def test_inbound_resolves_via_trading_partner_id() -> None:
    uow = FakeControlPlaneUnitOfWork()
    _seed_trading_partner(uow, partner_id="tp-wmt", name="Walmart")
    use_case = RoutingResolutionUseCase(uow)
    msg = _make_edi_message(direction="INBOUND", trading_partner_id="tp-wmt", connection_type="AS2")

    result = await use_case.execute(
        ResolveRoutingContextQuery(tenant_id=TENANT_ID, edi_message=msg, edi_jsons=())
    )
    assert result.trading_partner_name == "Walmart"
    assert result.connection_type == "AS2"


@pytest.mark.asyncio
async def test_inbound_resolves_via_sftp_route() -> None:
    uow = FakeControlPlaneUnitOfWork()
    now = datetime.now(UTC)
    _seed_sftp_connection(uow, connection_id="sftpc-in", partner_id="tp-1", name="SFTP Conn")
    uow.inbound_routes.inbound_routes["in-route-1"] = InboundRoute(
        id="in-route-1",
        tenant_id=TENANT_ID,
        trading_partner_id="tp-1",
        name="Inbound SFTP",
        isa_sender_id="SENDER-01",
        isa_receiver_id="RECEIVER-01",
        transaction_type="850",
        sftp_connection_id="sftpc-in",
        active=True,
        created_at=now,
        updated_at=now,
    )

    use_case = RoutingResolutionUseCase(uow)
    sftp_msg = EdiMessageDTO(
        id="msg-001",
        trace_id="trace-001",
        direction="INBOUND",
        connection_type="SFTP",
        trading_partner_id="tp-1",
        sender_id="SENDER-01",
        receiver_id="RECEIVER-01",
        created_at=now,
        updated_at=now,
    )
    sftp_res = await use_case.execute(
        ResolveRoutingContextQuery(
            tenant_id=TENANT_ID,
            edi_message=sftp_msg,
            edi_jsons=(
                _make_edi_json(
                    direction="INBOUND", trading_partner_id=None, transaction_type="850"
                ),
            ),
        )
    )
    assert sftp_res.trading_partner_name == "SFTP Conn"
    assert sftp_res.connection_type == "SFTP"


@pytest.mark.asyncio
async def test_inbound_resolves_via_webhook_route() -> None:
    uow = FakeControlPlaneUnitOfWork()
    now = datetime.now(UTC)
    uow.webhooks.webhooks["wh-1"] = Webhook(
        id="wh-1",
        tenant_id=TENANT_ID,
        name="ERP Hook",
        url="https://erp.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
    )
    uow.inbound_routes.inbound_routes["in-route-wh"] = InboundRoute(
        id="in-route-wh",
        tenant_id=TENANT_ID,
        trading_partner_id="tp-1",
        name="Inbound Webhook",
        isa_sender_id="SENDER-WH",
        isa_receiver_id="RECEIVER-WH",
        transaction_type="810",
        webhook_id="wh-1",
        active=True,
        created_at=now,
        updated_at=now,
    )

    use_case = RoutingResolutionUseCase(uow)
    wh_msg = EdiMessageDTO(
        id="msg-002",
        trace_id="trace-002",
        direction="INBOUND",
        connection_type="UNKNOWN",
        trading_partner_id="tp-1",
        sender_id="SENDER-WH",
        receiver_id="RECEIVER-WH",
        transaction_type="810",
        created_at=now,
        updated_at=now,
    )
    wh_res = await use_case.execute(
        ResolveRoutingContextQuery(tenant_id=TENANT_ID, edi_message=wh_msg, edi_jsons=())
    )
    assert wh_res.trading_partner_name == "https://erp.example.com/edi"
    assert wh_res.connection_type == "WEBHOOK"
