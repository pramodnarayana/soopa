"""Reactive Platform Event Use Case that initializes AS2 stations for EDI tenants.

Consumes UCP lifecycle events (`app.subscribed` and `tenant.provisioned`) over the
centralized PostgreSQL Pub/Sub transport (`db://`) so headless and API-onboarded
tenants receive ready-to-use `PROD` and `TEST` Local AS2 Stations without ever opening
the dashboard UI.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.application.use_cases.local_as2_profiles.initialize_local_as2_stations_use_case import (
    InitializeLocalAs2StationsCmd,
    InitializeLocalAs2StationsUseCase,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.exceptions import EdiError
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class PlatformSubscriptionEventType(StrEnum):
    APP_SUBSCRIBED = "app.subscribed"
    TENANT_PROVISIONED = "tenant.provisioned"


@dataclass(frozen=True)
class EdiSubscriptionEventCmd:
    """Normalized platform lifecycle event indicating a tenant may have gained EDI access."""

    event_type: str
    tenant_id: str
    app_slug: str | None = None
    subscriptions: tuple[str, ...] = ()
    idempotency_key: str | None = None


class HandleEdiAppSubscribedUseCase:
    """Initializes PROD + TEST Local AS2 Stations whenever a tenant subscribes to EDI."""

    def __init__(
        self,
        uow_factory: Callable[[], AbstractAsyncContextManager[ControlPlaneUnitOfWorkPort]],
        certificate_generator: CertificateGeneratorPort,
        certificate_inspector: CertificateInspectorPort,
        secret_store: SecretStorePort,
        tenant_slug_resolver: TenantSlugResolverPort,
    ) -> None:
        self._uow_factory = uow_factory
        self._certificate_generator = certificate_generator
        self._certificate_inspector = certificate_inspector
        self._secret_store = secret_store
        self._tenant_slug_resolver = tenant_slug_resolver

    @staticmethod
    def _targets_edi(cmd: EdiSubscriptionEventCmd) -> bool:
        if cmd.event_type == PlatformSubscriptionEventType.APP_SUBSCRIBED.value:
            return bool(cmd.app_slug and cmd.app_slug.strip().lower() == EDI_CONFIG_APP_ID)

        if cmd.event_type == PlatformSubscriptionEventType.TENANT_PROVISIONED.value:
            return any(sub.strip().lower() == EDI_CONFIG_APP_ID for sub in cmd.subscriptions)

        return False

    async def execute(
        self,
        cmd: EdiSubscriptionEventCmd,
    ) -> Result[tuple[LocalAs2Profile, ...], EdiError]:
        if not cmd.tenant_id or not self._targets_edi(cmd):
            return Result.ok(())

        async with self._uow_factory() as uow, uow:
            initializer = InitializeLocalAs2StationsUseCase(
                uow=uow,
                certificate_generator=self._certificate_generator,
                certificate_inspector=self._certificate_inspector,
                secret_store=self._secret_store,
                tenant_slug_resolver=self._tenant_slug_resolver,
            )
            res = await initializer.execute(
                InitializeLocalAs2StationsCmd(tenant_id=cmd.tenant_id),
                idempotency_key=cmd.idempotency_key,
            )
            if res.is_err:
                err = res.unwrap_err()
                logger.error(
                    "edi_subscription_as2_provisioning_failed",
                    tenant_id=cmd.tenant_id,
                    event_type=cmd.event_type,
                    error_code=err.code.value,
                    reason=err.message,
                )
                return Result.fail(err)
            stations = res.unwrap()
            await uow.commit()

        logger.info(
            "edi_subscription_as2_stations_provisioned",
            tenant_id=cmd.tenant_id,
            event_type=cmd.event_type,
            prod_profile_id=stations[0].id,
            test_profile_id=stations[1].id,
        )
        return Result.ok(stations)
