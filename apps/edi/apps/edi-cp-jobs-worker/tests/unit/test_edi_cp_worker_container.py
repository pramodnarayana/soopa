"""Unit tests for EDI Control Plane Jobs Worker wiring and platform event translation."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from edi.adapters.outbound.security.certificates import (
    CryptographyCertificateGeneratorAdapter,
    CryptographyCertificateInspectorAdapter,
)
from edi.application.use_cases.local_as2_profiles.handle_edi_app_subscribed_use_case import (
    HandleEdiAppSubscribedUseCase,
    PlatformSubscriptionEventType,
)
from edi.domain.enums import EdiOutboxSource
from edi.domain.partner.enums import PartnerEnvironment
from edi.testing.fakes.api_fakes import FakeControlPlaneUnitOfWork, FakeTenantSlugResolver
from edi.testing.fakes.pipeline_fakes import FakeVault
from outbox.adapters.inbound.outbox_drain_relay import OutboxDrainRelay
from outbox.testing.fakes import FakeOutboxPublisher, FakeOutboxRepository

from edi_cp_jobs_worker.adapters.inbound.events.platform_subscription_event_handler import (
    EdiPlatformSubscriptionEventHandler,
)
from edi_cp_jobs_worker.bootstrap.container import WorkerContainer


@pytest.mark.asyncio
async def test_edi_cp_worker_container_wires_outbox_drain_relay() -> None:
    container = WorkerContainer()
    try:
        container._wire_outbox_relay(FakeOutboxRepository(), FakeOutboxPublisher())
        assert isinstance(container.cp_outbox_relay, OutboxDrainRelay)
        assert container.cp_outbox_relay.relay_name == EdiOutboxSource.EDI_CONTROL_PLANE.value
    finally:
        await container.dispose()


@pytest.mark.asyncio
async def test_platform_subscription_event_handler_initializes_as2_stations() -> None:
    uow = FakeControlPlaneUnitOfWork()
    vault = FakeVault()
    slug_resolver = FakeTenantSlugResolver()
    slug_resolver.register("ten_sub_1", "northstar")

    @asynccontextmanager
    async def _uow_factory() -> AsyncIterator[FakeControlPlaneUnitOfWork]:
        yield uow

    use_case = HandleEdiAppSubscribedUseCase(
        uow_factory=_uow_factory,
        certificate_generator=CryptographyCertificateGeneratorAdapter(),
        certificate_inspector=CryptographyCertificateInspectorAdapter(),
        secret_store=vault,
        tenant_slug_resolver=slug_resolver,
    )
    handler = EdiPlatformSubscriptionEventHandler(use_case)

    await handler.handle(
        {
            "id": "evt_123",
            "event_type": PlatformSubscriptionEventType.APP_SUBSCRIBED.value,
            "tenant_id": "ten_sub_1",
            "payload": {
                "tenant_id": "ten_sub_1",
                "app_id": "app_opaque_id",
                "app_slug": "edi",
            },
        }
    )

    profiles = list(uow.local_as2_profiles.profiles.values())
    assert len(profiles) == 2
    assert {p.environment for p in profiles} == {
        PartnerEnvironment.PROD,
        PartnerEnvironment.TEST,
    }
