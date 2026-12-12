"""Use Case for live AS2 connection testing with RFC 4130 MDN disposition evaluation."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    As2ConnectionNotFoundEdiError,
    EdiError,
    EdiErrorCode,
    EdiPartnerError,
)
from edi.domain.partner.as2.protocol import evaluate_mdn_disposition
from edi.ports.outbound.as2_tester import AS2TesterPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class TestAs2ConnectionCmd:
    custom_payload: str | None = None


@dataclass(frozen=True)
class TestAs2ConnectionResult:
    success: bool
    mdn_disposition: str | None
    reason: str | None
    sent_payload: str | None
    raw_mdn: str | None


class TestAs2ConnectionUseCase:
    """Sends a live AS2 ping or custom payload and evaluates the partner's RFC 4130 MDN response."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        secret_store: SecretStorePort,
        as2_tester: AS2TesterPort,
    ) -> None:
        self._uow = uow
        self._secret_store = secret_store
        self._as2_tester = as2_tester

    async def execute(
        self,
        tenant_id: str,
        connection_id: str,
        cmd: TestAs2ConnectionCmd | None = None,
    ) -> Result[TestAs2ConnectionResult, EdiError]:
        # Release Control Plane DB connection immediately before secret-store & outbound HTTP calls.
        async with self._uow:
            pair = await self._uow.as2_connections.get_with_local_profile(tenant_id, connection_id)
        if pair is None:
            return Result.fail(As2ConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        conn, local_profile = pair

        local_priv_key: bytes | None = None
        if local_profile.private_key_vault_ref:
            try:
                local_priv_key = await self._secret_store.retrieve_secret(
                    local_profile.private_key_vault_ref
                )
            except Exception:
                logger.exception(
                    "as2_test_connection_secret_retrieval_failed",
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    local_profile_id=local_profile.id,
                )
                return Result.fail(
                    EdiPartnerError(
                        code=EdiErrorCode.INTERNAL_ERROR,
                        message="Failed to retrieve local AS2 signing key from secret store.",
                    )
                )

        local_cert = (
            local_profile.public_cert_pem.encode("utf-8") if local_profile.public_cert_pem else None
        )
        remote_enc_cert = (
            conn.effective_encryption_cert_pem.encode("utf-8")
            if conn.effective_encryption_cert_pem
            else None
        )

        transport_ok, detail, sent_payload, raw_mdn = await self._as2_tester.test_connection(
            remote_url=conn.remote_url,
            as2_from=local_profile.as2_id,
            as2_to=conn.remote_as2_id,
            local_private_key_pem=local_priv_key,
            local_cert_pem=local_cert,
            remote_cert_pem=remote_enc_cert,
            encryption_algorithm=conn.encryption_algorithm,
            signature_algorithm=conn.signature_algorithm,
            custom_payload=cmd.custom_payload if cmd else None,
        )
        if not transport_ok:
            return Result.ok(
                TestAs2ConnectionResult(
                    success=False,
                    mdn_disposition=None,
                    reason=detail,
                    sent_payload=sent_payload,
                    raw_mdn=raw_mdn,
                )
            )

        mdn_ok, mdn_disposition, mdn_reason = evaluate_mdn_disposition(detail)
        return Result.ok(
            TestAs2ConnectionResult(
                success=mdn_ok,
                mdn_disposition=mdn_disposition,
                reason=mdn_reason,
                sent_payload=sent_payload,
                raw_mdn=raw_mdn,
            )
        )
