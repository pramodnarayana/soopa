import contextlib
from collections.abc import AsyncIterator, Callable
from typing import TypeAlias

import pytest
from database.testing import TransactionalTestRouter
from edi.adapters.outbound.database.models.data_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.data_plane import (
    EdiEnvelope as OrmEdiEnvelope,
)
from edi.adapters.outbound.database.models.data_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.adapters.outbound.database.models.data_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.adapters.outbound.database.models.data_plane import (
    Webhook as OrmWebhook,
)
from edi.adapters.outbound.transformer.bots_transformer_adapter import BotsTransformerAdapter
from edi.application.use_cases.pipeline.delivery_router_use_case import DeliveryRouterUseCase
from edi.application.use_cases.pipeline.dispatch_inbound_transform_use_case import (
    DispatchInboundTransformUseCase,
)
from edi.application.use_cases.pipeline.dispatch_outbound_transform_use_case import (
    DispatchOutboundTransformUseCase,
)
from edi.bootstrap.container import create_edi_data_plane_uow
from edi.domain.partner.enums import PartnerEnvironment, TradingPartnerStatus
from edi.domain.routing.enums import (
    EdiConnectionType,
    EdiDirection,
    EdiEnvelopeStandard,
    EdiUsageIndicator,
    ProcessingMode,
)
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import EdiStandard, MessageStatus, PipelineEventType
from edi.domain.transaction.gateway_receipt import ApiGatewayReceipt
from edi.ports.outbound.transformer_port import TransformerPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from pubsub.testing.in_memory_event_bus import InMemoryEventBus
from seedwork import generate_random_hex
from seedwork.events import EventEnvelope
from sqlalchemy import text

from worker.adapters.inbound.workers.edi_data_plane_event_dispatcher import (
    EdiDataPlaneEventDispatcher,
    EdiDataPlaneEventMessage,
)
from worker.domain.edi_data_plane_route_registry import EdiDataPlaneRouteRegistry
from worker.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

_UowFactory: TypeAlias = Callable[
    [], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]
]


def _build_tenant_uow_factory(
    db_router: TransactionalTestRouter,
    *,
    tenant_id: str,
    transformer: TransformerPort,
) -> _UowFactory:
    """Create a tenant-scoped UoW factory that cleanly closes the shard session generator."""

    @contextlib.asynccontextmanager
    async def uow_factory() -> AsyncIterator[DataPlaneUnitOfWorkPort]:
        async with contextlib.aclosing(
            db_router.get_shard_session("ucp_shard_1", "fake_dsn")
        ) as session_gen:
            async for session in session_gen:
                await session.execute(
                    text("SELECT set_config('platform.current_tenant_id', :tenant_id, true)"),
                    {"tenant_id": tenant_id},
                )
                yield create_edi_data_plane_uow(tenant_session=session, storage=transformer)
                break

    return uow_factory


async def _seed_global_tenant(
    db_router: TransactionalTestRouter, *, tenant_id: str, slug: str
) -> None:
    await db_router.global_conn.execute(
        text(
            "INSERT INTO identity.tenants (id, name, slug, status, idp_realm_name, created_at, updated_at) "
            "VALUES (:id, 'Test', :slug, 'active', 'soopa-global', NOW(), NOW())"
        ),
        {"id": tenant_id, "slug": slug},
    )


