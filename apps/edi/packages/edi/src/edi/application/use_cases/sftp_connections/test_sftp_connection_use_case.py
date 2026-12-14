"""Use Case for live SFTP connection testing (saved connections & ad-hoc parameters)."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from security.ports.cipher_port import CipherPort
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
    SftpConnectionNotFoundEdiError,
)
from edi.ports.outbound.sftp_tester import SftpTesterPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class TestAdHocSftpParamsCmd:
    """Ad-hoc SFTP test parameters — NEVER accepts raw vault references."""

    host: str
    port: int
    username: str
    password: str | None = None
    private_key_pem: str | None = None


@dataclass(frozen=True)
class TestSftpConnectionResult:
    success: bool
    reason: str | None = None


class TestSftpConnectionUseCase:
    """Tests connectivity against either a saved tenant-scoped SftpConnection or ad-hoc params."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort | None,
        sftp_tester: SftpTesterPort,
        field_encryption: CipherPort | None = None,
        secret_store: SecretStorePort | None = None,
    ) -> None:
        self._uow = uow
        self._sftp_tester = sftp_tester
        self._field_encryption = field_encryption
        self._secret_store = secret_store

    async def execute_ad_hoc(
        self, cmd: TestAdHocSftpParamsCmd
    ) -> Result[TestSftpConnectionResult, EdiError]:
        ok, reason = await self._sftp_tester.test_connection(
            host=cmd.host,
            port=cmd.port,
            username=cmd.username,
            password=cmd.password,
            client_key_string=cmd.private_key_pem,
        )
        return Result.ok(TestSftpConnectionResult(success=ok, reason=reason))

    async def execute_saved(
        self, tenant_id: str, connection_id: str
    ) -> Result[TestSftpConnectionResult, EdiError]:
        if self._uow is None or self._field_encryption is None or self._secret_store is None:
            raise RuntimeError(
                "execute_saved requires uow, field_encryption, and secret_store dependencies."
            )
        conn = await self._uow.sftp_connections.get_by_id(tenant_id, connection_id)
        if conn is None:
            return Result.fail(SftpConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        password: str | None = None
        if conn.password_encrypted:
            try:
                password = self._field_encryption.decrypt_str(conn.password_encrypted)
            except Exception:
                logger.exception(
                    "sftp_test_connection_password_decrypt_failed",
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                )
                return Result.fail(
                    EdiPartnerError(
                        code=EdiErrorCode.INTERNAL_ERROR,
                        message="Failed to decrypt SFTP password for connection test.",
                    )
                )

        client_key: str | None = None
        if conn.credentials_vault_ref:
            try:
                client_key = await self._secret_store.get_secret(conn.credentials_vault_ref)
            except Exception:
                logger.exception(
                    "sftp_test_connection_secret_retrieval_failed",
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                )
                return Result.fail(
                    EdiPartnerError(
                        code=EdiErrorCode.INTERNAL_ERROR,
                        message="Failed to retrieve SFTP SSH key from secret store.",
                    )
                )

        ok, reason = await self._sftp_tester.test_connection(
            host=conn.host,
            port=conn.port,
            username=conn.username,
            password=password,
            client_key_string=client_key,
        )
        return Result.ok(TestSftpConnectionResult(success=ok, reason=reason))
