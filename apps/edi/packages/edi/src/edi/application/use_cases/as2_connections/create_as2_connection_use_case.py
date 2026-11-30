"""Use Case for creating a bilateral As2Connection attached to a TradingPartner."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    As2ConnectionAlreadyExistsEdiError,
    EdiError,
    LocalAs2ProfileNotFoundEdiError,
    TradingPartnerNotFoundEdiError,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.enums import (
    EncryptionAlgorithm,
    MdnMode,
    MdnSigningAlgorithm,
    SignatureAlgorithm,
)
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.security.certificate import X509CertificateMetadata
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateAs2ConnectionCmd:
    trading_partner_id: str
    local_profile_id: str
    name: str
    remote_as2_id: str
    remote_url: str
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    remote_signing_cert_pem: str | None = None
    remote_encryption_cert_pem: str | None = None
    encryption_algorithm: str = EncryptionAlgorithm.AES256.value
    signature_algorithm: str = SignatureAlgorithm.SHA256.value
    mdn_mode: str = MdnMode.SYNC.value
    mdn_signing_algorithm: str = MdnSigningAlgorithm.SHA256.value
    async_mdn_url: str | None = None
    compression_enabled: bool = False
    require_signed_inbound: bool = True
    require_encrypted_inbound: bool = True
    outbound_auth_vault_ref: str | None = None
    active: bool = True


class CreateAs2ConnectionUseCase:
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
        cmd: CreateAs2ConnectionCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[As2Connection, EdiError]:
        partner = await self._uow.trading_partners.get_by_id(tenant_id, cmd.trading_partner_id)
        if partner is None:
            return Result.fail(
                TradingPartnerNotFoundEdiError.for_id(cmd.trading_partner_id, tenant_id)
            )

        local_profile = await self._uow.local_as2_profiles.get_by_id(
            tenant_id, cmd.local_profile_id
        )
        if local_profile is None:
            return Result.fail(
                LocalAs2ProfileNotFoundEdiError.for_id(cmd.local_profile_id, tenant_id)
            )

        signing_meta: X509CertificateMetadata | None = None
        if cmd.remote_signing_cert_pem and cmd.remote_signing_cert_pem.strip():
            sig_res = self._certificate_inspector.inspect_pem_certificate(
                cmd.remote_signing_cert_pem
            )
            if sig_res.is_err:
                return Result.fail(sig_res.unwrap_err())
            signing_meta = sig_res.unwrap()

        enc_meta: X509CertificateMetadata | None = None
        if cmd.remote_encryption_cert_pem and cmd.remote_encryption_cert_pem.strip():
            enc_res = self._certificate_inspector.inspect_pem_certificate(
                cmd.remote_encryption_cert_pem
            )
            if enc_res.is_err:
                return Result.fail(enc_res.unwrap_err())
            enc_meta = enc_res.unwrap()

        create_res = As2Connection.create(
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
            local_profile_id=local_profile.id,
            name=cmd.name,
            environment=cmd.environment,
            remote_as2_id=cmd.remote_as2_id,
            remote_url=cmd.remote_url,
            remote_signing_cert_pem=cmd.remote_signing_cert_pem,
            signing_cert_metadata=signing_meta,
            remote_encryption_cert_pem=cmd.remote_encryption_cert_pem,
            encryption_cert_metadata=enc_meta,
            encryption_algorithm=cmd.encryption_algorithm,
            signature_algorithm=cmd.signature_algorithm,
            mdn_mode=cmd.mdn_mode,
            mdn_signing_algorithm=cmd.mdn_signing_algorithm,
            async_mdn_url=cmd.async_mdn_url,
            compression_enabled=cmd.compression_enabled,
            require_signed_inbound=cmd.require_signed_inbound,
            require_encrypted_inbound=cmd.require_encrypted_inbound,
            outbound_auth_vault_ref=cmd.outbound_auth_vault_ref,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if create_res.is_err:
            return Result.fail(create_res.unwrap_err())

        connection = create_res.unwrap()
        try:
            await self._uow.as2_connections.save(connection)
        except DuplicateEntityError:
            return Result.fail(
                As2ConnectionAlreadyExistsEdiError.for_pair(
                    local_profile_id=local_profile.id,
                    remote_as2_id=connection.remote_as2_id,
                    tenant_id=tenant_id,
                )
            )

        logger.info(
            "as2_connection_created",
            tenant_id=tenant_id,
            as2_connection_id=connection.id,
            trading_partner_id=partner.id,
            local_profile_id=local_profile.id,
        )
        return Result.ok(connection)
