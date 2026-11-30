"""Idempotent Provisioning Use Case for a tenant's Local AS2 Profile."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.config.constants import SecretCategory
from edi.domain.exceptions import EdiError, EdiErrorCode, EdiPartnerError
from edi.domain.partner.as2.local_profile import LocalAs2Profile, derive_default_as2_id
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ProvisionLocalAs2ProfileCmd:
    tenant_id: str
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    tenant_slug: str | None = None


class ProvisionLocalAs2ProfileUseCase:
    """Idempotently provisions a tenant's primary LocalAs2Profile for an environment."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        certificate_generator: CertificateGeneratorPort,
        certificate_inspector: CertificateInspectorPort,
        secret_store: SecretStorePort,
        tenant_slug_resolver: TenantSlugResolverPort | None = None,
    ) -> None:
        self._uow = uow
        self._certificate_generator = certificate_generator
        self._certificate_inspector = certificate_inspector
        self._secret_store = secret_store
        self._tenant_slug_resolver = tenant_slug_resolver

    async def execute(
        self,
        cmd: ProvisionLocalAs2ProfileCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiError]:
        res = await self.execute_with_status(cmd, idempotency_key=idempotency_key)
        if res.is_err:
            return Result.fail(res.unwrap_err())
        profile, _newly_created = res.unwrap()
        return Result.ok(profile)

    async def execute_with_status(
        self,
        cmd: ProvisionLocalAs2ProfileCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[tuple[LocalAs2Profile, bool], EdiError]:
        existing = await self._uow.local_as2_profiles.get_default(
            cmd.tenant_id, environment=cmd.environment
        )
        if existing is not None:
            return Result.ok((existing, False))

        slug = cmd.tenant_slug
        if not slug and self._tenant_slug_resolver is not None:
            slug = await self._tenant_slug_resolver.get_slug_by_tenant_id(cmd.tenant_id)
        effective_slug = slug or cmd.tenant_id

        as2_id = derive_default_as2_id(effective_slug, cmd.environment)
        if await self._uow.local_as2_profiles.get_by_as2_id(cmd.tenant_id, as2_id) is not None:
            as2_id = f"{as2_id}_{cmd.environment.value}"

        profile_name = (
            "Production AS2 Station"
            if cmd.environment == PartnerEnvironment.PROD
            else "Test AS2 Station"
        )

        private_key_bytes, public_cert_bytes = (
            self._certificate_generator.generate_self_signed_cert(common_name=as2_id)
        )
        public_cert_pem = public_cert_bytes.decode("utf-8")
        inspect_res = self._certificate_inspector.inspect_pem_certificate(public_cert_pem)
        if inspect_res.is_err:
            return Result.fail(inspect_res.unwrap_err())
        cert_meta = inspect_res.unwrap()

        private_key_vault_ref: str | None = None
        try:
            private_key_vault_ref = await self._secret_store.store_private_key(
                private_key_pem=private_key_bytes,
                category=SecretCategory.AS2_KEY,
            )
            create_res = LocalAs2Profile.create(
                tenant_id=cmd.tenant_id,
                name=profile_name,
                as2_id=as2_id,
                public_cert_pem=public_cert_pem,
                private_key_vault_ref=private_key_vault_ref,
                cert_metadata=cert_meta,
                environment=cmd.environment,
                is_default=True,
                active=True,
                idempotency_key=idempotency_key,
            )
            if create_res.is_err:
                await self._safe_delete_secret(private_key_vault_ref)
                return Result.fail(create_res.unwrap_err())

            profile = create_res.unwrap()
            try:
                await self._uow.local_as2_profiles.save(profile)
            except DuplicateEntityError:
                await self._safe_delete_secret(private_key_vault_ref)
                winner = await self._uow.local_as2_profiles.get_default(
                    cmd.tenant_id, environment=cmd.environment
                )
                if winner is not None:
                    logger.info(
                        "local_as2_profile_provision_race_resolved",
                        tenant_id=cmd.tenant_id,
                        profile_id=winner.id,
                    )
                    return Result.ok((winner, False))
                return Result.fail(
                    EdiPartnerError(
                        code=EdiErrorCode.LOCAL_AS2_PROFILE_ALREADY_EXISTS,
                        message="Local AS2 profile was provisioned concurrently.",
                    )
                )
        except Exception:
            if private_key_vault_ref:
                await self._safe_delete_secret(private_key_vault_ref)
            logger.exception(
                "local_as2_profile_provision_failed",
                tenant_id=cmd.tenant_id,
                environment=cmd.environment.value,
            )
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.INTERNAL_ERROR,
                    message="Failed to provision Local AS2 profile.",
                )
            )

        logger.info(
            "local_as2_profile_provisioned",
            tenant_id=cmd.tenant_id,
            profile_id=profile.id,
            as2_id=profile.as2_id,
            environment=profile.environment.value,
        )
        return Result.ok((profile, True))

    async def _safe_delete_secret(self, vault_ref: str) -> None:
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception("local_as2_profile_orphan_secret_cleanup_failed", vault_ref=vault_ref)
