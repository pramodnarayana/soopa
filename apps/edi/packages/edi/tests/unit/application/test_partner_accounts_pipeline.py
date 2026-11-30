"""Unit tests for Orchestrator classification, pure webhook delivery, outbound account routing, and replication graph."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest

from edi.adapters.outbound.database.replication_registry import REPLICATION_GRAPH
from edi.application.use_cases.pipeline.compute_transform_use_case import (
    ComputeTransformCommand,
    ComputeTransformUseCase,
)
from edi.application.use_cases.pipeline.delivery_router_use_case import DeliveryRouterUseCase
from edi.application.use_cases.pipeline.dispatch_outbound_transform_use_case import (
    DispatchOutboundTransformUseCase,
)
from edi.application.use_cases.pipeline.pipeline_lifecycle_use_case import PipelineLifecycleUseCase
from edi.application.use_cases.process_api_edi_json_use_case import (
    ProcessApiEdiJsonCommand,
    ProcessApiEdiJsonUseCase,
)
from edi.core.pipeline.delivery.webhook import WebhookDeliveryStrategy
from edi.domain.exceptions import EdiErrorCode, RouteNotFoundError, TradingPartnerInactiveError
from edi.domain.partner.enums import PartnerAccountStatus, TradingPartnerStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.replication.graph import topological_layers
from edi.domain.routing.content_match_rule import SegmentQualifierRule
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.enums import EdiConnectionType, EdiDirection
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.ports.outbound.transformer_port import ParsedEdiMessage
from edi.testing.fakes.pipeline_fakes import (
    FakeDataPlaneUnitOfWork,
    FakeHttpDeliveryAdapter,
    FakeTransformerAdapter,
)

TENANT_ID = "ten_pipe"
PARTNER_ID = "edi_tp_openas2"


@dataclass(frozen=True)
class _FakeSettings:
    edi_environment: str = "P"


def _uow_factory(uow: FakeDataPlaneUnitOfWork):
    @contextlib.asynccontextmanager
    async def _ctx() -> AsyncIterator[FakeDataPlaneUnitOfWork]:
        yield uow

    return _ctx


def _seed_trading_partner(
    uow: FakeDataPlaneUnitOfWork,
    *,
    partner_id: str = PARTNER_ID,
    tenant_id: str = TENANT_ID,
    status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE,
) -> None:
    uow.repository.trading_partners[partner_id] = {
        "id": partner_id,
        "tenant_id": tenant_id,
        "name": "OpenAS2 Partner",
        "status": status.value,
    }


@pytest.mark.asyncio
async def test_inbound_compute_orchestrator_classification_keeps_webhook_transactions_pure() -> (
    None
):
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow)
    trace_id = "11111111-1111-1111-1111-111111111111"

    blue_acct = PartnerAccount.create(
        id="edi_acct_blue",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="bluebuffalo",
        name="Blue Buffalo",
    ).unwrap()
    morgan_acct = PartnerAccount.create(
        id="edi_acct_morgan",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="morganfoods",
        name="Morgan Foods",
    ).unwrap()
    await uow.partner_accounts.save(blue_acct)
    await uow.partner_accounts.save(morgan_acct)

    uow.repository.webhooks["wh_greatlakes"] = {
        "id": "wh_greatlakes",
        "tenant_id": TENANT_ID,
        "name": "Greatlakes Webhook",
        "url": "https://erp.example.com/greatlakes",
        "active": True,
    }
    uow.repository.routes.extend(
        [
            {
                "id": "rt_blue",
                "tenant_id": TENANT_ID,
                "direction": "INBOUND",
                "trading_partner_id": PARTNER_ID,
                "partner_account_id": blue_acct.id,
                "isa_sender_id": "OPENAS2EDI",
                "isa_receiver_id": "GLTP",
                "gs_sender_id": "OPENAS2_GS",
                "gs_receiver_id": "GLTP_GS",
                "transaction_type": "204",
                "content_match_rule": SegmentQualifierRule(
                    transaction_type="204",
                    segment="L11",
                    qualifier_element="L1102",
                    qualifier_value="CR",
                    value_element="L1101",
                    equals="BLUEBUFFALO",
                ).to_dict(),
                "connection_type": EdiConnectionType.WEBHOOK.value,
                "webhook_id": "wh_greatlakes",
                "active": True,
            },
            {
                "id": "rt_morgan",
                "tenant_id": TENANT_ID,
                "direction": "INBOUND",
                "trading_partner_id": PARTNER_ID,
                "partner_account_id": morgan_acct.id,
                "isa_sender_id": "OPENAS2EDI",
                "isa_receiver_id": "GLTP",
                "gs_sender_id": "OPENAS2_GS",
                "gs_receiver_id": "GLTP_GS",
                "transaction_type": "204",
                "content_match_rule": SegmentQualifierRule(
                    transaction_type="204",
                    segment="L11",
                    qualifier_element="L1102",
                    qualifier_value="CR",
                    value_element="L1101",
                    equals="MORGAN",
                ).to_dict(),
                "connection_type": EdiConnectionType.WEBHOOK.value,
                "webhook_id": "wh_greatlakes",
                "active": True,
            },
        ]
    )

    await uow.edi_messages.save(
        EdiMessage(
            id="msg_1",
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            direction=EdiDirection.INBOUND,
            status=MessageStatus.RECEIVED,
            format_standard="X12",
            sender_id="OPENAS2EDI",
            receiver_id="GLTP",
            gs_sender_id="OPENAS2_GS",
            gs_receiver_id="GLTP_GS",
            trading_partner_id=PARTNER_ID,
            interchange_control_no="000000042",
            edi_data="ISA*RAW*DATA~",
        )
    )

    transformer = FakeTransformerAdapter()
    transformer.fake_return_transactions = [
        ParsedEdiMessage(
            transaction_type="204",
            isa_sender_id="OPENAS2EDI",
            isa_receiver_id="GLTP",
            gs_sender_id="OPENAS2_GS",
            gs_receiver_id="GLTP_GS",
            control_number="0001",
            envelope_version="004010",
            usage_indicator="P",
            payload={
                "ST": {"ST01": "204", "ST02": "0001"},
                "B2": {"B204": "LOAD-100"},
                "L11": [{"L1101": "BLUEBUFFALO", "L1102": "CR"}],
            },
        )
    ]

    # Step 1: Compute worker — pure EDI -> JSON (zero account classification!)
    await ComputeTransformUseCase(transformer, _uow_factory(uow)).execute(
        ComputeTransformCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            idempotency_key="idem_compute_1",
            standard="X12",
        )
    )

    saved_msg = await uow.edi_messages.get_edi_message(trace_id)
    assert saved_msg is not None
    assert saved_msg.envelope_version == "004010"
    assert saved_msg.usage_indicator == "P"

    pre_classified_json = await uow.edi_jsons.get_edi_json(trace_id)
    assert pre_classified_json is not None
    assert pre_classified_json.partner_account_id is None

    # Step 2: Orchestrator lifecycle — matches InboundRoute (ISA/GS + L11 rule) -> stamps Account
    await PipelineLifecycleUseCase(_uow_factory(uow)).handle_transform_successful(
        TENANT_ID,
        "idem_lifecycle_1",
        {
            "trace_id": trace_id,
            "direction": EdiDirection.INBOUND.value,
            "isa_sender_id": "OPENAS2EDI",
            "isa_receiver_id": "GLTP",
            "gs_sender_id": "OPENAS2_GS",
            "gs_receiver_id": "GLTP_GS",
            "transaction_type": "204",
        },
    )

    classified_json = await uow.edi_jsons.get_edi_json(trace_id)
    assert classified_json is not None
    assert classified_json.partner_account_id == blue_acct.id
    assert classified_json.account_id == "bluebuffalo"
    assert classified_json.account_name == "Blue Buffalo"

    # Step 3: Orchestrator router — resolves matched InboundRoute
    await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
        trace_id, idempotency_key="idem_router_1"
    )
    deliver_cmd = next(
        e
        for e in uow.outbox.events
        if e["event_type"] == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    )
    cmd_payload = deliver_cmd["payload"]
    assert isinstance(cmd_payload, dict)
    assert cmd_payload["partner_id"] == "wh_greatlakes"
    assert "account_id" not in cmd_payload

    # Step 4: Pure Delivery worker — builds EdiWebhookPayload with metadata + pure transactions[]
    http = FakeHttpDeliveryAdapter()
    refreshed_msg = await uow.edi_messages.get_edi_message(trace_id)
    assert refreshed_msg is not None
    await WebhookDeliveryStrategy(_uow_factory(uow), http).deliver(
        trace_id, "wh_greatlakes", refreshed_msg, "idem_deliv_1"
    )

    assert len(http.delivered) == 1
    raw_bytes = http.delivered[0]["payload"]
    assert isinstance(raw_bytes, bytes)
    body = json.loads(raw_bytes.decode("utf-8"))

    assert body["metadata"]["account_id"] == "bluebuffalo"
    assert body["metadata"]["account_name"] == "Blue Buffalo"
    assert body["metadata"]["envelope"]["version"] == "004010"
    assert body["metadata"]["envelope"]["usage_indicator"] == "P"
    assert body["metadata"]["envelope"]["isa_sender_id"] == "OPENAS2EDI"
    assert body["metadata"]["envelope"]["gs_sender_id"] == "OPENAS2_GS"
    # Purity invariant: zero synthetic account_id fields inside transactions[]
    assert len(body["transactions"]) == 1
    assert "account_id" not in body["transactions"][0]
    assert "partner_account_id" not in body["transactions"][0]


@pytest.mark.asyncio
async def test_outbound_account_id_reuses_shared_partner_outbound_envelope() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow)

    shared_env = EdiEnvelope.create(
        id="edi_env_openas2",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        name="OpenAS2 Outbound X12",
        standard="X12",
        version="004010",
        usage_indicator="P",
        interchange_sender_id="GLTP",
        interchange_receiver_id="OPENAS2EDI",
        gs_sender_id="GLTP",
        gs_receiver_id="OPENAS2EDI",
    ).unwrap()
    uow.repository.edi_envelopes[shared_env.id] = {
        "id": shared_env.id,
        "tenant_id": TENANT_ID,
        "trading_partner_id": PARTNER_ID,
        "name": shared_env.name,
        "standard": "X12",
        "version": "004010",
        "usage_indicator": "P",
        "interchange_sender_qualifier": "ZZ",
        "interchange_sender_id": "GLTP",
        "interchange_receiver_qualifier": "02",
        "interchange_receiver_id": "OPENAS2EDI",
        "gs_sender_id": "GLTP",
        "gs_receiver_id": "OPENAS2EDI",
    }

    blue_acct = PartnerAccount.create(
        id="edi_acct_blue",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="bluebuffalo",
        name="Blue Buffalo",
    ).unwrap()
    await uow.partner_accounts.save(blue_acct)

    uow.repository.routes.append(
        {
            "id": "out_blue",
            "tenant_id": TENANT_ID,
            "direction": "OUTBOUND",
            "trading_partner_id": PARTNER_ID,
            "partner_account_id": blue_acct.id,
            "transaction_type": "*",
            "edi_envelope_id": shared_env.id,
            "connection_type": EdiConnectionType.AS2.value,
            "as2_connection_id": "as2_openas2",
            "active": True,
        }
    )

    trace_id = (
        await ProcessApiEdiJsonUseCase(uow=uow).process_api_edi_json(
            ProcessApiEdiJsonCommand(
                tenant_id=TENANT_ID,
                account_id="bluebuffalo",
                transaction_type="990",
                payload={"ST": {"ST01": "990"}, "B1": {"B102": "OUT-1"}},
            )
        )
    ).unwrap()

    stored_json = await uow.edi_jsons.get_edi_json(trace_id)
    assert stored_json is not None
    assert stored_json.trading_partner_id == PARTNER_ID
    assert stored_json.partner_account_id == blue_acct.id
    assert stored_json.account_id == "bluebuffalo"
    assert stored_json.account_name == "Blue Buffalo"

    await DispatchOutboundTransformUseCase(
        uow_factory=_uow_factory(uow),
        transformer=FakeTransformerAdapter(),
        settings=_FakeSettings(),
    ).execute(trace_id, idempotency_key="idem_out_1")

    compute_cmd = next(
        e
        for e in uow.outbox.events
        if e["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    )
    payload = compute_cmd["payload"]
    assert isinstance(payload, dict)
    assert payload["interchange_sender_id"] == "GLTP"
    assert payload["interchange_receiver_id"] == "OPENAS2EDI"


@pytest.mark.asyncio
async def test_outbound_rejects_unknown_account_id() -> None:
    uow = FakeDataPlaneUnitOfWork()
    res = await ProcessApiEdiJsonUseCase(uow=uow).process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=TENANT_ID,
            account_id="nonexistent_acct",
            payload={"ST": {"ST01": "204"}},
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.ACCOUNT_NOT_FOUND


@pytest.mark.asyncio
async def test_outbound_rejects_inactive_account() -> None:
    uow = FakeDataPlaneUnitOfWork()
    paused_acct = PartnerAccount.create(
        id="edi_acct_paused",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="paused_shipper",
        name="Paused Shipper",
        status=PartnerAccountStatus.INACTIVE,
    ).unwrap()
    await uow.partner_accounts.save(paused_acct)

    res = await ProcessApiEdiJsonUseCase(uow=uow).process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=TENANT_ID,
            account_id="paused_shipper",
            payload={"ST": {"ST01": "204"}},
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED


def test_replication_graph_topological_order_includes_partner_account() -> None:
    assert len(REPLICATION_GRAPH) == 9
    assert "partner_account" in REPLICATION_GRAPH

    layers = topological_layers(REPLICATION_GRAPH)
    layer_index = {key: idx for idx, layer in enumerate(layers) for key in layer}

    assert layer_index["trading_partner"] < layer_index["partner_account"]
    assert layer_index["partner_account"] < layer_index["inbound_route"]
    assert layer_index["partner_account"] < layer_index["outbound_route"]
    assert layer_index["edi_envelope"] < layer_index["outbound_route"]


@pytest.mark.asyncio
async def test_delivery_router_fails_closed_on_mixed_account_interchange() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow)
    trace_id = "trace_mixed_acct"

    uow.repository.edi_messages[trace_id] = {
        "id": "msg_mixed_1",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "INBOUND",
        "status": "TRANSFORMED",
        "trading_partner_id": PARTNER_ID,
        "sender_id": "OPENAS2EDI",
        "receiver_id": "GLTP",
        "gs_sender_id": "OPENAS2_GS",
        "gs_receiver_id": "GLTP_GS",
        "transaction_type": "204",
    }
    uow.repository.edi_json["json_bb"] = {
        "id": "json_bb",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "INBOUND",
        "status": "TRANSFORMED",
        "trading_partner_id": PARTNER_ID,
        "partner_account_id": "edi_acct_blue",
        "account_id": "bluebuffalo",
        "account_name": "Blue Buffalo",
        "transaction_type": "204",
        "payload": {"ST": {"ST01": "204"}, "L11": [{"L1101": "BLUEBUFFALO", "L1102": "CR"}]},
    }
    uow.repository.edi_json["json_mf"] = {
        "id": "json_mf",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "INBOUND",
        "status": "TRANSFORMED",
        "trading_partner_id": PARTNER_ID,
        "partner_account_id": "edi_acct_morgan",
        "account_id": "morganfoods",
        "account_name": "Morgan Foods",
        "transaction_type": "204",
        "payload": {"ST": {"ST01": "204"}, "L11": [{"L1101": "MORGANFOODS", "L1102": "CR"}]},
    }
    # Only account-specific content-rule routes exist — mixed interchange MUST fail closed,
    # never match Blue Buffalo's route using edi_jsons[0].payload.
    uow.repository.routes.append(
        {
            "id": "route_blue",
            "tenant_id": TENANT_ID,
            "direction": "INBOUND",
            "trading_partner_id": PARTNER_ID,
            "partner_account_id": "edi_acct_blue",
            "isa_sender_id": "OPENAS2EDI",
            "isa_receiver_id": "GLTP",
            "gs_sender_id": "OPENAS2_GS",
            "gs_receiver_id": "GLTP_GS",
            "transaction_type": "204",
            "content_match_rule": SegmentQualifierRule(
                transaction_type="204",
                segment="L11",
                qualifier_element="L1102",
                qualifier_value="CR",
                value_element="L1101",
                equals="BLUEBUFFALO",
            ),
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "webhook_id": "wh_blue_only",
            "active": True,
        }
    )

    with pytest.raises(RouteNotFoundError):
        await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
            trace_id, idempotency_key="idem_mixed_1"
        )


@pytest.mark.asyncio
async def test_outbound_rejects_active_account_when_trading_partner_inactive() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow, status=TradingPartnerStatus.INACTIVE)
    acct = PartnerAccount.create(
        id="edi_acct_active",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="active_acct",
        name="Active Account",
    ).unwrap()
    await uow.partner_accounts.save(acct)

    res = await ProcessApiEdiJsonUseCase(uow=uow).process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=TENANT_ID,
            account_id="active_acct",
            payload={"ST": {"ST01": "204"}},
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.VALIDATION_FAILED


@pytest.mark.asyncio
async def test_inbound_classification_skips_inactive_trading_partner() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow, status=TradingPartnerStatus.INACTIVE)
    trace_id = "trace_inactive_classify"
    acct = PartnerAccount.create(
        id="edi_acct_blue",
        tenant_id=TENANT_ID,
        trading_partner_id=PARTNER_ID,
        account_id="bluebuffalo",
        name="Blue Buffalo",
    ).unwrap()
    await uow.partner_accounts.save(acct)
    uow.repository.routes.append(
        {
            "id": "rt_blue",
            "tenant_id": TENANT_ID,
            "direction": "INBOUND",
            "trading_partner_id": PARTNER_ID,
            "partner_account_id": acct.id,
            "isa_sender_id": "OPENAS2EDI",
            "isa_receiver_id": "GLTP",
            "transaction_type": "204",
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "webhook_id": "wh_1",
            "active": True,
        }
    )
    uow.repository.edi_messages[trace_id] = {
        "id": "msg_inact",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "INBOUND",
        "status": "TRANSFORMED",
        "trading_partner_id": PARTNER_ID,
        "sender_id": "OPENAS2EDI",
        "receiver_id": "GLTP",
        "transaction_type": "204",
    }
    uow.repository.edi_json[trace_id] = {
        "id": "json_inact",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "INBOUND",
        "status": "TRANSFORMED",
        "trading_partner_id": PARTNER_ID,
        "transaction_type": "204",
        "payload": {"ST": {"ST01": "204"}},
    }

    await PipelineLifecycleUseCase(_uow_factory(uow)).handle_transform_successful(
        TENANT_ID,
        "idem_inactive_classify",
        {
            "trace_id": trace_id,
            "direction": EdiDirection.INBOUND.value,
            "isa_sender_id": "OPENAS2EDI",
            "isa_receiver_id": "GLTP",
            "transaction_type": "204",
        },
    )

    stored = await uow.edi_jsons.get_edi_json(trace_id)
    assert stored is not None
    assert stored.partner_account_id is None


@pytest.mark.asyncio
async def test_delivery_router_rejects_inbound_for_inactive_trading_partner() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow, status=TradingPartnerStatus.INACTIVE)
    trace_id = "trace_inactive_inbound"
    uow.repository.edi_messages[trace_id] = {
        "id": "msg_in_inactive",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "INBOUND",
        "status": "TRANSFORMED",
        "trading_partner_id": PARTNER_ID,
        "sender_id": "OPENAS2EDI",
        "receiver_id": "GLTP",
        "transaction_type": "204",
    }
    uow.repository.routes.append(
        {
            "id": "rt_active",
            "tenant_id": TENANT_ID,
            "direction": "INBOUND",
            "trading_partner_id": PARTNER_ID,
            "transaction_type": "*",
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "webhook_id": "wh_1",
            "active": True,
        }
    )

    with pytest.raises(TradingPartnerInactiveError):
        await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
            trace_id, idempotency_key="idem_inactive_in"
        )


@pytest.mark.asyncio
async def test_delivery_router_rejects_outbound_for_inactive_trading_partner() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_trading_partner(uow, status=TradingPartnerStatus.INACTIVE)
    trace_id = "trace_inactive_outbound"
    uow.repository.edi_messages[trace_id] = {
        "id": "msg_out_inactive",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": "OUTBOUND",
        "status": "PENDING_DELIVERY",
        "trading_partner_id": PARTNER_ID,
        "transaction_type": "990",
    }
    uow.repository.routes.append(
        {
            "id": "out_active",
            "tenant_id": TENANT_ID,
            "direction": "OUTBOUND",
            "trading_partner_id": PARTNER_ID,
            "transaction_type": "*",
            "connection_type": EdiConnectionType.AS2.value,
            "as2_connection_id": "as2_1",
            "active": True,
        }
    )

    with pytest.raises(TradingPartnerInactiveError):
        await DeliveryRouterUseCase(_uow_factory(uow)).deliver(
            trace_id, idempotency_key="idem_inactive_out"
        )
