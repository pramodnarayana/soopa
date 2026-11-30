from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import FakeOutboxPublisher

"""
Unit tests for the OutboundTransformUseCase.
Uses Fake Data Plane Unit Of Work and Fake Transformer.
"""


import contextlib

import pytest

from edi.application.use_cases.pipeline.dispatch_outbound_transform_use_case import (
    DispatchOutboundTransformUseCase,
)
from edi.domain.exceptions import (
    OutboundRouteNotFoundError,
    TraceNotFoundError,
    TradingPartnerInactiveError,
)
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.testing.fakes.pipeline_fakes import (
    FakeDataPlaneUnitOfWork,
    FakeTransformerAdapter,
)

pytestmark = pytest.mark.asyncio


import typing


class FakeSettings:
    def __init__(self, edi_environment="T"):
        self.edi_environment = edi_environment

    @classmethod
    def create(cls, env="T") -> "FakeSettings":
        return cls(
            edi_environment=env,
        )


def make_use_case(
    uow: FakeDataPlaneUnitOfWork | None = None,
    transformer: FakeTransformerAdapter | None = None,
    settings: FakeSettings | None = None,
) -> DispatchOutboundTransformUseCase:

    u = uow or FakeDataPlaneUnitOfWork()
    uow_casted = typing.cast(DataPlaneUnitOfWorkPort, u)
    t = transformer or FakeTransformerAdapter()
    s = settings or FakeSettings.create()
    s_casted = s

    @contextlib.asynccontextmanager
    async def fake_uow_factory():
        yield uow_casted

    return DispatchOutboundTransformUseCase(
        uow_factory=fake_uow_factory,
        transformer=t,
        settings=s_casted,
        publisher=FakeOutboxPublisher(),
    )


def _seed_partner(
    uow: FakeDataPlaneUnitOfWork,
    partner_id: str,
    *,
    tenant_id: str = "tenant1",
    status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE,
) -> None:
    uow.repository.trading_partners[partner_id] = {
        "id": partner_id,
        "tenant_id": tenant_id,
        "name": f"Partner {partner_id}",
        "status": status.value,
    }


@pytest.mark.parametrize("payload", [{"data": "test"}, [{"data": "test"}]])
async def test_outbound_transform_success(payload: dict[str, str] | list[dict[str, str]]) -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp1")
    transformer = FakeTransformerAdapter()
    trace_id = "trace-123"

    # Seed data
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": payload,
        "trading_partner_id": "tp1",
        "tenant_id": "tenant1",
        "business_metadata": {},
        "transaction_type": "850",
    }

    uow.repository.routes.append(
        {
            "tenant_id": "tenant1",
            "direction": "OUTBOUND",
            "trading_partner_id": "tp1",
            "transaction_type": "850",
            "edi_envelope_id": "edi_env_1",
            "as2_connection_id": "as2c-1",
        }
    )

    uow.repository.edi_envelopes["edi_env_1"] = {
        "id": "edi_env_1",
        "tenant_id": "tenant1",
        "trading_partner_id": "tp1",
        "name": "TP1 X12",
        "standard": "X12",
        "version": "005010",
        "usage_indicator": "P",
        "interchange_sender_qualifier": "ZZ",
        "interchange_sender_id": "SENDER1",
        "interchange_receiver_qualifier": "08",
        "interchange_receiver_id": "RECEIVER1",
        "gs_sender_id": "GS_SENDER",
        "gs_receiver_id": "GS_RECEIVER",
    }

    use_case = make_use_case(uow=uow, transformer=transformer)
    await use_case.execute(trace_id, idempotency_key="test-key")

    # Assertions
    assert trace_id not in uow.repository.edi_messages

    assert len(uow.outbox.events) == 1
    event = uow.outbox.events[0]
    assert event["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    assert event["payload"]["trace_id"] == trace_id
    assert event["payload"]["transaction_type"] == "850"
    assert event["payload"]["standard"] == "x12"
    assert event["payload"]["interchange_sender_id"] == "SENDER1"
    assert event["payload"]["interchange_receiver_id"] == "RECEIVER1"
    assert event["payload"]["gs_sender_id"] == "GS_SENDER"
    assert event["payload"]["usage_indicator"] == "P"


async def test_outbound_transform_rejects_list_with_non_ast_node() -> None:
    uow = FakeDataPlaneUnitOfWork()
    transformer = FakeTransformerAdapter()
    trace_id = "trace-invalid-list"
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": [1],
        "trading_partner_id": "tp1",
        "tenant_id": "tenant1",
        "business_metadata": {},
        "transaction_type": "850",
    }

    with pytest.raises(TraceNotFoundError):
        await make_use_case(uow=uow, transformer=transformer).execute(trace_id)

    assert transformer.transform_json_calls == []


