"""Focused unit tests covering Phase 3 Canonical Business JSON pipeline wiring."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import cast

import pytest
from seedwork.domain.exceptions import ErrorCode
from seedwork.domain.types import JsonDict

from edi.application.use_cases.pipeline.classify_inbound_accounts_service import (
    ClassifyInboundAccountsService,
)
from edi.application.use_cases.pipeline.compute_outbound_transform_use_case import (
    ComputeOutboundTransformCommand,
    ComputeOutboundTransformUseCase,
)
from edi.application.use_cases.pipeline.compute_transform_use_case import (
    ComputeTransformCommand,
    ComputeTransformUseCase,
)
from edi.application.use_cases.pipeline.delivery_router_use_case import (
    DeliveryRouterUseCase,
)
from edi.application.use_cases.pipeline.dispatch_outbound_transform_use_case import (
    DispatchOutboundTransformUseCase,
)
from edi.application.use_cases.pipeline.execute_delivery_use_case import (
    ExecuteDeliveryCommand,
    ExecuteDeliveryUseCase,
)
from edi.application.use_cases.pipeline.pipeline_lifecycle_use_case import (
    PipelineLifecycleUseCase,
)
from edi.core.pipeline.delivery.base import TerminalDeliveryError
from edi.core.pipeline.delivery.webhook import WebhookDeliveryStrategy
from edi.domain.exceptions import EdiErrorCode
from edi.domain.partner.enums import PartnerAccountStatus, TradingPartnerStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders
from edi.domain.routing.enums import EdiConnectionType, EdiDirection, WebhookPayloadFormat
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import (
    MessageStatus,
    OutboundPayloadFormat,
    PipelineEventType,
)
from edi.ports.outbound.transformer_port import ParsedEdiMessage
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from edi.testing.fakes.pipeline_fakes import (
    FakeDataPlaneUnitOfWork,
    FakeHttpDeliveryAdapter,
    FakeOutboxPublisher,
    FakeTransformerAdapter,
)

pytestmark = pytest.mark.asyncio

TENANT_ID = "ten_phase3"
PARTNER_ID = "tp_phase3"


class _FakeSettings:
    edi_environment: str = "T"


def _uow_factory(
    uow: FakeDataPlaneUnitOfWork,
) -> Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]]:
    @contextlib.asynccontextmanager
    async def _ctx() -> AsyncIterator[DataPlaneUnitOfWorkPort]:
        yield cast(DataPlaneUnitOfWorkPort, uow)

    return _ctx


def _sample_canonical_204(shipment_id: str = "20415391") -> JsonDict:
    return {
        "schema_version": "1.0",
        "document_type": "load_tender",
        "transaction_type": "204",
        "standard": "x12",
        "shipment_id": shipment_id,
        "carrier_scac": "TYLV",
        "purpose": "Original",
        "application_type": "Load Tender",
        "payment_method": "Prepaid (by Seller)",
        "references": [{"type": "Customer Number", "value": "MORG01"}],
        "parties": [
            {
                "role": "Bill-To Party",
                "name": "MORGAN FOODS",
                "address": {
                    "lines": ["PO BOX 23000"],
                    "city": "HICKORY",
                    "state": "NC",
                    "postal_code": "28603",
                },
            }
        ],
        "stops": [
            {
                "sequence": 1,
                "stop_type": "Load",
                "location": {
                    "role": "Ship From",
                    "name": "BUSKE WAREHOUSE",
                    "address": {
                        "lines": ["300 HILTON DRIVE"],
                        "city": "JEFFERSONVILLE",
                        "state": "IN",
                        "postal_code": "47130",
                    },
                },
                "commodities": [
                    {
                        "line_number": "1",
                        "description": "CASE ITEM",
                        "packaging": "Cases",
                        "weight": {"value": 19801.6, "unit": "Pounds", "type": "Gross Weight"},
                    }
                ],
            }
        ],
        "totals": {
            "weight": {"value": 41405.0, "unit": "Pounds", "type": "Gross Weight"},
            "lading_quantity": 2221,
        },
    }


def _sample_bots_204_ast(shipment_id: str = "20415391") -> JsonDict:
    return {
        "B2": {"B202": "TYLV", "B204": shipment_id, "B206": "PP"},
        "B2A": {"B2A01": "00", "B2A02": "LT"},
        "L11": [{"L1101": "MORG01", "L1102": "CUS"}],
        "loop_N1": [
            {
                "N1": {"N101": "BT", "N102": "MORGAN FOODS"},
                "N3": [{"N301": "PO BOX 23000"}],
                "N4": {"N401": "HICKORY", "N402": "NC", "N403": "28603"},
            }
        ],
        "loop_S5": [
            {
                "S5": {"S501": "1", "S502": "LD"},
                "loop_N1": {
                    "N1": {"N101": "SF", "N102": "BUSKE WAREHOUSE"},
                    "N3": [{"N301": "300 HILTON DRIVE"}],
                    "N4": {"N401": "JEFFERSONVILLE", "N402": "IN", "N403": "47130"},
                },
                "loop_L5": [
                    {
                        "L5": {"L501": "1", "L502": "CASE ITEM", "L505": "CAS"},
                        "AT8": {"AT801": "G", "AT802": "L", "AT803": "19801.6"},
                    }
                ],
            }
        ],
        "L3": {"L301": "41405", "L302": "G", "L311": "2221"},
    }


def _edi_headers() -> EdiEnvelopeHeaders:
    return EdiEnvelopeHeaders(
        interchange_sender_id="OUR_ISA",
        interchange_receiver_id="PARTNER_ISA",
        transaction_type="204",
        gs_sender_id="OUR_GS",
        gs_receiver_id="PARTNER_GS",
        version="004010",
        usage_indicator="T",
        standard="X12",
    )


def _seed_outbound_partner_and_route(uow: FakeDataPlaneUnitOfWork) -> None:
    uow.repository.trading_partners[PARTNER_ID] = {
        "id": PARTNER_ID,
        "tenant_id": TENANT_ID,
        "name": "Phase3 Carrier",
        "status": TradingPartnerStatus.ACTIVE.value,
    }
    uow.repository.edi_envelopes["env_1"] = {
        "id": "env_1",
        "tenant_id": TENANT_ID,
        "trading_partner_id": PARTNER_ID,
        "name": "Default X12",
        "standard": "X12",
        "version": "004010",
        "usage_indicator": "T",
        "interchange_sender_qualifier": "ZZ",
        "interchange_sender_id": "OUR_ISA",
        "interchange_receiver_qualifier": "ZZ",
        "interchange_receiver_id": "PARTNER_ISA",
        "gs_sender_id": "OUR_GS",
        "gs_receiver_id": "PARTNER_GS",
    }
    uow.repository.routes.append(
        {
            "tenant_id": TENANT_ID,
            "direction": EdiDirection.OUTBOUND.value,
            "trading_partner_id": PARTNER_ID,
            "transaction_type": "204",
            "edi_envelope_id": "env_1",
            "as2_connection_id": "as2_1",
            "active": True,
        }
    )


async def test_dispatch_outbound_transform_from_business_json_tags_source_format() -> None:
    uow = FakeDataPlaneUnitOfWork()
    _seed_outbound_partner_and_route(uow)
    trace_id = "trc_out_biz_dispatch"
    await uow.business_jsons.save(
        BusinessJson(
            id="biz_1",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            original_trace_id=trace_id,
            direction=EdiDirection.OUTBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            standard="x12",
            payload=_sample_canonical_204(),
            status=MessageStatus.RECEIVED,
        )
    )

    uc = DispatchOutboundTransformUseCase(
        uow_factory=_uow_factory(uow),
        transformer=FakeTransformerAdapter(),
        settings=_FakeSettings(),
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        trace_id=trace_id,
        idempotency_key="idem_dispatch_biz",
        source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
    )

    cmd_ev = next(
        e
        for e in uow.outbox.events
        if e["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    )
    payload = cmd_ev["payload"]
    assert isinstance(payload, dict)
    assert payload["source_format"] == OutboundPayloadFormat.BUSINESS_JSON.value


async def test_compute_outbound_transform_from_business_json_writes_edi_json_batch() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_out_biz_compute"
    for idx, ship_id in enumerate(("SHIP-1", "SHIP-2")):
        await uow.business_jsons.save(
            BusinessJson(
                id=f"biz_{idx}",
                tenant_id=TENANT_ID,
                trace_id=trace_id,
                original_trace_id=trace_id,
                direction=EdiDirection.OUTBOUND,
                doc_index=idx,
                document_type="load_tender",
                schema_version="1.0",
                trading_partner_id=PARTNER_ID,
                partner_account_id="acct_pk_1",
                account_id="acct_1",
                account_name="Acct One",
                transaction_type="204",
                standard="x12",
                payload=_sample_canonical_204(ship_id),
                status=MessageStatus.RECEIVED,
            )
        )

    transformer = FakeTransformerAdapter()
    uc = ComputeOutboundTransformUseCase(
        transformer=transformer,
        uow_factory=_uow_factory(uow),
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        ComputeOutboundTransformCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            idempotency_key="idem_comp_biz",
            edi_headers=_edi_headers(),
            standard="X12",
            source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
        )
    )

    assert len(transformer.transform_json_calls) == 1
    sent_payload = transformer.transform_json_calls[0]["payload"]
    assert isinstance(sent_payload, list)
    assert len(sent_payload) == 2
    assert sent_payload[0]["B2"]["B204"] == "SHIP-1"
    assert sent_payload[1]["B2"]["B204"] == "SHIP-2"
    assert trace_id in uow.repository.edi_messages
    assert trace_id in uow.repository.edi_json
    assert any(
        e["event_type"]
        in (
            PipelineEventType.TRANSFORMATION_SUCCESSFUL.value,
            "TransformSuccessful",
        )
        for e in uow.outbox.events
    )


async def test_compute_outbound_transform_from_business_json_marks_failed_on_invalid_schema() -> (
    None
):
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_out_biz_bad"
    await uow.business_jsons.save(
        BusinessJson(
            id="biz_bad",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            original_trace_id=trace_id,
            direction=EdiDirection.OUTBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            standard="x12",
            payload={"schema_version": "1.0", "document_type": "load_tender"},
            status=MessageStatus.RECEIVED,
        )
    )

    uc = ComputeOutboundTransformUseCase(
        transformer=FakeTransformerAdapter(),
        uow_factory=_uow_factory(uow),
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        ComputeOutboundTransformCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            idempotency_key="idem_comp_biz_bad",
            edi_headers=_edi_headers(),
            standard="X12",
            source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
        )
    )

    rows = await uow.business_jsons.get_by_trace_id(trace_id, TENANT_ID)
    assert len(rows) == 1
    assert rows[0].status == MessageStatus.FAILED
    assert rows[0].error_code == EdiErrorCode.CANONICAL_SCHEMA_INVALID.value
    assert any(
        e["event_type"] == PipelineEventType.TRANSFORMATION_FAILED.value for e in uow.outbox.events
    )


async def test_compute_outbound_transform_from_edi_json_creates_business_json() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_out_edi_json"
    uow.repository.edi_json[trace_id] = {
        "id": "ej_out_1",
        "trace_id": trace_id,
        "tenant_id": TENANT_ID,
        "direction": EdiDirection.OUTBOUND,
        "doc_index": 0,
        "trading_partner_id": PARTNER_ID,
        "partner_account_id": "acct_pk_1",
        "account_id": "acct_1",
        "account_name": "Acct One",
        "transaction_type": "204",
        "standard": "X12",
        "payload": _sample_bots_204_ast("SHIP-FROM-AST"),
        "business_metadata": {"_routing": {"trading_partner_id": PARTNER_ID}},
        "status": MessageStatus.RECEIVED,
    }

    uc = ComputeOutboundTransformUseCase(
        transformer=FakeTransformerAdapter(),
        uow_factory=_uow_factory(uow),
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        ComputeOutboundTransformCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            idempotency_key="idem_comp_edi",
            edi_headers=_edi_headers(),
            standard="X12",
            source_format=OutboundPayloadFormat.EDI_JSON.value,
        )
    )

    biz_rows = await uow.business_jsons.get_by_trace_id(trace_id, TENANT_ID)
    assert len(biz_rows) == 1
    assert biz_rows[0].document_type == "load_tender"
    assert biz_rows[0].payload is not None
    assert biz_rows[0].payload["shipment_id"] == "SHIP-FROM-AST"
    assert biz_rows[0].account_id == "acct_1"


async def test_compute_transform_inbound_dual_writes_business_json() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_in_dual"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_dual",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            format_standard="X12",
            edi_data="ISA*00*...",
            status=MessageStatus.RECEIVED,
        )
    )
    transformer = FakeTransformerAdapter()
    transformer.fake_return_transactions = [
        ParsedEdiMessage(
            transaction_type="204",
            isa_sender_id="PARTNER_ISA",
            isa_receiver_id="OUR_ISA",
            gs_sender_id="PARTNER_GS",
            gs_receiver_id="OUR_GS",
            control_number="0001",
            payload=_sample_bots_204_ast("SHIP-IN-1"),
        )
    ]

    uc = ComputeTransformUseCase(
        transformer=transformer,
        uow_factory=_uow_factory(uow),
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        ComputeTransformCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            idempotency_key="idem_in_dual",
            standard="X12",
            transaction_type="204",
        )
    )

    biz_rows = await uow.business_jsons.get_by_trace_id(trace_id, TENANT_ID)
    assert len(biz_rows) == 1
    assert biz_rows[0].status == MessageStatus.PARSED
    assert biz_rows[0].document_type == "load_tender"
    assert biz_rows[0].payload is not None
    assert biz_rows[0].payload["shipment_id"] == "SHIP-IN-1"
    assert any(
        e["event_type"]
        in (
            PipelineEventType.TRANSFORMATION_SUCCESSFUL.value,
            "TransformSuccessful",
        )
        for e in uow.outbox.events
    )


async def test_compute_transform_inbound_isolates_canonical_mapping_error_on_business_json() -> (
    None
):
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_in_canon_err"
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_in_err",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            format_standard="X12",
            edi_data="ISA*00*...",
            status=MessageStatus.RECEIVED,
        )
    )
    transformer = FakeTransformerAdapter()
    transformer.fake_return_transactions = [
        ParsedEdiMessage(
            transaction_type="204",
            isa_sender_id="PARTNER_ISA",
            isa_receiver_id="OUR_ISA",
            gs_sender_id="PARTNER_GS",
            gs_receiver_id="OUR_GS",
            control_number="0001",
            payload={"B2": {"B202": "TYLV"}},  # Missing required B2.B204 shipment_id
        )
    ]

    uc = ComputeTransformUseCase(
        transformer=transformer,
        uow_factory=_uow_factory(uow),
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        ComputeTransformCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            idempotency_key="idem_in_canon_err",
            standard="X12",
            transaction_type="204",
        )
    )

    edi_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id, TENANT_ID)
    biz_rows = await uow.business_jsons.get_by_trace_id(trace_id, TENANT_ID)
    assert len(edi_jsons) == 1
    assert edi_jsons[0].status == MessageStatus.PARSED
    assert len(biz_rows) == 1
    assert biz_rows[0].status == MessageStatus.FAILED
    assert biz_rows[0].error_code == EdiErrorCode.CANONICAL_SCHEMA_INVALID.value
    assert any(
        e["event_type"]
        in (
            PipelineEventType.TRANSFORMATION_SUCCESSFUL.value,
            "TransformSuccessful",
        )
        for e in uow.outbox.events
    )


async def test_classify_inbound_accounts_syncs_account_metadata_to_business_json() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_classify_sync"
    uow.repository.trading_partners[PARTNER_ID] = {
        "id": PARTNER_ID,
        "tenant_id": TENANT_ID,
        "name": "Acme",
        "status": TradingPartnerStatus.ACTIVE.value,
    }
    now = datetime.now(UTC)
    await uow.partner_accounts.save(
        PartnerAccount(
            id="pa_1",
            tenant_id=TENANT_ID,
            trading_partner_id=PARTNER_ID,
            account_id="bluebuffalo",
            name="Blue Buffalo",
            status=PartnerAccountStatus.ACTIVE,
            created_at=now,
            updated_at=now,
        )
    )
    uow.repository.routes.append(
        {
            "id": "ir_1",
            "tenant_id": TENANT_ID,
            "name": "204 Inbound",
            "direction": EdiDirection.INBOUND.value,
            "trading_partner_id": PARTNER_ID,
            "partner_account_id": "pa_1",
            "isa_sender_id": "PARTNER_ISA",
            "isa_receiver_id": "OUR_ISA",
            "transaction_type": "204",
            "webhook_id": "wh_1",
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "active": True,
        }
    )
    await uow.edi_messages.save(
        EdiMessage(
            id="msg_classify",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            trading_partner_id=PARTNER_ID,
            sender_id="PARTNER_ISA",
            receiver_id="OUR_ISA",
            transaction_type="204",
            status=MessageStatus.PARSED,
        )
    )
    await uow.edi_jsons.save(
        EdiJson(
            id="ej_classify",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            doc_index=0,
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            payload=_sample_bots_204_ast(),
            status=MessageStatus.PARSED,
        )
    )
    await uow.business_jsons.save(
        BusinessJson(
            id="biz_classify",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            payload=_sample_canonical_204(),
            status=MessageStatus.PARSED,
        )
    )

    await ClassifyInboundAccountsService().classify_trace(
        uow=cast(DataPlaneUnitOfWorkPort, uow),
        tenant_id=TENANT_ID,
        trace_id=trace_id,
    )

    biz_rows = await uow.business_jsons.get_by_trace_id(trace_id, TENANT_ID)
    assert biz_rows[0].partner_account_id == "pa_1"
    assert biz_rows[0].account_id == "bluebuffalo"
    assert biz_rows[0].account_name == "Blue Buffalo"


async def test_pipeline_lifecycle_syncs_status_to_business_json() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_lifecycle_sync"
    await uow.business_jsons.save(
        BusinessJson(
            id="biz_lc",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            trading_partner_id=PARTNER_ID,
            status=MessageStatus.PARSED,
        )
    )

    uc = PipelineLifecycleUseCase(uow_factory=_uow_factory(uow), publisher=FakeOutboxPublisher())
    await uc.handle_delivery_successful(
        TENANT_ID,
        "idem_lc_del",
        {"trace_id": trace_id, "direction": EdiDirection.INBOUND.value},
    )
    biz_after_del = await uow.business_jsons.get_by_trace_id(trace_id, TENANT_ID)
    assert biz_after_del[0].status == MessageStatus.DELIVERED


async def _seed_inbound_webhook_trace(
    uow: FakeDataPlaneUnitOfWork,
    *,
    trace_id: str,
    webhook_payload_format: WebhookPayloadFormat,
    include_valid_business_json: bool,
) -> EdiMessage:
    uow.repository.trading_partners[PARTNER_ID] = {
        "id": PARTNER_ID,
        "tenant_id": TENANT_ID,
        "name": "Carrier Partner",
        "status": TradingPartnerStatus.ACTIVE.value,
    }
    uow.repository.webhooks["wh_1"] = {
        "id": "wh_1",
        "tenant_id": TENANT_ID,
        "name": "Target Webhook",
        "url": "https://erp.example.com/edi",
        "active": True,
        "auth_header_vault_ref": None,
    }
    uow.repository.routes.append(
        {
            "id": "ir_wh",
            "tenant_id": TENANT_ID,
            "name": "204 Route",
            "direction": EdiDirection.INBOUND.value,
            "trading_partner_id": PARTNER_ID,
            "isa_sender_id": "SENDER_ISA",
            "isa_receiver_id": "OUR_ISA",
            "transaction_type": "204",
            "webhook_id": "wh_1",
            "connection_type": EdiConnectionType.WEBHOOK.value,
            "webhook_payload_format": webhook_payload_format.value,
            "active": True,
        }
    )
    msg = EdiMessage(
        id=f"msg_{trace_id}",
        tenant_id=TENANT_ID,
        trace_id=trace_id,
        direction=EdiDirection.INBOUND,
        trading_partner_id=PARTNER_ID,
        sender_id="SENDER_ISA",
        receiver_id="OUR_ISA",
        transaction_type="204",
        format_standard="X12",
        status=MessageStatus.TRANSFORMED,
    )
    await uow.edi_messages.save(msg)
    await uow.edi_jsons.save(
        EdiJson(
            id=f"ej_{trace_id}",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            direction=EdiDirection.INBOUND,
            doc_index=0,
            trading_partner_id=PARTNER_ID,
            partner_account_id="pa_1",
            account_id="acct_code",
            account_name="Account Name",
            transaction_type="204",
            standard="X12",
            payload=_sample_bots_204_ast("SHIP-WH"),
            status=MessageStatus.PENDING_DELIVERY,
        )
    )
    if include_valid_business_json:
        await uow.business_jsons.save(
            BusinessJson(
                id=f"biz_{trace_id}",
                tenant_id=TENANT_ID,
                trace_id=trace_id,
                direction=EdiDirection.INBOUND,
                doc_index=0,
                document_type="load_tender",
                schema_version="1.0",
                trading_partner_id=PARTNER_ID,
                partner_account_id="pa_1",
                account_id="acct_code",
                account_name="Account Name",
                transaction_type="204",
                standard="x12",
                payload=_sample_canonical_204("SHIP-WH"),
                status=MessageStatus.PENDING_DELIVERY,
            )
        )
    return msg


async def test_webhook_delivery_sends_business_json_format() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_wh_biz"
    msg = await _seed_inbound_webhook_trace(
        uow,
        trace_id=trace_id,
        webhook_payload_format=WebhookPayloadFormat.BUSINESS_JSON,
        include_valid_business_json=True,
    )

    await DeliveryRouterUseCase(_uow_factory(uow), publisher=FakeOutboxPublisher()).deliver(
        trace_id, idempotency_key="idem_router_biz"
    )
    cmd_ev = next(
        e
        for e in uow.outbox.events
        if e["event_type"] == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    )
    cmd_payload = cmd_ev["payload"]
    assert isinstance(cmd_payload, dict)
    assert cmd_payload["webhook_payload_format"] == WebhookPayloadFormat.BUSINESS_JSON.value

    http = FakeHttpDeliveryAdapter()
    await WebhookDeliveryStrategy(_uow_factory(uow), http).deliver(
        trace_id,
        "wh_1",
        msg,
        "idem_wh_biz",
        webhook_payload_format=WebhookPayloadFormat.BUSINESS_JSON,
    )

    raw_bytes = http.delivered[0]["payload"]
    assert isinstance(raw_bytes, bytes)
    body = json.loads(raw_bytes.decode("utf-8"))
    assert body["metadata"]["payload_format"] == WebhookPayloadFormat.BUSINESS_JSON.value
    assert body["metadata"]["account_id"] == "acct_code"
    assert body["metadata"]["account_name"] == "Account Name"
    assert body["transactions"][0]["document_type"] == "load_tender"
    assert body["transactions"][0]["shipment_id"] == "SHIP-WH"


async def test_webhook_delivery_fails_closed_when_business_json_missing() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_wh_missing_biz"
    msg = await _seed_inbound_webhook_trace(
        uow,
        trace_id=trace_id,
        webhook_payload_format=WebhookPayloadFormat.BUSINESS_JSON,
        include_valid_business_json=False,
    )

    with pytest.raises(TerminalDeliveryError) as exc_info:
        await WebhookDeliveryStrategy(_uow_factory(uow), FakeHttpDeliveryAdapter()).deliver(
            trace_id,
            "wh_1",
            msg,
            "idem_wh_missing",
            webhook_payload_format=WebhookPayloadFormat.BUSINESS_JSON,
        )
    assert exc_info.value.code == ErrorCode.INVALID_PAYLOAD
    assert exc_info.value.details["error_code"] == EdiErrorCode.CANONICAL_PAYLOAD_MISSING.value


async def test_execute_delivery_updates_edi_message_status_on_inbound_success() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "11111111-1111-4111-8111-111111111204"
    await _seed_inbound_webhook_trace(
        uow,
        trace_id=trace_id,
        webhook_payload_format=WebhookPayloadFormat.BUSINESS_JSON,
        include_valid_business_json=True,
    )
    http = FakeHttpDeliveryAdapter()
    uc = ExecuteDeliveryUseCase(
        uow_factory=_uow_factory(uow),
        strategies={"webhook_id": WebhookDeliveryStrategy(_uow_factory(uow), http)},
        publisher=FakeOutboxPublisher(),
    )
    await uc.execute(
        ExecuteDeliveryCommand(
            trace_id=trace_id,
            tenant_id=TENANT_ID,
            partner_id="wh_1",
            strategy_type="webhook_id",
            connection_type="WEBHOOK",
            webhook_payload_format=WebhookPayloadFormat.BUSINESS_JSON,
        ),
        idempotency_key="idem_exec_inb",
    )

    updated = await uow.edi_messages.get_edi_message(trace_id)
    assert updated is not None
    assert updated.status == MessageStatus.DELIVERED


async def test_compute_outbound_transform_reraises_transient_error_without_marking_failed() -> None:
    uow = FakeDataPlaneUnitOfWork()
    trace_id = "trc_out_biz_transient"
    await uow.business_jsons.save(
        BusinessJson(
            id="biz_trans",
            tenant_id=TENANT_ID,
            trace_id=trace_id,
            original_trace_id=trace_id,
            direction=EdiDirection.OUTBOUND,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            trading_partner_id=PARTNER_ID,
            transaction_type="204",
            standard="x12",
            payload=_sample_canonical_204("SHIP-TRANS"),
            status=MessageStatus.RECEIVED,
        )
    )

    class _ExplodingTransformer(FakeTransformerAdapter):
        async def transform_json_to_edi(
            self,
            payload: JsonDict | list[JsonDict],
            standard: str,
            transaction_type: str,
            edi_headers: EdiEnvelopeHeaders,
        ) -> tuple[bytes, str]:
            _ = (payload, standard, transaction_type, edi_headers)
            raise ConnectionError("S3 transient blip")

    uc = ComputeOutboundTransformUseCase(
        transformer=_ExplodingTransformer(),
        uow_factory=_uow_factory(uow),
        publisher=FakeOutboxPublisher(),
    )
    with pytest.raises(ConnectionError, match="S3 transient blip"):
        await uc.execute(
            ComputeOutboundTransformCommand(
                trace_id=trace_id,
                tenant_id=TENANT_ID,
                idempotency_key="idem_comp_transient",
                edi_headers=_edi_headers(),
                standard="X12",
                source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
            )
        )

    persisted_biz = await uow.business_jsons.get_by_trace_id(trace_id)
    assert persisted_biz[0].status == MessageStatus.PARSED
    assert persisted_biz[0].status != MessageStatus.FAILED
