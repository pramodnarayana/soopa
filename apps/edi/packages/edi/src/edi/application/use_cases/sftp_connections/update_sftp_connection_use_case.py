"""Use Case for updating an existing SftpConnection aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from security.ports.cipher_port import CipherPort
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.config.constants import SecretCategory
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    EdiValidationError,
    SftpConnectionNotFoundEdiError,
)
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.partner.sftp.connection import SftpConnection
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateSftpConnectionCmd:
    """Command DTO for updating an SFTP connection — NEVER accepts raw vault references."""

    name: str | UnsetType = UNSET
    environment: PartnerEnvironment | UnsetType = UNSET
    host: str | UnsetType = UNSET
    port: int | UnsetType = UNSET
    username: str | UnsetType = UNSET
    host_key: str | None | UnsetType = UNSET
    inbound_remote_path: str | None | UnsetType = UNSET
    outbound_remote_path: str | None | UnsetType = UNSET
    password: str | None | UnsetType = UNSET
    private_key_pem: str | None | UnsetType = UNSET
    active: bool | UnsetType = UNSET


class UpdateSftpConnectionUseCase:
    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        field_encryption: CipherPort | None = None,
        secret_store: SecretStorePort | None = None,
    ) -> None:
        self._uow = uow
        self._field_encryption = field_encryption
        self._secret_store = secret_store

    def _resolve_password(
        self, cmd: UpdateSftpConnectionCmd
    ) -> Result[str | None | UnsetType, EdiError]:
        if isinstance(cmd.password, UnsetType):
            return Result.ok(UNSET)
        if not cmd.password or not cmd.password.strip():
            return Result.ok(None)
        if self._field_encryption is None:
            return Result.fail(
                EdiValidationError.with_message(
                    "Field encryption adapter is required when updating an SFTP password."
                )
            )
        return Result.ok(self._field_encryption.encrypt_str(cmd.password))

    async def _resolve_vault_ref(
        self, cmd: UpdateSftpConnectionCmd
    ) -> Result[tuple[str | None | UnsetType, str | None], EdiError]:
        if isinstance(cmd.private_key_pem, UnsetType):
            return Result.ok((UNSET, None))
        if not cmd.private_key_pem or not cmd.private_key_pem.strip():
            return Result.ok((None, None))
        if self._secret_store is None:
            return Result.fail(
                EdiValidationError.with_message(
                    "Secret store is required when updating an SFTP SSH private key."
                )
            )
        new_ref = await self._secret_store.store_private_key(
            private_key_pem=cmd.private_key_pem.strip().encode("utf-8"),
            category=SecretCategory.CREDENTIAL,
        )
        return Result.ok((new_ref, new_ref))

    def _schedule_retired_secret_cleanup(
        self, previous_vault_ref: str | None, current_vault_ref: str | None
    ) -> None:
        if not previous_vault_ref or previous_vault_ref == current_vault_ref:
            return
        if self._secret_store is None:
            return
        ref_to_delete = previous_vault_ref

        async def _cleanup_retired_secret() -> None:
            await self._safe_delete_secret(ref_to_delete)

        self._uow.add_post_commit_hook(_cleanup_retired_secret)

    async def execute(
        self,
        tenant_id: str,
        connection_id: str,
        cmd: UpdateSftpConnectionCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[SftpConnection, EdiError]:
        connection = await self._uow.sftp_connections.get_by_id(tenant_id, connection_id)
        if connection is None:
            return Result.fail(SftpConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        pw_res = self._resolve_password(cmd)
        if pw_res.is_err:
            return Result.fail(pw_res.unwrap_err())
        encrypted_password = pw_res.unwrap()

        previous_vault_ref = connection.credentials_vault_ref
        newly_stored_ref: str | None = None
        try:
            ref_res = await self._resolve_vault_ref(cmd)
            if ref_res.is_err:
                return Result.fail(ref_res.unwrap_err())
            next_vault_ref, newly_stored_ref = ref_res.unwrap()

            upd_res = connection.update(
                name=cmd.name,
                environment=cmd.environment,
                host=cmd.host,
                port=cmd.port,
                username=cmd.username,
                host_key=cmd.host_key,
                inbound_remote_path=cmd.inbound_remote_path,
                outbound_remote_path=cmd.outbound_remote_path,
                password_encrypted=encrypted_password,
                credentials_vault_ref=next_vault_ref,
                active=cmd.active,
                idempotency_key=idempotency_key,
            )
            if upd_res.is_err:
                await self._safe_delete_secret(newly_stored_ref)
                return Result.fail(upd_res.unwrap_err())

            await self._uow.sftp_connections.save(connection)
        except Exception:
            await self._safe_delete_secret(newly_stored_ref)
            logger.exception(
                "sftp_connection_update_failed",
                tenant_id=tenant_id,
                sftp_connection_id=connection_id,
            )
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.INTERNAL_ERROR,
                    message="Failed to update SFTP connection.",
                )
            )

        self._schedule_retired_secret_cleanup(previous_vault_ref, connection.credentials_vault_ref)

        logger.info(
            "sftp_connection_updated",
            tenant_id=tenant_id,
            sftp_connection_id=connection.id,
        )
        return Result.ok(connection)

    async def _safe_delete_secret(self, vault_ref: str | None) -> None:
        if not vault_ref or self._secret_store is None:
            return
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception("sftp_connection_secret_cleanup_failed", vault_ref=vault_ref)
