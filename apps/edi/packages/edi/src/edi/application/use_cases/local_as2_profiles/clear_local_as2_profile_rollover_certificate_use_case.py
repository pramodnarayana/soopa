"""Use Case for clearing a Local AS2 Profile's rollover certificate after partners cut over."""

from __future__ import annotations

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import EdiError, LocalAs2ProfileNotFoundEdiError
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class ClearLocalAs2ProfileRolloverCertificateUseCase:
    """Clears rollover slots and schedules post-commit deletion of the retired private key."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        secret_store: SecretStorePort,
    ) -> None:
        self._uow = uow
        self._secret_store = secret_store

    async def execute(
        self,
        tenant_id: str,
        profile_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> Result[LocalAs2Profile, EdiError]:
        profile = await self._uow.local_as2_profiles.get_by_id(tenant_id, profile_id)
        if profile is None:
            return Result.fail(LocalAs2ProfileNotFoundEdiError.for_id(profile_id, tenant_id))

        retired_vault_ref = profile.clear_rollover_certificate(idempotency_key=idempotency_key)
        await self._uow.local_as2_profiles.save(profile)

        if retired_vault_ref:
            ref_to_delete = retired_vault_ref

            async def _cleanup_rollover_secret_post_commit() -> None:
                try:
                    await self._secret_store.delete_secret(ref_to_delete)
                except Exception:
                    logger.exception(
                        "local_as2_profile_rollover_secret_cleanup_failed",
                        tenant_id=tenant_id,
                        profile_id=profile_id,
                        vault_ref=ref_to_delete,
                    )

            self._uow.add_post_commit_hook(_cleanup_rollover_secret_post_commit)

        logger.info(
            "local_as2_profile_rollover_cleared",
            tenant_id=tenant_id,
            profile_id=profile_id,
        )
        return Result.ok(profile)
