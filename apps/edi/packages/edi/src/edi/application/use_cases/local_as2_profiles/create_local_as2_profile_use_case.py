"""Use Case for creating an additional tenant-owned Local AS2 Profile (e.g., TEST station)."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.config.constants import SecretCategory
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    LocalAs2ProfileAlreadyExistsEdiError,
    MissingCertificateEdiError,
)
from edi.domain.partner.as2.local_profile import LocalAs2Profile, derive_default_as2_id
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateLocalAs2ProfileCmd:
    name: str
    environment: PartnerEnvironment = PartnerEnvironment.TEST
    as2_id: str | None = None
    is_default: bool = False
    public_cert_pem: str | None = None
    private_key_pem: str | None = None


class CreateLocalAs2ProfileUseCase:
    """Creates a new Local AS2 Profile (auto-generating X.509 keys unless uploaded)."""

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

    def _resolve_keypair(
        self, as2_id: str, cmd: CreateLocalAs2ProfileCmd
    ) -> Result[tuple[str, bytes], EdiError]:
        if cmd.public_cert_pem or cmd.private_key_pem:
            if not cmd.public_cert_pem or not cmd.private_key_pem:
                return Result.fail(
                    MissingCertificateEdiError.with_message(
                        "Both public_cert_pem and private_key_pem must be supplied together."
                    )
                )
            return Result.ok((cmd.public_cert_pem.strip(), cmd.private_key_pem.encode("utf-8")))
        private_key_bytes, public_cert_bytes = (
            self._certificate_generator.generate_self_signed_cert(common_name=as2_id)
        )
        return Result.ok((public_cert_bytes.decode("utf-8"), private_key_bytes))

    async def _demote_current_default_if_needed(
        self, tenant_id: str, environment: PartnerEnvironment, is_default: bool
    ) -> None:
        if not is_default:
            return
        prev_default = await self._uow.local_as2_profiles.get_default(
            tenant_id, environment=environment
        )
        if prev_default is not None and prev_default.update(is_default=False).is_ok:
            await self._uow.local_as2_profiles.save(prev_default)

    async def execute(
        self,
        tenant_id: str,
        cmd: CreateLocalAs2ProfileCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiError]:
        as2_id = cmd.as2_id.strip() if cmd.as2_id and cmd.as2_id.strip() else None
        if not as2_id:
            slug = (
                await self._tenant_slug_resolver.get_slug_by_tenant_id(tenant_id)
                if self._tenant_slug_resolver
                else None
            )
            as2_id = derive_default_as2_id(slug or tenant_id, cmd.environment)

        if await self._uow.local_as2_profiles.get_by_as2_id(tenant_id, as2_id) is not None:
            return Result.fail(LocalAs2ProfileAlreadyExistsEdiError.for_as2_id(as2_id, tenant_id))

        keypair_res = self._resolve_keypair(as2_id, cmd)
        if keypair_res.is_err:
            return Result.fail(keypair_res.unwrap_err())
        public_cert_pem, private_key_bytes = keypair_res.unwrap()

        inspect_res = self._certificate_inspector.validate_keypair_match(
            public_cert_pem, private_key_bytes
        )
        if inspect_res.is_err:
            return Result.fail(inspect_res.unwrap_err())
        cert_meta = inspect_res.unwrap()

        private_key_vault_ref: str | None = None
        try:
            private_key_vault_ref = await self._secret_store.store_private_key(
                private_key_pem=private_key_bytes,
                category=SecretCategory.AS2_KEY,
            )
            await self._demote_current_default_if_needed(tenant_id, cmd.environment, cmd.is_default)
            create_res = LocalAs2Profile.create(
                tenant_id=tenant_id,
                name=cmd.name,
                as2_id=as2_id,
                public_cert_pem=public_cert_pem,
                private_key_vault_ref=private_key_vault_ref,
                cert_metadata=cert_meta,
                environment=cmd.environment,
                is_default=cmd.is_default,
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
                return Result.fail(
                    LocalAs2ProfileAlreadyExistsEdiError.for_as2_id(as2_id, tenant_id)
                )
        except Exception:
            if private_key_vault_ref:
                await self._safe_delete_secret(private_key_vault_ref)
            logger.exception(
                "local_as2_profile_create_failed",
                tenant_id=tenant_id,
                as2_id=as2_id,
            )
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.INTERNAL_ERROR,
                    message="Failed to create Local AS2 profile.",
                )
            )

        logger.info(
            "local_as2_profile_created",
            tenant_id=tenant_id,
            profile_id=profile.id,
            as2_id=profile.as2_id,
            environment=profile.environment.value,
        )
        return Result.ok(profile)

    async def _safe_delete_secret(self, vault_ref: str) -> None:
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception("local_as2_profile_orphan_secret_cleanup_failed", vault_ref=vault_ref)
