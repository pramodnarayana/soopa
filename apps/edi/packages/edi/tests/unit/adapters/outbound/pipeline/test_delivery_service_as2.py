"""Unit tests for the Outbound AS2 delivery path via As2DeliveryStrategy."""

from __future__ import annotations

import contextlib

import pytest

from edi.adapters.outbound.pipeline.null_as2 import NullAS2DeliveryAdapter
from edi.application.use_cases.pipeline.delivery_router_use_case import DeliveryRouterUseCase
from edi.application.use_cases.pipeline.delivery_use_case import DeliveryUseCase
from edi.core.pipeline.delivery.as2 import As2DeliveryStrategy
from edi.core.pipeline.delivery.base import TerminalDeliveryError, TransientDeliveryError
from edi.domain.transaction.enums import PipelineEventType
from edi.testing.fakes.pipeline_fakes import (
    FakeAS2DeliveryAdapter,
    FakeDataPlaneUnitOfWork,
    FakeOutboxPublisher,
    InMemoryRepositoryAdapter,
)

pytestmark = pytest.mark.asyncio


def make_use_case(uow: FakeDataPlaneUnitOfWork | None = None) -> DeliveryUseCase:
    u = uow or FakeDataPlaneUnitOfWork()

    @contextlib.asynccontextmanager
    async def uow_factory():
        yield u

    return DeliveryUseCase(
        router_factory=lambda: DeliveryRouterUseCase(uow_factory, publisher=FakeOutboxPublisher())
    )


def make_as2_strategy(
    uow: FakeDataPlaneUnitOfWork,
    as2: FakeAS2DeliveryAdapter | NullAS2DeliveryAdapter,
) -> As2DeliveryStrategy:
    @contextlib.asynccontextmanager
    async def uow_factory():
        yield uow

    return As2DeliveryStrategy(uow_factory, as2)


def _seed_as2_route(
    repo: InMemoryRepositoryAdapter,
    trace_id: str,
    payload: str,
    connection_id: str = "as2c-1",
    remote_url: str = "https://as2.walmart.com/receive",
    seed_local: bool = True,
) -> None:
    repo.trading_partners["tp-1"] = {
        "id": "tp-1",
        "tenant_id": "1",
        "name": "Walmart",
        "status": "ACTIVE",
    }
    repo.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "tenant_id": "1",
        "direction": "OUTBOUND",
        "sender_id": "SENDER",
        "receiver_id": "RECEIVER",
        "trading_partner_id": "tp-1",
        "transaction_type": "850",
        "edi_data": payload,
        "status": "PENDING_DELIVERY",
    }
    repo.routes.append(
        {
            "tenant_id": "1",
            "id": f"r-{trace_id}",
            "direction": "OUTBOUND",
            "trading_partner_id": "tp-1",
            "as2_connection_id": connection_id,
            "connection_type": "AS2",
        }
    )
    repo.as2_connections[connection_id] = {
        "id": connection_id,
        "tenant_id": "1",
        "trading_partner_id": "tp-1",
        "local_profile_id": "lap-1",
        "name": "Walmart Prod",
        "remote_as2_id": "WALMART",
        "remote_url": remote_url,
        "encryption_algorithm": "AES256",
        "signature_algorithm": "SHA256",
        "mdn_mode": "SYNC",
        "active": True,
    }
    if seed_local:
        repo.local_as2_profiles["lap-1"] = {
            "id": "lap-1",
            "tenant_id": "1",
            "name": "Acme AS2",
            "as2_id": "ACME",
            "private_key_vault_ref": "",
            "public_cert_pem": "",
            "active": True,
        }


async def test_delivery_router_emits_execute_delivery_command() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-router"
    _seed_as2_route(uow.repository, trace_id, "EDI")

    use_case = make_use_case(uow=uow)
    await use_case.execute(trace_id, idempotency_key="test-key")

    assert len(uow.outbox.events) == 1
    event = uow.outbox.events[0]
    assert event["event_type"] == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    assert event["payload"]["strategy_type"] == "as2_connection_id"
    assert event["payload"]["partner_id"] == "as2c-1"
    assert event["payload"]["trace_id"] == trace_id