async def test_pipeline_fake_preserves_saved_edi_json_payload() -> None:
    uow = FakeDataPlaneUnitOfWork()
    payload = {"data": "saved"}

    await uow.edi_jsons.save(
        EdiJson(
            id="edi_json_1",
            trace_id="trace-saved",
            tenant_id="test-tenant",
            direction=EdiDirection.OUTBOUND,
            trading_partner_id=None,
            transaction_type="850",
            standard="X12",
            business_metadata={},
            payload=payload,
            status=MessageStatus.RECEIVED,
        )
    )

    saved = await uow.edi_jsons.get_edi_json("trace-saved")

    assert saved is not None
    assert saved.payload == payload


async def test_outbound_transform_heavy_compute_offload() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp2")
    transformer = FakeTransformerAdapter()
    settings = FakeSettings.create()
    trace_id = "trace-456"

    # Seed data
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": {"data": "heavy"},
        "trading_partner_id": "tp2",
        "tenant_id": "tenant1",
        "business_metadata": {},
        "transaction_type": "855",
    }

    uow.repository.routes.append(
        {
            "tenant_id": "tenant1",
            "direction": "OUTBOUND",
            "trading_partner_id": "tp2",
            "transaction_type": "*",
            "edi_envelope_id": "edi_env_eu",
            "sftp_connection_id": "sftpc-2",
        }
    )

    uow.repository.edi_envelopes["edi_env_eu"] = {
        "id": "edi_env_eu",
        "tenant_id": "tenant1",
        "trading_partner_id": "tp2",
        "name": "TP2 EDIFACT",
        "standard": "EDIFACT",
        "version": "D96A",
        "usage_indicator": "T",
        "interchange_sender_qualifier": "14",
        "interchange_sender_id": "5012345678900",
        "interchange_receiver_qualifier": "ZZZ",
        "interchange_receiver_id": "PARTNER_EU",
        "syntax_identifier": "UNOC:3",
    }

    use_case = make_use_case(uow=uow, transformer=transformer, settings=settings)
    await use_case.execute(trace_id, idempotency_key="test-key")

    # Assertions - should not save EDI message since it's offloaded
    assert trace_id not in uow.repository.edi_messages

    # But it should append to outbox with EDIFACT fields and no GS fields
    assert len(uow.outbox.events) == 1
    event = uow.outbox.events[0]
    assert event["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    assert event["payload"]["trace_id"] == trace_id
    assert event["payload"]["standard"] == "edifact"
    assert event["payload"]["syntax_identifier"] == "UNOC:3"
    assert event["payload"]["usage_indicator"] == "T"
    assert event["payload"]["gs_sender_id"] is None


async def test_outbound_transform_missing_json_raises() -> None:
    uow = FakeDataPlaneUnitOfWork()
    use_case = make_use_case(uow=uow)

    with pytest.raises(TraceNotFoundError):
        await use_case.execute("missing-trace")


async def test_outbound_transform_missing_route_raises() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-missing")
    trace_id = "trace-noroute"

    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": {"data": "test"},
        "trading_partner_id": "tp-missing",
        "tenant_id": "tenant1",
        "business_metadata": {},
    }

    use_case = make_use_case(uow=uow)

    with pytest.raises(OutboundRouteNotFoundError):
        await use_case.execute(trace_id, idempotency_key="test-key")


