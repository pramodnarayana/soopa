import pytest

from edi.testing.fakes.pipeline_fakes import FakeOutboxPublisher

"""
Unit tests for DeliveryUseCase — inbound webhook and outbound SFTP delivery paths.
All test doubles are imported from fakes.py (DRY). No fake library used.
"""

import contextlib

from edi.application.use_cases.pipeline.delivery_router_use_case import (
    DeliveryRouterUseCase,
)
from edi.application.use_cases.pipeline.delivery_use_case import DeliveryUseCase
from edi.domain.exceptions import RouteNotFoundError, TradingPartnerInactiveError
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.routing.enums import EdiConnectionType, EdiDirection
from edi.domain.transaction.enums import MessageStatus
from edi.testing.fakes.pipeline_fakes import (
    FakeDataPlaneUnitOfWork,
    FakeHttpDeliveryAdapter,
    FakeSftpDeliveryAdapter,
    FakeVault,
)

pytestmark = pytest.mark.asyncio


def make_use_case(
    uow: FakeDataPlaneUnitOfWork | None = None,
) -> DeliveryUseCase:
    _u = uow or FakeDataPlaneUnitOfWork()

    @contextlib.asynccontextmanager
    async def uow_factory():
        yield _u

    def router_factory() -> DeliveryRouterUseCase:
        return DeliveryRouterUseCase(uow_factory, publisher=FakeOutboxPublisher())

    return DeliveryUseCase(
        router_factory=router_factory,
    )


def _seed_partner(
    uow: FakeDataPlaneUnitOfWork,
    partner_id: str,
    *,
    status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE,
) -> None:
    uow.repository.trading_partners[partner_id] = {
        "id": partner_id,
        "tenant_id": "1",
        "name": f"Partner {partner_id}",
        "status": status.value,
    }


async def test_delivery_service_inbound_webhook() -> None:
    # ── Arrange ────────────────────────────────────────────────────────────────
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-1")
    _http_adapter = FakeHttpDeliveryAdapter()

    trace_id = "trace-456"
    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "direction": EdiDirection.INBOUND,
        "trading_partner_id": "tp-1",
        "sender_id": "SENDER1",
        "receiver_id": "RECV1",
        "transaction_type": "850",
        "edi_data": "FAKE*EDI*DATA~",
        "status": MessageStatus.PENDING_DELIVERY,
    }
    uow.api_gateway_receipts.api_gateway[trace_id] = {
        "trace_id": trace_id,
        "payload": {"metadata": {"foo": "bar"}, "transactions": [{"hello": "world"}]},
        "status": MessageStatus.PENDING_DELIVERY,
    }
    uow.repository.routes.append(
        {
            "tenant_id": "1",
            "route_id": "r1",
            "trading_partner_id": "tp-1",
            "direction": EdiDirection.INBOUND,
            "isa_sender_id": "SENDER1",
            "isa_receiver_id": "RECV1",
            "transaction_type": "850",
            "webhook_id": "wp1",
            "connection_type": EdiConnectionType.WEBHOOK,
        }
    )
    uow.repository.webhooks["wp1"] = {
        "id": "wp1",
        "name": "Test Webhook",
        "url": "https://webhook.example.com/edi",
        "active": True,
        "auth_header_vault_ref": None,
    }

    # ── Act ────────────────────────────────────────────────────────────────────
    use_case = make_use_case(uow=uow)
    await use_case.execute(trace_id, idempotency_key="test-key")

    # ── Assert ─────────────────────────────────────────────────────────────────
    assert len(uow.outbox.events) == 1
    event = uow.outbox.events[0]
    assert event["event_type"] == "EXECUTE_DELIVERY_COMMAND"
    assert event["payload"]["partner_id"] == "wp1"


async def test_delivery_service_outbound_sftp() -> None:
    # ── Arrange ────────────────────────────────────────────────────────────────
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-sftp1")
    _sftp_adapter = FakeSftpDeliveryAdapter()
    _vault = FakeVault({"fake_password": "fake_private_key_data"})

    trace_id = "trace-sftp"
    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "direction": EdiDirection.OUTBOUND,
        "sender_id": "SENDER1",
        "receiver_id": "RECV1",
        "trading_partner_id": "tp-sftp1",
        "transaction_type": "855",
        "edi_data": "FAKE*EDI*DATA~",
        "status": MessageStatus.PENDING_DELIVERY,
    }
    uow.repository.routes.append(
        {
            "tenant_id": "1",
            "id": "r2",
            "direction": EdiDirection.OUTBOUND,
            "trading_partner_id": "tp-sftp1",
            "sftp_connection_id": "sftp1",
            "connection_type": EdiConnectionType.SFTP,
        }
    )
    uow.repository.sftp_connections["sftp1"] = {
        "id": "sftp1",
        "tenant_id": "1",
        "trading_partner_id": "tp-sftp1",
        "name": "sftp1",
        "host": "sftp.example.com",
        "port": 22,
        "username": "user",
        "inbound_remote_path": None,
        "outbound_remote_path": "/out",
        "host_key": None,
        "password": None,
        "credentials_vault_ref": "fake_password",
        "active": True,
    }

    # ── Act ────────────────────────────────────────────────────────────────────
    # ── Act ────────────────────────────────────────────────────────────────────
    use_case = make_use_case(uow=uow)
    await use_case.execute(trace_id, idempotency_key="test-key")

    # ── Assert ─────────────────────────────────────────────────────────────────
    # ── Assert ─────────────────────────────────────────────────────────────────
    assert len(uow.outbox.events) == 1
    event = uow.outbox.events[0]
    assert event["event_type"] == "EXECUTE_DELIVERY_COMMAND"
    assert event["payload"]["partner_id"] == "sftp1"


async def test_delivery_service_no_route_raises() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-1")
    trace_id = "trace-err"
    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "direction": EdiDirection.INBOUND,
        "trading_partner_id": "tp-1",
        "sender_id": "SENDER1",
        "receiver_id": "RECV1",
        "transaction_type": "850",
        "status": MessageStatus.PENDING_DELIVERY,
    }

    use_case = make_use_case(uow=uow)
    with pytest.raises(RouteNotFoundError, match="No route found for"):
        await use_case.execute(trace_id, idempotency_key="test-key")


async def test_delivery_service_outbound_missing_route_raises_route_not_found() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-missing")
    trace_id = "trace-out-err"
    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "direction": EdiDirection.OUTBOUND,
        "trading_partner_id": "tp-missing",
        "transaction_type": "856",
        "status": MessageStatus.PENDING_DELIVERY,
    }

    use_case = make_use_case(uow=uow)
    with pytest.raises(RouteNotFoundError, match="No route found for"):
        await use_case.execute(trace_id, idempotency_key="test-key")


async def test_delivery_service_rejects_inactive_trading_partner() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-paused", status=TradingPartnerStatus.INACTIVE)
    trace_id = "trace-paused"
    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "direction": EdiDirection.OUTBOUND,
        "trading_partner_id": "tp-paused",
        "transaction_type": "856",
        "status": MessageStatus.PENDING_DELIVERY,
    }
    uow.repository.routes.append(
        {
            "tenant_id": "1",
            "id": "r-paused",
            "direction": EdiDirection.OUTBOUND,
            "trading_partner_id": "tp-paused",
            "sftp_connection_id": "sftp1",
            "connection_type": EdiConnectionType.SFTP,
        }
    )

    use_case = make_use_case(uow=uow)
    with pytest.raises(TradingPartnerInactiveError):
        await use_case.execute(trace_id, idempotency_key="test-key-paused")
