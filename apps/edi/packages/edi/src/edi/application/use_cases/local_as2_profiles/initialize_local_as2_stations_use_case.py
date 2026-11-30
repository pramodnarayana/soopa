"""Atomic Multi-Environment Initialization Use Case for a tenant's AS2 Stations.

Initializes BOTH the Production (`PROD`) and Test (`TEST`) Local AS2 Stations within
a single Control Plane Unit of Work transaction, with compensating Vault cleanup if
the second station fails after the first generated a new private key.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.application.use_cases.local_as2_profiles.provision_local_as2_profile_use_case import (
    ProvisionLocalAs2ProfileCmd,
    ProvisionLocalAs2ProfileUseCase,
)
from edi.domain.exceptions import EdiError
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class InitializeLocalAs2StationsCmd:
    """Command to idempotently initialize both Production and Test AS2 stations."""

    tenant_id: str
    tenant_slug: str | None = None


class InitializeLocalAs2StationsUseCase:
    """Idempotently initializes both PROD and TEST Local AS2 stations atomically."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        certificate_generator: CertificateGeneratorPort,
        certificate_inspector: CertificateInspectorPort,
        secret_store: SecretStorePort,
        tenant_slug_resolver: TenantSlugResolverPort | None = None,
    ) -> None:
        self._secret_store = secret_store
        self._single_provisioner = ProvisionLocalAs2ProfileUseCase(
            uow=uow,
            certificate_generator=certificate_generator,
            certificate_inspector=certificate_inspector,
            secret_store=secret_store,
            tenant_slug_resolver=tenant_slug_resolver,
        )

    async def execute(
        self,
        cmd: InitializeLocalAs2StationsCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[tuple[LocalAs2Profile, LocalAs2Profile], EdiError]:
        prod_key = f"{idempotency_key}:prod" if idempotency_key else None
        test_key = f"{idempotency_key}:test" if idempotency_key else None

        prod_res = await self._single_provisioner.execute_with_status(
            ProvisionLocalAs2ProfileCmd(
                tenant_id=cmd.tenant_id,
                environment=PartnerEnvironment.PROD,
                tenant_slug=cmd.tenant_slug,
            ),
            idempotency_key=prod_key,
        )
        if prod_res.is_err:
            return Result.fail(prod_res.unwrap_err())
        prod_profile, prod_created = prod_res.unwrap()

        try:
            test_res = await self._single_provisioner.execute_with_status(
                ProvisionLocalAs2ProfileCmd(
                    tenant_id=cmd.tenant_id,
                    environment=PartnerEnvironment.TEST,
                    tenant_slug=cmd.tenant_slug,
                ),
                idempotency_key=test_key,
            )
        except Exception:
            if prod_created and prod_profile.private_key_vault_ref:
                await self._safe_delete_secret(prod_profile.private_key_vault_ref)
            raise

        if test_res.is_err:
            if prod_created and prod_profile.private_key_vault_ref:
                await self._safe_delete_secret(prod_profile.private_key_vault_ref)
            return Result.fail(test_res.unwrap_err())

        test_profile, test_created = test_res.unwrap()
        logger.info(
            "local_as2_stations_initialized",
            tenant_id=cmd.tenant_id,
            prod_profile_id=prod_profile.id,
            prod_created=prod_created,
            test_profile_id=test_profile.id,
            test_created=test_created,
        )
        return Result.ok((prod_profile, test_profile))

    async def _safe_delete_secret(self, vault_ref: str) -> None:
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception(
                "local_as2_stations_orphan_secret_cleanup_failed",
                vault_ref=vault_ref,
            )