async def test_deliver_as2_plain_no_crypto_supports_http_url() -> None:
    uow = FakeDataPlaneUnitOfWork()
    as2_adapter = FakeAS2DeliveryAdapter()

    trace_id = "trace-as2-plain"
    raw_edi = b"ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       ~"
    _seed_as2_route(
        uow.repository,
        trace_id,
        raw_edi.decode("utf-8"),
        remote_url="http://as2.walmart.com/receive",
    )

    strategy = make_as2_strategy(uow, as2_adapter)
    edi_msg = await uow.repository.get_edi_message(trace_id)
    assert edi_msg is not None
    await strategy.deliver(trace_id, "as2c-1", edi_msg, "fixed-idem-key")

    assert len(as2_adapter.delivered) == 1
    call = as2_adapter.delivered[0]
    assert call["url"] == "http://as2.walmart.com/receive"
    assert call["body"] == raw_edi
    assert edi_msg.as2_connection_id == "as2c-1"
    headers = call["headers"]
    assert isinstance(headers, dict)
    assert headers["AS2-From"] == "ACME"
    assert headers["AS2-To"] == "WALMART"


async def test_deliver_as2_http_failure_bubbles_as_transient() -> None:
    uow = FakeDataPlaneUnitOfWork()
    as2_adapter = FakeAS2DeliveryAdapter(status_code=503)
    trace_id = "trace-as2-fail"
    _seed_as2_route(uow.repository, trace_id, "FAKE*EDI~", connection_id="as2c-fail")

    strategy = make_as2_strategy(uow, as2_adapter)
    edi_msg = await uow.repository.get_edi_message(trace_id)
    assert edi_msg is not None
    with pytest.raises(TransientDeliveryError):
        await strategy.deliver(trace_id, "as2c-fail", edi_msg, "fixed-idem-key")


async def test_deliver_as2_failed_mdn_raises_terminal_error() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-as2-failed-mdn"
    _seed_as2_route(uow.repository, trace_id, "FAKE*EDI~")
    failed_mdn = (
        b"------=_MDNBoundary\r\n"
        b"Content-Type: text/plain; charset=us-ascii\r\n\r\n"
        b"Failed.\r\n"
        b"------=_MDNBoundary\r\n"
        b"Content-Type: message/disposition-notification\r\n\r\n"
        b"Original-Message-ID: <msg-123>\r\n"
        b"Disposition: automatic-action/MDN-sent-automatically; failed/error\r\n"
        b"------=_MDNBoundary--\r\n"
    )
    strategy = make_as2_strategy(uow, FakeAS2DeliveryAdapter(body=failed_mdn))
    edi_msg = await uow.repository.get_edi_message(trace_id)
    assert edi_msg is not None
    with pytest.raises(TerminalDeliveryError, match="Sync MDN indicates failure"):
        await strategy.deliver(trace_id, "as2c-1", edi_msg, "fixed-idem-key")


async def test_deliver_as2_null_adapter_raises_runtime_error() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_as2_route(uow.repository, "trace-as2-null", "EDI~", connection_id="as2c-null")
    strategy = make_as2_strategy(uow, NullAS2DeliveryAdapter())
    edi_msg = await uow.repository.get_edi_message("trace-as2-null")
    assert edi_msg is not None
    with pytest.raises(RuntimeError):
        await strategy.deliver("trace-as2-null", "as2c-null", edi_msg, "fixed-idem-key")


async def test_deliver_as2_missing_local_profile_raises_terminal_error() -> None:
    uow = FakeDataPlaneUnitOfWork()
    as2_adapter = FakeAS2DeliveryAdapter()
    _seed_as2_route(
        uow.repository, "trace-as2-nolocal", "EDI~", connection_id="as2c-nolocal", seed_local=False
    )
    strategy = make_as2_strategy(uow, as2_adapter)
    edi_msg = await uow.repository.get_edi_message("trace-as2-nolocal")
    assert edi_msg is not None
    with pytest.raises(TerminalDeliveryError):
        await strategy.deliver("trace-as2-nolocal", "as2c-nolocal", edi_msg, "fixed-idem-key")
    assert len(as2_adapter.delivered) == 0
