"""Use Case for rotating a remote partner's signing or encryption certificate on an As2Connection."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    As2ConnectionNotFoundEdiError,
    EdiError,
    EdiValidationError,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.enums import RemoteCertSlot
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class RotateAs2ConnectionCertCmd:
    cert_pem: str
    slot: str = RemoteCertSlot.SIGNING.value


class RotateAs2ConnectionCertificateUseCase:
    """Validates and rotates a remote partner X.509 cert (signing or encryption slot) with rollover."""

    def __init__(
        self,
        uow: ControlPlaneUnitOfWorkPort,
        certificate_inspector: CertificateInspectorPort,
    ) -> None:
        self._uow = uow
        self._certificate_inspector = certificate_inspector

    async def execute(
        self,
        tenant_id: str,
        connection_id: str,
        cmd: RotateAs2ConnectionCertCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiError]:
        connection = await self._uow.as2_connections.get_by_id(tenant_id, connection_id)
        if connection is None:
            return Result.fail(As2ConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        try:
            slot = RemoteCertSlot(cmd.slot.strip().lower())
        except ValueError:
            return Result.fail(
                EdiValidationError.with_message(
                    f"Invalid certificate slot '{cmd.slot}'. Must be 'SIGNING' or 'ENCRYPTION'.",
                    details={"slot": cmd.slot},
                )
            )

        inspect_res = self._certificate_inspector.inspect_pem_certificate(cmd.cert_pem)
        if inspect_res.is_err:
            return Result.fail(inspect_res.unwrap_err())
        metadata = inspect_res.unwrap()

        if slot == RemoteCertSlot.ENCRYPTION:
            rot_res = connection.rotate_remote_encryption_cert(
                cert_pem=cmd.cert_pem,
                metadata=metadata,
                idempotency_key=idempotency_key,
            )
        else:
            rot_res = connection.rotate_remote_signing_cert(
                cert_pem=cmd.cert_pem,
                metadata=metadata,
                idempotency_key=idempotency_key,
            )
        if rot_res.is_err:
            return Result.fail(rot_res.unwrap_err())

        await self._uow.as2_connections.save(connection)

        logger.info(
            "as2_connection_cert_rotated",
            tenant_id=tenant_id,
            as2_connection_id=connection.id,
            slot=slot.value,
            fingerprint=metadata.sha256_fingerprint,
        )
        return Result.ok(connection)
