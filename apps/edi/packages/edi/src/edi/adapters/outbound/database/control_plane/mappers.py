"""Explicit ORM -> Domain mappers for Control Plane AS2 models (zero adapter-to-adapter coupling)."""

from __future__ import annotations

from edi.adapters.outbound.database.models.control_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.control_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment


def local_as2_profile_to_domain(record: OrmLocalAs2Profile) -> LocalAs2Profile:
    """Explicitly map a Control Plane LocalAs2Profile ORM record to its domain aggregate."""
    return LocalAs2Profile(
        id=record.id,
        tenant_id=record.tenant_id,
        name=record.name,
        as2_id=record.as2_id,
        environment=PartnerEnvironment(record.environment),
        is_default=record.is_default,
        public_cert_pem=record.public_cert_pem,
        private_key_vault_ref=record.private_key_vault_ref,
        cert_fingerprint_sha256=record.cert_fingerprint_sha256,
        cert_serial_number=record.cert_serial_number,
        cert_subject_cn=record.cert_subject_cn,
        cert_not_before=record.cert_not_before,
        cert_not_after=record.cert_not_after,
        prev_public_cert_pem=record.prev_public_cert_pem,
        prev_private_key_vault_ref=record.prev_private_key_vault_ref,
        prev_cert_not_after=record.prev_cert_not_after,
        active=record.active,
        created_at=record.created_at,
        updated_at=record.updated_at,
        deleted_at=record.deleted_at,
    )


def as2_connection_to_domain(record: OrmAs2Connection) -> As2Connection:
    """Explicitly map a Control Plane As2Connection ORM record to its domain aggregate."""
    return As2Connection(
        id=record.id,
        tenant_id=record.tenant_id,
        trading_partner_id=record.trading_partner_id,
        local_profile_id=record.local_profile_id,
        name=record.name,
        environment=PartnerEnvironment(record.environment),
        remote_as2_id=record.remote_as2_id,
        remote_url=record.remote_url,
        remote_signing_cert_pem=record.remote_signing_cert_pem,
        prev_remote_signing_cert_pem=record.prev_remote_signing_cert_pem,
        signing_cert_fingerprint_sha256=record.signing_cert_fingerprint_sha256,
        signing_cert_not_after=record.signing_cert_not_after,
        remote_encryption_cert_pem=record.remote_encryption_cert_pem,
        prev_remote_encryption_cert_pem=record.prev_remote_encryption_cert_pem,
        encryption_cert_fingerprint_sha256=record.encryption_cert_fingerprint_sha256,
        encryption_cert_not_after=record.encryption_cert_not_after,
        encryption_algorithm=record.encryption_algorithm,
        signature_algorithm=record.signature_algorithm,
        mdn_mode=record.mdn_mode,
        mdn_signing_algorithm=record.mdn_signing_algorithm,
        async_mdn_url=record.async_mdn_url,
        compression_enabled=record.compression_enabled,
        require_signed_inbound=record.require_signed_inbound,
        require_encrypted_inbound=record.require_encrypted_inbound,
        outbound_auth_vault_ref=record.outbound_auth_vault_ref,
        active=record.active,
        created_at=record.created_at,
        updated_at=record.updated_at,
        deleted_at=record.deleted_at,
    )
