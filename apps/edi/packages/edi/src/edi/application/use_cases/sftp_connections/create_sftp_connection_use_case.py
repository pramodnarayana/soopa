"""Use Case for creating an SftpConnection attached to a TradingPartner."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from security.ports.cipher_port import CipherPort
from seedwork.domain.exceptions import Result

from edi.config.constants import SecretCategory
from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    EdiValidationError,
    TradingPartnerNotFoundEdiError,
)
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.partner.sftp.connection import SftpConnection
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateSftpConnectionCmd:
    """Command DTO for creating an SFTP connection — NEVER accepts raw vault references."""

    trading_partner_id: str
    name: str
    host: str
    username: str
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    port: int = 22
    host_key: str | None = None
    inbound_remote_path: str | None = None
    outbound_remote_path: str | None = None
    password: str | None = None
    private_key_pem: str | None = None
    active: bool = True


class CreateSftpConnectionUseCase:
    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        field_encryption: CipherPort | None = None,
        secret_store: SecretStorePort | None = None,
    ) -> None:
        self._uow = uow
        self._field_encryption = field_encryption
        self._secret_store = secret_store

    async def execute(
        self,
        tenant_id: str,
        cmd: CreateSftpConnectionCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[SftpConnection, EdiError]:
        partner = await self._uow.trading_partners.get_by_id(tenant_id, cmd.trading_partner_id)
        if partner is None:
            return Result.fail(
                TradingPartnerNotFoundEdiError.for_id(cmd.trading_partner_id, tenant_id)
            )

        has_password = bool(cmd.password and cmd.password.strip())
        has_private_key = bool(cmd.private_key_pem and cmd.private_key_pem.strip())
        if has_password and has_private_key:
            return Result.fail(
                EdiValidationError.with_message(
                    "SFTP connection cannot specify both a password and an SSH private key."
                )
            )

        encrypted_password: str | None = None
        if has_password and cmd.password is not None:
            if self._field_encryption is None:
                return Result.fail(
                    EdiValidationError.with_message(
                        "Field encryption adapter is required when setting an SFTP password."
                    )
                )
            encrypted_password = self._field_encryption.encrypt_str(cmd.password)

        vault_ref: str | None = None
        try:
            if has_private_key and cmd.private_key_pem is not None:
                if self._secret_store is None:
                    return Result.fail(
                        EdiValidationError.with_message(
                            "Secret store is required when configuring an SFTP SSH private key."
                        )
                    )
                vault_ref = await self._secret_store.store_private_key(
                    private_key_pem=cmd.private_key_pem.strip().encode("utf-8"),
                    category=SecretCategory.CREDENTIAL,
                )

            create_res = SftpConnection.create(
                tenant_id=tenant_id,
                trading_partner_id=partner.id,
                name=cmd.name,
                environment=cmd.environment,
                host=cmd.host,
                port=cmd.port,
                username=cmd.username,
                host_key=cmd.host_key,
                inbound_remote_path=cmd.inbound_remote_path,
                outbound_remote_path=cmd.outbound_remote_path,
                password_encrypted=encrypted_password,
                credentials_vault_ref=vault_ref,
                active=cmd.active,
                idempotency_key=idempotency_key,
            )
            if create_res.is_err:
                await self._safe_delete_secret(vault_ref)
                return Result.fail(create_res.unwrap_err())

            connection = create_res.unwrap()
            await self._uow.sftp_connections.save(connection)
        except Exception:
            await self._safe_delete_secret(vault_ref)
            logger.exception(
                "sftp_connection_create_failed",
                tenant_id=tenant_id,
                trading_partner_id=partner.id,
            )
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.INTERNAL_ERROR,
                    message="Failed to create SFTP connection.",
                )
            )

        logger.info(
            "sftp_connection_created",
            tenant_id=tenant_id,
            sftp_connection_id=connection.id,
            trading_partner_id=partner.id,
        )
        return Result.ok(connection)

    async def _safe_delete_secret(self, vault_ref: str | None) -> None:
        if not vault_ref or self._secret_store is None:
            return
        try:
            await self._secret_store.delete_secret(vault_ref)
        except Exception:
            logger.exception("sftp_connection_orphan_secret_cleanup_failed", vault_ref=vault_ref)
