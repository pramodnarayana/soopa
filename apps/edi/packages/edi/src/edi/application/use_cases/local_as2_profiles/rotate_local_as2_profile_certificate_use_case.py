"""Use Case for zero-downtime certificate rotation on a tenant Local AS2 Profile."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.config.constants import SecretCategory
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    InvalidCertificateActionEdiError,
    LocalAs2ProfileNotFoundEdiError,
    MissingCertificateEdiError,
)
from edi.domain.partner.as2.enums import CertificateRotationAction
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class RotateLocalAs2ProfileCertCmd:
    action: str
    public_cert_pem: str | None = None
    private_key_pem: str | None = None


class RotateLocalAs2ProfileCertificateUseCase:
    """Rotates the active keypair of a LocalAs2Profile while preserving the previous key in rollover."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        certificate_generator: CertificateGeneratorPort,
        certificate_inspector: CertificateInspectorPort,
        secret_store: SecretStorePort,
    ) -> None:
        self._uow = uow
        self._certificate_generator = certificate_generator
        self._certificate_inspector = certificate_inspector
        self._secret_store = secret_store

    def _resolve_rotation_keypair(
        self, as2_id: str, cmd: RotateLocalAs2ProfileCertCmd
    ) -> Result[tuple[CertificateRotationAction, str, bytes], EdiError]:
        try:
            action = CertificateRotationAction(cmd.action.strip().lower())
        except ValueError:
            return Result.fail(InvalidCertificateActionEdiError.for_action(cmd.action))

        if action == CertificateRotationAction.GENERATE:
            private_key_bytes, public_cert_bytes = (
                self._certificate_generator.generate_self_signed_cert(common_name=as2_id)
            )
            return Result.ok((action, public_cert_bytes.decode("utf-8"), private_key_bytes))

        if not cmd.public_cert_pem or not cmd.private_key_pem:
            return Result.fail(
                MissingCertificateEdiError.with_message(
                    "Both public_cert_pem and private_key_pem are required for upload."
                )
            )
        return Result.ok((action, cmd.public_cert_pem.strip(), cmd.private_key_pem.encode("utf-8")))

    def _schedule_displaced_secret_cleanup(
        self, retired_prev_vault_ref: str | None, new_vault_ref: str
    ) -> None:
        if not retired_prev_vault_ref or retired_prev_vault_ref == new_vault_ref:
            return
        ref_to_delete = retired_prev_vault_ref

        async def _cleanup_displaced_secret() -> None:
            await self._safe_delete_secret(ref_to_delete)

        self._uow.add_post_commit_hook(_cleanup_displaced_secret)

    async def execute(
        self,
        tenant_id: str,
        profile_id: str,
        cmd: RotateLocalAs2ProfileCertCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiError]:
        profile = await self._uow.local_as2_profiles.get_by_id(tenant_id, profile_id)
        if profile is None:
            return Result.fail(LocalAs2ProfileNotFoundEdiError.for_id(profile_id, tenant_id))

        keypair_res = self._resolve_rotation_keypair(profile.as2_id, cmd)
        if keypair_res.is_err:
            return Result.fail(keypair_res.unwrap_err())
        action, public_cert_pem, private_key_bytes = keypair_res.unwrap()

        inspect_res = self._certificate_inspector.validate_keypair_match(
            public_cert_pem, private_key_bytes
        )
        if inspect_res.is_err:
            return Result.fail(inspect_res.unwrap_err())
        cert_meta = inspect_res.unwrap()

        retired_prev_vault_ref = profile.prev_private_key_vault_ref
        new_vault_ref: str | None = None
        try:
            new_vault_ref = await self._secret_store.store_private_key(
                private_key_pem=private_key_bytes,
                category=SecretCategory.AS2_KEY,
            )
            rot_res = profile.rotate_certificate(
                public_cert_pem=public_cert_pem,
                private_key_vault_ref=new_vault_ref,
                cert_metadata=cert_meta,
                idempotency_key=idempotency_key,
            )
            if rot_res.is_err:
                await self._safe_delete_secret(new_vault_ref)
                return Result.fail(rot_res.unwrap_err())

            await self._uow.local_as2_profiles.save(profile)
        except Exception:
            if new_vault_ref:
                await self._safe_delete_secret(new_vault_ref)
            logger.exception(
                "local_as2_profile_cert_rotation_failed",
                tenant_id=tenant_id,
                profile_id=profile_id,
            )
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.INTERNAL_ERROR,
                    message="Failed to rotate Local AS2 profile certificate.",
                )
            )

        # Defer deletion of the displaced rollover key strictly until AFTER DB commit succeeds
        self._schedule_displaced_secret_cleanup(retired_prev_vault_ref, new_vault_ref)

        logger.info(
            "local_as2_profile_cert_rotated",
            tenant_id=tenant_id,
            profile_id=profile.id,
            action=action.value,
            new_fingerprint=profile.cert_fingerprint_sha256,
        )
        return Result.ok(profile)

    async def _safe_delete_secret(self, vault_ref: str) -> None:
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception("local_as2_profile_secret_cleanup_failed", vault_ref=vault_ref)
