"""Explicit Column Mappers for Control Plane -> Data Plane Config Replication."""

from __future__ import annotations

from collections.abc import Mapping

from database.models import Webhook
from edi.adapters.outbound.database.models.control_plane import (
    As2Connection,
    EdiEnvelope,
    InboundRoute,
    LocalAs2Profile,
    OutboundRoute,
    PartnerAccount,
    SftpConnection,
    TradingPartner,
)


def map_local_as2_profile(entity: LocalAs2Profile) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "name": entity.name,
        "as2_id": entity.as2_id,
        "environment": entity.environment,
        "is_default": entity.is_default,
        "public_cert_pem": entity.public_cert_pem,
        "private_key_vault_ref": entity.private_key_vault_ref,
        "cert_fingerprint_sha256": entity.cert_fingerprint_sha256,
        "cert_serial_number": entity.cert_serial_number,
        "cert_subject_cn": entity.cert_subject_cn,
        "cert_not_before": entity.cert_not_before,
        "cert_not_after": entity.cert_not_after,
        "prev_public_cert_pem": entity.prev_public_cert_pem,
        "prev_private_key_vault_ref": entity.prev_private_key_vault_ref,
        "prev_cert_not_after": entity.prev_cert_not_after,
        "active": entity.active,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_trading_partner(entity: TradingPartner) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "name": entity.name,
        "status": entity.status,
        "contact_name": entity.contact_name,
        "contact_email": entity.contact_email,
        "functional_ack_mode": entity.functional_ack_mode,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_as2_connection(entity: As2Connection) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "trading_partner_id": entity.trading_partner_id,
        "local_profile_id": entity.local_profile_id,
        "name": entity.name,
        "environment": entity.environment,
        "remote_as2_id": entity.remote_as2_id,
        "remote_url": entity.remote_url,
        "remote_signing_cert_pem": entity.remote_signing_cert_pem,
        "prev_remote_signing_cert_pem": entity.prev_remote_signing_cert_pem,
        "signing_cert_fingerprint_sha256": entity.signing_cert_fingerprint_sha256,
        "signing_cert_not_after": entity.signing_cert_not_after,
        "remote_encryption_cert_pem": entity.remote_encryption_cert_pem,
        "prev_remote_encryption_cert_pem": entity.prev_remote_encryption_cert_pem,
        "encryption_cert_fingerprint_sha256": entity.encryption_cert_fingerprint_sha256,
        "encryption_cert_not_after": entity.encryption_cert_not_after,
        "encryption_algorithm": entity.encryption_algorithm,
        "signature_algorithm": entity.signature_algorithm,
        "mdn_mode": entity.mdn_mode,
        "mdn_signing_algorithm": entity.mdn_signing_algorithm,
        "async_mdn_url": entity.async_mdn_url,
        "compression_enabled": entity.compression_enabled,
        "require_signed_inbound": entity.require_signed_inbound,
        "require_encrypted_inbound": entity.require_encrypted_inbound,
        "outbound_auth_vault_ref": entity.outbound_auth_vault_ref,
        "active": entity.active,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_sftp_connection(entity: SftpConnection) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "trading_partner_id": entity.trading_partner_id,
        "name": entity.name,
        "environment": entity.environment,
        "host": entity.host,
        "port": entity.port,
        "username": entity.username,
        "host_key": entity.host_key,
        "inbound_remote_path": entity.inbound_remote_path,
        "outbound_remote_path": entity.outbound_remote_path,
        "password_encrypted": entity.password_encrypted,
        "credentials_vault_ref": entity.credentials_vault_ref,
        "active": entity.active,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_webhook(entity: Webhook) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "name": entity.name,
        "url": entity.url,
        "auth_header_vault_ref": entity.auth_header_vault_ref,
        "active": entity.active,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_edi_envelope(entity: EdiEnvelope) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "trading_partner_id": entity.trading_partner_id,
        "name": entity.name,
        "standard": entity.standard,
        "version": entity.version,
        "usage_indicator": entity.usage_indicator,
        "interchange_sender_qualifier": entity.interchange_sender_qualifier,
        "interchange_sender_id": entity.interchange_sender_id,
        "interchange_receiver_qualifier": entity.interchange_receiver_qualifier,
        "interchange_receiver_id": entity.interchange_receiver_id,
        "gs_sender_id": entity.gs_sender_id,
        "gs_receiver_id": entity.gs_receiver_id,
        "syntax_identifier": entity.syntax_identifier,
        "segment_terminator": entity.segment_terminator,
        "element_separator": entity.element_separator,
        "subelement_separator": entity.subelement_separator,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_partner_account(entity: PartnerAccount) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "trading_partner_id": entity.trading_partner_id,
        "account_id": entity.account_id,
        "name": entity.name,
        "status": entity.status,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_inbound_route(entity: InboundRoute) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "name": entity.name,
        "trading_partner_id": entity.trading_partner_id,
        "partner_account_id": entity.partner_account_id,
        "isa_sender_id": entity.isa_sender_id,
        "isa_receiver_id": entity.isa_receiver_id,
        "gs_sender_id": entity.gs_sender_id,
        "gs_receiver_id": entity.gs_receiver_id,
        "transaction_type": entity.transaction_type,
        "content_match_rule": entity.content_match_rule,
        "processing_mode": entity.processing_mode,
        "connection_type": entity.connection_type,
        "active": entity.active,
        "webhook_id": entity.webhook_id,
        "as2_connection_id": entity.as2_connection_id,
        "sftp_connection_id": entity.sftp_connection_id,
        "functional_ack_mode": entity.functional_ack_mode,
        "webhook_payload_format": entity.webhook_payload_format,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }


def map_outbound_route(entity: OutboundRoute) -> Mapping[str, object]:
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "trading_partner_id": entity.trading_partner_id,
        "partner_account_id": entity.partner_account_id,
        "name": entity.name,
        "transaction_type": entity.transaction_type,
        "edi_envelope_id": entity.edi_envelope_id,
        "connection_type": entity.connection_type,
        "active": entity.active,
        "as2_connection_id": entity.as2_connection_id,
        "sftp_connection_id": entity.sftp_connection_id,
        "created_at": entity.created_at,
        "updated_at": entity.updated_at,
    }