async def test_inbound_routing_state_machine_transition(db_router: TransactionalTestRouter) -> None:
    tenant_id = f"ten_orch_{generate_random_hex(6)}"
    trace_id = f"trace_{generate_random_hex(6)}"
    transformer = BotsTransformerAdapter()

    await _seed_global_tenant(db_router, tenant_id=tenant_id, slug=f"orch-{generate_random_hex(6)}")

    uow_factory = _build_tenant_uow_factory(db_router, tenant_id=tenant_id, transformer=transformer)
    async with uow_factory() as uow:
        await uow.edi_messages.save(
            EdiMessage(
                id=trace_id,
                trace_id=trace_id,
                tenant_id=tenant_id,
                sender_id="partner",
                receiver_id="soopa",
                direction=EdiDirection.INBOUND,
                format_standard="X12",
                transaction_type="850",
                status=MessageStatus.RECEIVED,
                edi_data="test_data",
                replay_count=0,
            )
        )
        await uow.commit()

    registry = EdiDataPlaneRouteRegistry()
    settings = get_settings()

    async def run_inbound(e: EdiDataPlaneEventMessage, uow_fact: _UowFactory) -> None:
        fake_publisher = InMemoryEventBus()
        await DispatchInboundTransformUseCase(
            uow_fact, transformer, settings, fake_publisher
        ).execute(e.trace_id, idempotency_key=e.idempotency_key)

    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_REQUESTED.value,
        direction=EdiDirection.INBOUND.value,
        factory=run_inbound,
    )

    async def route_event(event: EdiDataPlaneEventMessage) -> None:
        await registry.route(event, uow_factory)

    dispatcher = EdiDataPlaneEventDispatcher(callback=route_event)

    envelope = EventEnvelope(
        id="test-msg-1",
        source="test",
        tenant_id=tenant_id,
        idempotency_key="some_key",
        event_type=PipelineEventType.TRANSFORMATION_REQUESTED.value,
        payload={"trace_id": trace_id, "direction": EdiDirection.INBOUND.value},
    )
    await dispatcher.handle(envelope.to_dict())

    async for test_session in db_router.get_shard_session("ucp_shard_1", "fake_dsn"):
        result = await test_session.execute(
            text("SELECT payload, event_type FROM outbox WHERE payload->>'trace_id' = :trace_id"),
            {"trace_id": trace_id},
        )
        outbox_events = result.mappings().all()

    assert len(outbox_events) == 1, (
        "Expected exactly 1 outbox event to be produced by the state machine transition"
    )
    outbox_event = outbox_events[0]
    assert outbox_event["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    payload = outbox_event["payload"]
    assert payload["direction"] == EdiDirection.INBOUND.value
    assert payload["standard"] == "X12"
    assert payload["transaction_type"] == "850"
    assert payload["tenant_id"] == tenant_id


async def test_inbound_webhook_dispatch_transition(db_router: TransactionalTestRouter) -> None:
    tenant_id = f"ten_orch_web_{generate_random_hex(6)}"
    trace_id = f"trace_web_{generate_random_hex(6)}"
    trading_partner_id = f"tp_{generate_random_hex(6)}"
    webhook_id = f"webhook_{generate_random_hex(6)}"
    route_id = f"route_{generate_random_hex(6)}"
    webhook_target_url = "https://example.com/webhook"
    transformer = BotsTransformerAdapter()

    await _seed_global_tenant(
        db_router, tenant_id=tenant_id, slug=f"orch-web-{generate_random_hex(6)}"
    )

    async with contextlib.aclosing(
        db_router.get_shard_session("ucp_shard_1", "fake_dsn")
    ) as session_gen:
        async for test_session in session_gen:
            await test_session.execute(
                text("SELECT set_config('platform.current_tenant_id', :tenant_id, true)"),
                {"tenant_id": tenant_id},
            )
            # Replicated Data Plane config models (read-only via runtime repos; seeded via typed ORM)
            test_session.add(
                OrmTradingPartner(
                    id=trading_partner_id,
                    tenant_id=tenant_id,
                    name="Webhook Trading Partner",
                    status=TradingPartnerStatus.ACTIVE.value,
                )
            )
            test_session.add(
                OrmWebhook(
                    id=webhook_id,
                    tenant_id=tenant_id,
                    name="Test Hook",
                    url=webhook_target_url,
                    active=True,
                )
            )
            await test_session.flush()
            test_session.add(
                OrmInboundRoute(
                    id=route_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    name="Test Route",
                    isa_sender_id="sender1",
                    isa_receiver_id="receiver1",
                    transaction_type="850",
                    processing_mode=ProcessingMode.TRANSFORM.value,
                    active=True,
                    webhook_id=webhook_id,
                    connection_type=EdiConnectionType.WEBHOOK.value,
                )
            )
            await test_session.flush()

            uow = create_edi_data_plane_uow(tenant_session=test_session, storage=transformer)
            await uow.edi_messages.save(
                EdiMessage(
                    id=trace_id,
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    sender_id="sender1",
                    receiver_id="receiver1",
                    direction=EdiDirection.INBOUND,
                    format_standard="X12",
                    transaction_type="850",
                    status=MessageStatus.TRANSFORMED,
                    edi_data="test_data",
                    replay_count=0,
                )
            )
            await uow.api_gateway_receipts.save(
                ApiGatewayReceipt(
                    id=f"api_{generate_random_hex(6)}",
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    payload={"payload": {"hello": "world"}},
                    status=MessageStatus.PENDING_DELIVERY,
                    webhook_url=webhook_target_url,
                    direction=EdiDirection.INBOUND,
                    transaction_type="850",
                )
            )
            await uow.commit()
            break

    registry = EdiDataPlaneRouteRegistry()
    uow_factory = _build_tenant_uow_factory(db_router, tenant_id=tenant_id, transformer=transformer)

    async def run_delivery(e: EdiDataPlaneEventMessage, uow_fact: _UowFactory) -> None:
        async with uow_fact() as uow:

            def single_uow_factory() -> contextlib.AbstractAsyncContextManager[
                DataPlaneUnitOfWorkPort
            ]:
                @contextlib.asynccontextmanager
                async def manager() -> AsyncIterator[DataPlaneUnitOfWorkPort]:
                    yield uow

                return manager()

            fake_publisher = InMemoryEventBus()
            await DeliveryRouterUseCase(single_uow_factory, fake_publisher).deliver(
                trace_id=e.trace_id, idempotency_key=e.idempotency_key
            )
            await uow.commit()

    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_SUCCESSFUL.value,
        direction=EdiDirection.INBOUND.value,
        factory=run_delivery,
    )

    dispatcher = EdiDataPlaneEventDispatcher(
        callback=lambda event: registry.route(event, uow_factory)
    )

    envelope = EventEnvelope(
        id="test-msg-2",
        source="test",
        tenant_id=tenant_id,
        idempotency_key="some_key_123",
        event_type=PipelineEventType.TRANSFORMATION_SUCCESSFUL.value,
        payload={"trace_id": trace_id, "direction": EdiDirection.INBOUND.value},
    )
    await dispatcher.handle(envelope.to_dict())

    async for test_session in db_router.get_shard_session("ucp_shard_1", "fake_dsn"):
        result = await test_session.execute(
            text("SELECT payload, event_type FROM outbox WHERE payload->>'trace_id' = :trace_id"),
            {"trace_id": trace_id},
        )
        outbox_events = result.mappings().all()

    delivery_commands = [
        e
        for e in outbox_events
        if e["event_type"] == PipelineEventType.EXECUTE_DELIVERY_COMMAND.value
    ]
    assert len(delivery_commands) == 1, "Expected EXECUTE_DELIVERY_COMMAND"
    payload = delivery_commands[0]["payload"]
    assert payload["strategy_type"] == "webhook_id"
    assert payload["partner_id"] == webhook_id


