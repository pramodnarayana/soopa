from datetime import UTC, datetime

import pytest
from seedwork import generate_id
from seedwork.domain.types import UNSET

from edi.application.use_cases.inbound_routes.create_inbound_route_use_case import (
    CreateInboundRouteCmd,
    CreateInboundRouteUseCase,
)
from edi.application.use_cases.inbound_routes.list_inbound_routes_use_case import (
    ListInboundRoutesUseCase,
)
from edi.application.use_cases.inbound_routes.update_inbound_route_use_case import (
    UpdateInboundRouteCmd,
    UpdateInboundRouteUseCase,
)
from edi.application.use_cases.outbound_routes import (
    CreateOutboundRouteUseCase,
    ListOutboundRoutesUseCase,
)
from edi.application.use_cases.outbound_routes.create_outbound_route_use_case import (
    CreateOutboundRouteCmd,
)
from edi.application.use_cases.sftp_connections.create_sftp_connection_use_case import (
    CreateSftpConnectionCmd,
    CreateSftpConnectionUseCase,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.enums import ProcessingMode
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.routing.webhook import Webhook
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork
from edi.testing.fakes.pipeline_fakes import FakeVault

pytestmark = pytest.mark.integration


@pytest.fixture
def global_repo() -> FakeControlPlaneUnitOfWork:
    return FakeControlPlaneUnitOfWork()


@pytest.fixture
def fake_uow(global_repo: FakeControlPlaneUnitOfWork) -> FakeControlPlaneUnitOfWork:
    return global_repo


@pytest.fixture
def sftp_connection_service(
    fake_uow: FakeControlPlaneUnitOfWork,
) -> CreateSftpConnectionUseCase:
    return CreateSftpConnectionUseCase(uow=fake_uow, secret_store=FakeVault())


@pytest.mark.asyncio
async def test_create_sftp_connection(
    sftp_connection_service: CreateSftpConnectionUseCase,
    global_repo: FakeControlPlaneUnitOfWork,
) -> None:
    partner = TradingPartner.create(
        tenant_id="1",
        name="Acme Logistics",
    ).unwrap()
    await global_repo.trading_partners.save(partner)

    cmd = CreateSftpConnectionCmd(
        trading_partner_id=partner.id,
        name="SFTP Connection",
        host="sftp.example.com",
        username="user",
        private_key_pem="-----BEGIN OPENSSH PRIVATE KEY-----\nfixture\n-----END OPENSSH PRIVATE KEY-----",
    )
    res = await sftp_connection_service.execute(tenant_id="1", cmd=cmd)
    assert res.is_ok
    conn = res.unwrap()

    assert conn.active is True
    assert conn.credentials_vault_ref is not None
    assert len(await global_repo.sftp_connections.list_connections("1")) == 1


@pytest.mark.asyncio
async def test_list_routes(
    fake_uow: FakeControlPlaneUnitOfWork,
    global_repo: FakeControlPlaneUnitOfWork,
) -> None:
    partner = TradingPartner.create(
        tenant_id="1",
        name="Walmart",
    ).unwrap()
    await global_repo.trading_partners.save(partner)

    as2_conn = As2Connection.create(
        tenant_id="1",
        trading_partner_id=partner.id,
        local_profile_id="lap_test1",
        name="Walmart AS2 Prod",
        remote_as2_id="WALMART_AS2",
        remote_url="https://as2.walmart.example.com/inbox",
        remote_signing_cert_pem="-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----",
    ).unwrap()
    await global_repo.as2_connections.save(as2_conn)

    now = datetime.now(UTC)
    route_in = InboundRoute(
        id=generate_id("id"),
        tenant_id="1",
        name="Test Route",
        isa_sender_id="S1",
        isa_receiver_id="R1",
        gs_sender_id="S1",
        gs_receiver_id="R1",
        transaction_type="850",
        trading_partner_id=partner.id,
        processing_mode=ProcessingMode.TRANSFORM,
        active=True,
        created_at=now,
        updated_at=now,
        as2_connection_id=as2_conn.id,
    )
    global_repo.inbound_routes.inbound_routes = {route_in.id: route_in}

    route_out = OutboundRoute(
        id=generate_id("id"),
        tenant_id="1",
        trading_partner_id=partner.id,
        name="Test Outbound Route",
        active=True,
        created_at=now,
        updated_at=now,
        as2_connection_id=as2_conn.id,
    )
    global_repo.outbound_routes.outbound_routes = {route_out.id: route_out}

    inbound_service = ListInboundRoutesUseCase(uow=fake_uow)
    outbound_use_case = ListOutboundRoutesUseCase(uow=fake_uow)

    inbound_routes = await inbound_service.list_inbound_routes("1")
    outbound_routes = await outbound_use_case.execute("1")

    assert len(inbound_routes) == 1
    assert len(outbound_routes) == 1

    inbound_res = inbound_routes[0]
    outbound_res = outbound_routes[0]

    assert inbound_res.destination_name == "Walmart AS2 Prod"
    assert outbound_res.destination_name == "Walmart AS2 Prod"


@pytest.mark.asyncio
async def test_create_inbound_route(
    fake_uow: FakeControlPlaneUnitOfWork,
    global_repo: FakeControlPlaneUnitOfWork,
) -> None:
    now = datetime.now(UTC)
    partner = TradingPartner.create(
        tenant_id="1",
        name="Inbound Partner",
    ).unwrap()
    await global_repo.trading_partners.save(partner)

    webhook = Webhook(
        id=generate_id("wh"),
        tenant_id="1",
        name="ERP Webhook",
        url="https://erp.example.com/edi",
        active=True,
        created_at=now,
        updated_at=now,
    )
    global_repo.webhooks.webhooks[webhook.id] = webhook

    service = CreateInboundRouteUseCase(uow=fake_uow)
    cmd = CreateInboundRouteCmd(
        trading_partner_id=partner.id,
        name="test route",
        isa_sender_id="sender",
        isa_receiver_id="receiver",
        transaction_type="850",
        webhook_id=webhook.id,
    )
    res = await service.create_inbound_route(tenant_id="1", cmd=cmd)
    assert res.is_ok
    route = res.unwrap()
    assert route.direction == "INBOUND"
    assert len(global_repo.inbound_routes.inbound_routes) == 1


@pytest.mark.asyncio
async def test_update_inbound_route(
    fake_uow: FakeControlPlaneUnitOfWork,
) -> None:
    service = UpdateInboundRouteUseCase(uow=fake_uow)

    cmd = UpdateInboundRouteCmd(
        name="updated name",
        trading_partner_id=UNSET,
        isa_sender_id="new sender",
    )
    route_id = generate_id("id")
    res = await service.update_inbound_route(tenant_id="1", route_id=route_id, cmd=cmd)
    assert res.is_err


@pytest.mark.asyncio
async def test_create_outbound_route(
    fake_uow: FakeControlPlaneUnitOfWork,
    global_repo: FakeControlPlaneUnitOfWork,
) -> None:
    partner = TradingPartner.create(
        tenant_id="1",
        name="Outbound Partner",
    ).unwrap()
    await global_repo.trading_partners.save(partner)

    as2_conn = As2Connection.create(
        tenant_id="1",
        trading_partner_id=partner.id,
        local_profile_id="lap_out_1",
        name="Outbound AS2",
        remote_as2_id="OUTBOUND_AS2",
        remote_url="https://as2.outbound.test/inbox",
    ).unwrap()
    await global_repo.as2_connections.save(as2_conn)

    use_case = CreateOutboundRouteUseCase(uow=fake_uow)
    cmd = CreateOutboundRouteCmd(
        trading_partner_id=partner.id,
        name="Outbound Route",
        as2_connection_id=as2_conn.id,
    )
    res = await use_case.execute(tenant_id="1", cmd=cmd)
    assert res.is_ok
    route = res.unwrap()

    assert route.direction == "OUTBOUND"
    assert len(global_repo.outbound_routes.outbound_routes) == 1
