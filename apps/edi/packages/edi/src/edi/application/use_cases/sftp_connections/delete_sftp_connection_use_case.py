"""Use Case for deleting a non-referenced SftpConnection aggregate."""

from __future__ import annotations

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    SftpConnectionInUseEdiError,
    SftpConnectionNotFoundEdiError,
)
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeleteSftpConnectionUseCase:
    """Soft-deletes an unused SftpConnection and schedules post-commit vault secret cleanup."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        secret_store: SecretStorePort | None = None,
    ) -> None:
        self._uow = uow
        self._secret_store = secret_store

    async def execute(
        self,
        tenant_id: str,
        connection_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> Result[None, EdiError]:
        connection = await self._uow.sftp_connections.get_by_id(tenant_id, connection_id)
        if connection is None:
            return Result.fail(SftpConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        if await self._uow.sftp_connections.is_referenced_by_routes(tenant_id, connection_id):
            return Result.fail(SftpConnectionInUseEdiError.for_id(connection_id, tenant_id))

        vault_ref = connection.credentials_vault_ref
        connection.mark_deleted(idempotency_key=idempotency_key)
        await self._uow.sftp_connections.delete(connection)

        if vault_ref and self._secret_store is not None:
            secret_store = self._secret_store

            async def _cleanup_secret_post_commit() -> None:
                try:
                    await secret_store.delete_secret(vault_ref)
                except Exception:
                    logger.exception(
                        "sftp_connection_delete_secret_cleanup_failed",
                        tenant_id=tenant_id,
                        sftp_connection_id=connection_id,
                        vault_ref=vault_ref,
                    )

            self._uow.add_post_commit_hook(_cleanup_secret_post_commit)

        logger.info(
            "sftp_connection_deleted",
            tenant_id=tenant_id,
            sftp_connection_id=connection_id,
        )
        return Result.ok(None)
