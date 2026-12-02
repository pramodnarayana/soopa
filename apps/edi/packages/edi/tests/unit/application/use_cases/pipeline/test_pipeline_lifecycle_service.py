import typing

from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import FakeOutboxPublisher

"""
Unit tests for the PipelineLifecycleUseCase.
Uses Fake Data Plane Unit Of Work.
"""

import contextlib

import pytest

from edi.application.use_cases.pipeline.pipeline_lifecycle_use_case import PipelineLifecycleUseCase
from edi.domain.routing.enums import EdiDirection as MessageDirection
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork

pytestmark = pytest.mark.asyncio


def make_use_case(uow: FakeDataPlaneUnitOfWork | None = None) -> PipelineLifecycleUseCase:
    u = uow or FakeDataPlaneUnitOfWork()

    uow_casted = typing.cast(DataPlaneUnitOfWorkPort, u)

    @contextlib.asynccontextmanager
    async def fake_uow_factory():
        yield uow_casted

    return PipelineLifecycleUseCase(uow_factory=fake_uow_factory, publisher=FakeOutboxPublisher())


async def test_handle_transform_successful_inbound() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-inbound"

    # Seed data
    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "status": MessageStatus.PENDING_DELIVERY,
    }

    payload = {
        "trace_id": trace_id,
        "direction": MessageDirection.INBOUND,
        "gs_sender_id": "GS_SENDER",
        "gs_receiver_id": "GS_RECEIVER",
        "transaction_type": "850",
    }

    use_case = make_use_case(uow=uow)
    await use_case.handle_transform_successful("tenant1", "key1", payload)

    # Assertions
    saved_edi = uow.repository.edi_messages.get(trace_id)
    assert saved_edi is not None
    assert saved_edi["status"] == MessageStatus.TRANSFORMED
    assert saved_edi["gs_sender_id"] == "GS_SENDER"
    assert saved_edi["gs_receiver_id"] == "GS_RECEIVER"
    assert saved_edi["transaction_type"] == "850"

    assert len(uow.outbox.events) == 1
    delivery_event = uow.outbox.events[0]
    assert delivery_event["event_type"] == PipelineEventType.DELIVERY_REQUESTED
    assert delivery_event["payload"]["trace_id"] == trace_id


async def test_handle_transform_failed_inbound_updates_status_without_ack_event() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-inbound-fail"

    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "status": MessageStatus.RECEIVED,
    }

    payload = {
        "trace_id": trace_id,
        "direction": MessageDirection.INBOUND,
        "failure_reason": "Invalid ST segment",
    }

    use_case = make_use_case(uow=uow)
    await use_case.handle_transform_failed("tenant1", "key-fail", payload)

    saved_edi = uow.repository.edi_messages.get(trace_id)
    assert saved_edi is not None
    assert saved_edi["status"] == MessageStatus.FAILED
    assert uow.outbox.events == []


async def test_handle_transform_successful_outbound() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-outbound"

    # Seed data
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "status": MessageStatus.PENDING_DELIVERY,
    }

    payload = {
        "trace_id": trace_id,
        "direction": MessageDirection.OUTBOUND,
        "trading_partner_id": "tp1",
        "standard": "X12",
        "isa_sender_id": "ISA_SENDER",
        "isa_receiver_id": "ISA_RECEIVER",
        "gs_sender_id": "GS_SENDER",
        "gs_receiver_id": "GS_RECEIVER",
    }

    use_case = make_use_case(uow=uow)
    await use_case.handle_transform_successful("tenant1", "key1", payload)

    # Assertions
    saved_json = uow.repository.edi_json.get(trace_id)
    assert saved_json is not None
    assert saved_json["status"] == MessageStatus.TRANSFORMED
    assert saved_json["trading_partner_id"] == "tp1"
    assert saved_json["standard"] == "X12"

    assert len(uow.outbox.events) == 1
    delivery_event = uow.outbox.events[0]
    assert delivery_event["event_type"] == PipelineEventType.DELIVERY_REQUESTED
    assert delivery_event["payload"]["trace_id"] == trace_id


async def test_handle_delivery_successful_inbound() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-inbound-dlv"

    uow.api_gateway_receipts.api_gateway[trace_id] = {
        "trace_id": trace_id,
        "status": MessageStatus.PENDING_DELIVERY,
    }

    payload = {
        "trace_id": trace_id,
        "direction": MessageDirection.INBOUND,
        "status": MessageStatus.DELIVERED,
    }

    use_case = make_use_case(uow=uow)
    await use_case.handle_delivery_successful("tenant1", "key1", payload)

    saved_api = uow.api_gateway_receipts.api_gateway.get(trace_id)
    assert saved_api is not None
    assert saved_api["status"] == str(MessageStatus.DELIVERED)


async def test_handle_delivery_successful_null_direction_defaults_to_inbound() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-null-direction-dlv"
    uow.api_gateway_receipts.api_gateway[trace_id] = {
        "trace_id": trace_id,
        "status": MessageStatus.PENDING_DELIVERY,
    }

    await make_use_case(uow=uow).handle_delivery_successful(
        "tenant1",
        "key1",
        {
            "trace_id": trace_id,
            "direction": None,
            "status": MessageStatus.DELIVERED,
        },
    )

    assert uow.api_gateway_receipts.api_gateway[trace_id]["status"] == str(MessageStatus.DELIVERED)


async def test_handle_delivery_successful_outbound() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trace-outbound-dlv"

    uow.repository.edi_messages[trace_id] = {
        "trace_id": trace_id,
        "status": MessageStatus.PENDING_DELIVERY,
    }

    payload = {
        "trace_id": trace_id,
        "direction": MessageDirection.OUTBOUND,
        "status": MessageStatus.DELIVERED,
    }

    use_case = make_use_case(uow=uow)
    await use_case.handle_delivery_successful("tenant1", "key1", payload)

    saved_edi = uow.repository.edi_messages.get(trace_id)
    assert saved_edi is not None
    assert saved_edi["status"] == str(MessageStatus.DELIVERED)