async def test_outbound_routing_state_machine_transition(
    db_router: TransactionalTestRouter,
) -> None:
    """
    Verifies that a TRANSFORMATION_REQUESTED (OUTBOUND) event received by the
    Orchestrator results in a COMPUTE_TRANSFORMATION_COMMAND being written to
    the outbox with the standard-agnostic EDI envelope headers resolved from
    the tenant's outbound route and linked EdiEnvelope.
    """
    tenant_id = f"ten_ob_{generate_random_hex(6)}"
    trace_id = f"trace_ob_{generate_random_hex(6)}"
    trading_partner_id = f"tp_{generate_random_hex(6)}"
    local_profile_id = f"lap_{generate_random_hex(6)}"
    as2_connection_id = f"as2c_{generate_random_hex(6)}"
    envelope_id = f"edi_env_{generate_random_hex(6)}"
    outbound_route_id = f"ob_route_{generate_random_hex(6)}"
    transformer = BotsTransformerAdapter()

    await _seed_global_tenant(db_router, tenant_id=tenant_id, slug=f"ob-{generate_random_hex(6)}")

    async with contextlib.aclosing(
        db_router.get_shard_session("ucp_shard_1", "fake_dsn")
    ) as session_gen:
        async for test_session in session_gen:
            await test_session.execute(
                text("SELECT set_config('platform.current_tenant_id', :tenant_id, true)"),
                {"tenant_id": tenant_id},
            )
            # Replicated Data Plane config models (read-only via runtime repos; seeded via typed ORM)
            test_session.add(
                OrmTradingPartner(
                    id=trading_partner_id,
                    tenant_id=tenant_id,
                    name="Test Trading Partner",
                    status=TradingPartnerStatus.ACTIVE.value,
                )
            )
            test_session.add(
                OrmLocalAs2Profile(
                    id=local_profile_id,
                    tenant_id=tenant_id,
                    name="Test Local AS2",
                    as2_id="LOCAL_AS2",
                    environment=PartnerEnvironment.PROD.value,
                    is_default=True,
                    public_cert_pem="-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----",
                    private_key_vault_ref="vault://test/local_key",
                    active=True,
                )
            )
            await test_session.flush()
            test_session.add(
                OrmAs2Connection(
                    id=as2_connection_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    local_profile_id=local_profile_id,
                    name="Test AS2 Connection",
                    environment=PartnerEnvironment.PROD.value,
                    remote_as2_id="PARTNER_AS2",
                    remote_url="https://as2.example.com",
                    active=True,
                )
            )
            test_session.add(
                OrmEdiEnvelope(
                    id=envelope_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    name="Test Envelope",
                    standard=EdiEnvelopeStandard.X12.value,
                    version="005010",
                    usage_indicator=EdiUsageIndicator.PRODUCTION.value,
                    interchange_sender_qualifier="ZZ",
                    interchange_sender_id="SENDER01",
                    interchange_receiver_qualifier="ZZ",
                    interchange_receiver_id="RECEIVER01",
                    gs_sender_id="GS_SENDER",
                    gs_receiver_id="GS_RECV",
                )
            )
            await test_session.flush()
            test_session.add(
                OrmOutboundRoute(
                    id=outbound_route_id,
                    tenant_id=tenant_id,
                    name="Test Outbound Route",
                    trading_partner_id=trading_partner_id,
                    transaction_type="850",
                    edi_envelope_id=envelope_id,
                    active=True,
                    connection_type=EdiConnectionType.AS2.value,
                    as2_connection_id=as2_connection_id,
                )
            )
            await test_session.flush()

            uow = create_edi_data_plane_uow(tenant_session=test_session, storage=transformer)
            await uow.edi_jsons.save(
                EdiJson(
                    id=f"json_{generate_random_hex(6)}",
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    trading_partner_id=trading_partner_id,
                    direction=EdiDirection.OUTBOUND,
                    transaction_type="850",
                    status=MessageStatus.PENDING,
                    payload={"PO1": {"PO101": "1"}},
                )
            )
            await uow.commit()
            break

    registry = EdiDataPlaneRouteRegistry()
    settings = get_settings()
    uow_factory = _build_tenant_uow_factory(db_router, tenant_id=tenant_id, transformer=transformer)

    async def run_outbound(e: EdiDataPlaneEventMessage, uow_fact: _UowFactory) -> None:
        fake_publisher = InMemoryEventBus()
        await DispatchOutboundTransformUseCase(
            uow_fact, transformer, settings, fake_publisher
        ).execute(e.trace_id, idempotency_key=e.idempotency_key)

    registry.register(
        event_type=PipelineEventType.TRANSFORMATION_REQUESTED.value,
        direction=EdiDirection.OUTBOUND.value,
        factory=run_outbound,
    )

    dispatcher = EdiDataPlaneEventDispatcher(
        callback=lambda event: registry.route(event, uow_factory)
    )

    envelope = EventEnvelope(
        id="test-ob-msg-1",
        source="test",
        tenant_id=tenant_id,
        idempotency_key=f"idemp_{generate_random_hex(8)}",
        event_type=PipelineEventType.TRANSFORMATION_REQUESTED.value,
        payload={"trace_id": trace_id, "direction": EdiDirection.OUTBOUND.value},
    )
    await dispatcher.handle(envelope.to_dict())

    async for test_session in db_router.get_shard_session("ucp_shard_1", "fake_dsn"):
        result = await test_session.execute(
            text("SELECT payload, event_type FROM outbox WHERE payload->>'trace_id' = :trace_id"),
            {"trace_id": trace_id},
        )
        outbox_events = result.mappings().all()

    compute_commands = [
        e
        for e in outbox_events
        if e["event_type"] == PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value
    ]
    assert len(compute_commands) == 1, "Expected exactly 1 COMPUTE_TRANSFORMATION_COMMAND in outbox"

    payload = compute_commands[0]["payload"]
    assert payload["direction"] == EdiDirection.OUTBOUND.value
    assert payload["standard"] == EdiStandard.X12.value
    assert payload["version"] == "005010"
    assert payload["interchange_sender_id"] == "SENDER01"
    assert payload["interchange_receiver_id"] == "RECEIVER01"
    assert payload["gs_sender_id"] == "GS_SENDER"
    assert payload["gs_receiver_id"] == "GS_RECV"
    assert payload["usage_indicator"] == EdiUsageIndicator.PRODUCTION.value
    assert payload["tenant_id"] == tenant_id
    assert payload["trace_id"] == trace_id
