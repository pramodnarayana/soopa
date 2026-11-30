"""Use Case for deleting a non-referenced tenant Local AS2 Profile."""

from __future__ import annotations

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    LocalAs2ProfileInUseEdiError,
    LocalAs2ProfileNotFoundEdiError,
)
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeleteLocalAs2ProfileUseCase:
    """Soft-deletes a LocalAs2Profile if unused and schedules post-commit vault secret cleanup."""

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
    ) -> Result[None, EdiError]:
        profile = await self._uow.local_as2_profiles.get_by_id(tenant_id, profile_id)
        if profile is None:
            return Result.fail(LocalAs2ProfileNotFoundEdiError.for_id(profile_id, tenant_id))

        if await self._uow.local_as2_profiles.is_referenced_by_connections(tenant_id, profile_id):
            return Result.fail(LocalAs2ProfileInUseEdiError.for_id(profile_id, tenant_id))

        vault_refs = tuple(
            ref
            for ref in (profile.private_key_vault_ref, profile.prev_private_key_vault_ref)
            if ref
        )
        profile.mark_deleted(idempotency_key=idempotency_key)
        await self._uow.local_as2_profiles.delete(profile)

        if vault_refs:

            async def _cleanup_secrets_post_commit() -> None:
                for ref in vault_refs:
                    try:
                        await self._secret_store.delete_secret(ref)
                    except Exception:
                        logger.exception(
                            "local_as2_profile_delete_secret_cleanup_failed",
                            tenant_id=tenant_id,
                            profile_id=profile_id,
                            vault_ref=ref,
                        )

            self._uow.add_post_commit_hook(_cleanup_secrets_post_commit)

        logger.info(
            "local_as2_profile_deleted",
            tenant_id=tenant_id,
            profile_id=profile_id,
        )
        return Result.ok(None)