async def test_outbound_transform_resolves_partner_from_routing_meta() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-meta")
    transformer = FakeTransformerAdapter()
    trace_id = "trace-routing-meta"

    # Seed data with partner ID only in routing metadata
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": {"data": "test"},
        "trading_partner_id": None,
        "tenant_id": "tenant1",
        "business_metadata": {"_routing": {"trading_partner_id": "tp-meta"}},
        "transaction_type": "810",
    }

    uow.repository.routes.append(
        {
            "tenant_id": "tenant1",
            "direction": "OUTBOUND",
            "trading_partner_id": "tp-meta",
            "transaction_type": "*",
            "edi_envelope_id": "edi_env_meta",
            "as2_connection_id": "as2c-meta",
        }
    )

    uow.repository.edi_envelopes["edi_env_meta"] = {
        "id": "edi_env_meta",
        "tenant_id": "tenant1",
        "trading_partner_id": "tp-meta",
        "name": "Meta X12",
        "standard": "X12",
        "version": "005010",
        "usage_indicator": "P",
        "interchange_sender_qualifier": "ZZ",
        "interchange_sender_id": "SENDER_META",
        "interchange_receiver_qualifier": "ZZ",
        "interchange_receiver_id": "RECEIVER_META",
        "gs_sender_id": "GS_SENDER_META",
        "gs_receiver_id": "GS_RECEIVER_META",
    }

    use_case = make_use_case(uow=uow, transformer=transformer)
    await use_case.execute(trace_id, idempotency_key="test-key")

    assert trace_id not in uow.repository.edi_messages

    assert len(uow.outbox.events) == 1
    event = uow.outbox.events[0]
    assert event["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    assert event["payload"]["trace_id"] == trace_id


async def test_outbound_transform_rejects_ambiguous_unlinked_envelopes() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-multi")
    trace_id = "trace-ambiguous-env"
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": {"data": "test"},
        "trading_partner_id": "tp-multi",
        "tenant_id": "tenant1",
        "business_metadata": {},
        "transaction_type": "850",
    }
    # Outbound route has NO linked edi_envelope_id
    uow.repository.routes.append(
        {
            "tenant_id": "tenant1",
            "direction": "OUTBOUND",
            "trading_partner_id": "tp-multi",
            "transaction_type": "*",
            "as2_connection_id": "as2c-multi",
        }
    )
    # Partner has TWO envelopes — unlinked fallback must fail explicitly rather than guessing
    uow.repository.edi_envelopes["edi_env_a"] = {
        "id": "edi_env_a",
        "tenant_id": "tenant1",
        "trading_partner_id": "tp-multi",
        "name": "Prod X12",
        "standard": "X12",
        "interchange_sender_id": "SND_A",
        "interchange_receiver_id": "RCV_A",
        "gs_sender_id": "SND_A",
        "gs_receiver_id": "RCV_A",
    }
    uow.repository.edi_envelopes["edi_env_b"] = {
        "id": "edi_env_b",
        "tenant_id": "tenant1",
        "trading_partner_id": "tp-multi",
        "name": "EU EDIFACT",
        "standard": "EDIFACT",
        "interchange_sender_id": "5012345678900",
        "interchange_receiver_id": "5098765432100",
        "syntax_identifier": "UNOC:3",
    }

    with pytest.raises(OutboundRouteNotFoundError):
        await make_use_case(uow=uow).execute(trace_id, idempotency_key="test-key-ambig")


async def test_outbound_transform_rejects_inactive_trading_partner() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_partner(uow, "tp-paused", status=TradingPartnerStatus.INACTIVE)
    trace_id = "trace-paused-partner"
    uow.repository.edi_json[trace_id] = {
        "trace_id": trace_id,
        "payload": {"data": "test"},
        "trading_partner_id": "tp-paused",
        "tenant_id": "tenant1",
        "business_metadata": {},
        "transaction_type": "850",
    }

    with pytest.raises(TradingPartnerInactiveError):
        await make_use_case(uow=uow).execute(trace_id, idempotency_key="test-key-paused")
