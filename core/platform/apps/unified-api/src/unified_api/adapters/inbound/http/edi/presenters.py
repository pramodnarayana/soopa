"""Shared pure Domain -> HTTP DTO presenters and response helpers for EDI routers."""

from __future__ import annotations

import re
from datetime import datetime

import structlog
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import (
    As2CapabilitySpec,
    LocalAs2Profile,
    build_local_as2_endpoint_urls,
    get_local_as2_capabilities,
)
from edi.domain.partner.sftp.connection import SftpConnection
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort

from unified_api.adapters.inbound.http.edi.dtos.as2_connections import As2ConnectionResponse
from unified_api.adapters.inbound.http.edi.dtos.certificates import X509CertificateDetailPayload
from unified_api.adapters.inbound.http.edi.dtos.local_as2_profiles import (
    As2AlgorithmCapabilityPayload,
    As2StationCapabilitiesPayload,
    LocalAs2ProfileResponse,
)
from unified_api.adapters.inbound.http.edi.dtos.sftp_connections import SftpConnectionResponse

logger = structlog.get_logger(__name__)
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_-]+")


def safe_cert_filename(as2_id: str) -> str:
    """Return a header-safe ASCII `.cer` filename derived from an AS2 identifier."""
    sanitized = _SAFE_FILENAME_RE.sub("_", as2_id).strip("_-") or "as2-certificate"
    return f"{sanitized}.cer"


def to_capabilities_payload(
    spec: As2CapabilitySpec,
) -> As2StationCapabilitiesPayload:
    return As2StationCapabilitiesPayload(
        protocol_version=spec.protocol_version,
        message_format=spec.message_format,
        compression=spec.compression,
        transport_protocols=list(spec.transport_protocols),
        encryption_algorithms=[
            As2AlgorithmCapabilityPayload(
                code=item.code,
                label=item.label,
                recommended=item.recommended,
                legacy=item.legacy,
            )
            for item in spec.encryption_algorithms
        ],
        signature_algorithms=[
            As2AlgorithmCapabilityPayload(
                code=item.code,
                label=item.label,
                recommended=item.recommended,
                legacy=item.legacy,
            )
            for item in spec.signature_algorithms
        ],
        mdn_modes=[
            As2AlgorithmCapabilityPayload(
                code=item.code,
                label=item.label,
                recommended=item.recommended,
                legacy=item.legacy,
            )
            for item in spec.mdn_modes
        ],
        mdn_signing_algorithms=[
            As2AlgorithmCapabilityPayload(
                code=item.code,
                label=item.label,
                recommended=item.recommended,
                legacy=item.legacy,
            )
            for item in spec.mdn_signing_algorithms
        ],
        mic_algorithms=list(spec.mic_algorithms),
    )


def _build_certificate_detail_payload(
    pem: str | None,
    cert_inspector: CertificateInspectorPort | None,
    *,
    fallback_fingerprint: str | None = None,
    fallback_not_after: datetime | None = None,
    context_label: str = "x509",
) -> X509CertificateDetailPayload | None:
    if not pem:
        return None
    if cert_inspector is not None:
        inspect_res = cert_inspector.inspect_pem_certificate(pem)
        if inspect_res.is_ok:
            meta = inspect_res.unwrap()
            return X509CertificateDetailPayload(
                pem=pem,
                sha256_fingerprint=meta.sha256_fingerprint,
                serial_number=meta.serial_number,
                subject_cn=meta.subject_cn,
                not_before=meta.not_before,
                not_after=meta.not_after,
            )
        logger.error(
            "x509_certificate_inspection_fallback",
            context_label=context_label,
            error=inspect_res.unwrap_err().message,
        )
    return X509CertificateDetailPayload(
        pem=pem,
        sha256_fingerprint=fallback_fingerprint,
        not_after=fallback_not_after,
    )


def to_local_as2_profile_response(
    profile: LocalAs2Profile,
    *,
    tenant_slug: str,
    as2_base_domain: str,
    local_http_port: int | None,
    cert_inspector: CertificateInspectorPort | None = None,
) -> LocalAs2ProfileResponse:
    urls = build_local_as2_endpoint_urls(
        tenant_slug,
        as2_base_domain,
        environment=profile.environment,
        local_http_port=local_http_port,
    )
    capabilities = to_capabilities_payload(get_local_as2_capabilities())
    rollover_certificate = _build_certificate_detail_payload(
        profile.prev_public_cert_pem,
        cert_inspector,
        fallback_not_after=profile.prev_cert_not_after,
    )
    return LocalAs2ProfileResponse(
        id=profile.id,
        tenant_id=profile.tenant_id,
        name=profile.name,
        as2_id=profile.as2_id,
        environment=profile.environment.value,
        is_default=profile.is_default,
        as2_url=urls.https_url,
        as2_http_url=urls.http_url,
        public_cert_pem=profile.public_cert_pem,
        cert_fingerprint_sha256=profile.cert_fingerprint_sha256,
        cert_serial_number=profile.cert_serial_number,
        cert_subject_cn=profile.cert_subject_cn,
        cert_not_before=profile.cert_not_before,
        cert_not_after=profile.cert_not_after,
        has_rollover_cert=bool(profile.prev_public_cert_pem or profile.prev_private_key_vault_ref),
        prev_cert_not_after=profile.prev_cert_not_after,
        rollover_certificate=rollover_certificate,
        capabilities=capabilities,
        active=profile.active,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def _same_pem(a: str | None, b: str | None) -> bool:
    return bool(a and b and a.strip() == b.strip())


def to_as2_connection_response(
    conn: As2Connection,
    *,
    cert_inspector: CertificateInspectorPort | None = None,
) -> As2ConnectionResponse:
    signing_certificate = _build_certificate_detail_payload(
        conn.remote_signing_cert_pem,
        cert_inspector,
        fallback_fingerprint=conn.signing_cert_fingerprint_sha256,
        fallback_not_after=conn.signing_cert_not_after,
        context_label="remote_signing_cert",
    )
    encryption_certificate = (
        signing_certificate
        if _same_pem(conn.remote_encryption_cert_pem, conn.remote_signing_cert_pem)
        else _build_certificate_detail_payload(
            conn.remote_encryption_cert_pem,
            cert_inspector,
            fallback_fingerprint=conn.encryption_cert_fingerprint_sha256,
            fallback_not_after=conn.encryption_cert_not_after,
            context_label="remote_encryption_cert",
        )
    )
    prev_signing_certificate = _build_certificate_detail_payload(
        conn.prev_remote_signing_cert_pem,
        cert_inspector,
        context_label="prev_remote_signing_cert",
    )
    prev_encryption_certificate = (
        prev_signing_certificate
        if _same_pem(conn.prev_remote_encryption_cert_pem, conn.prev_remote_signing_cert_pem)
        else _build_certificate_detail_payload(
            conn.prev_remote_encryption_cert_pem,
            cert_inspector,
            context_label="prev_remote_encryption_cert",
        )
    )
    return As2ConnectionResponse(
        id=conn.id,
        tenant_id=conn.tenant_id,
        trading_partner_id=conn.trading_partner_id,
        local_profile_id=conn.local_profile_id,
        name=conn.name,
        environment=conn.environment.value,
        remote_as2_id=conn.remote_as2_id,
        remote_url=conn.remote_url,
        has_remote_signing_cert=bool(conn.remote_signing_cert_pem),
        has_prev_remote_signing_cert=bool(conn.prev_remote_signing_cert_pem),
        signing_cert_fingerprint_sha256=conn.signing_cert_fingerprint_sha256,
        signing_cert_not_after=conn.signing_cert_not_after,
        has_remote_encryption_cert=bool(conn.remote_encryption_cert_pem),
        has_prev_remote_encryption_cert=bool(conn.prev_remote_encryption_cert_pem),
        encryption_cert_fingerprint_sha256=conn.encryption_cert_fingerprint_sha256,
        encryption_cert_not_after=conn.encryption_cert_not_after,
        signing_certificate=signing_certificate,
        prev_signing_certificate=prev_signing_certificate,
        encryption_certificate=encryption_certificate,
        prev_encryption_certificate=prev_encryption_certificate,
        encryption_algorithm=conn.encryption_algorithm,
        signature_algorithm=conn.signature_algorithm,
        mdn_mode=conn.mdn_mode,
        mdn_signing_algorithm=conn.mdn_signing_algorithm,
        async_mdn_url=conn.async_mdn_url,
        compression_enabled=conn.compression_enabled,
        require_signed_inbound=conn.require_signed_inbound,
        require_encrypted_inbound=conn.require_encrypted_inbound,
        active=conn.active,
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


def to_sftp_connection_response(conn: SftpConnection) -> SftpConnectionResponse:
    return SftpConnectionResponse(
        id=conn.id,
        tenant_id=conn.tenant_id,
        trading_partner_id=conn.trading_partner_id,
        name=conn.name,
        environment=conn.environment.value,
        host=conn.host,
        port=conn.port,
        username=conn.username,
        host_key=conn.host_key,
        inbound_remote_path=conn.inbound_remote_path,
        outbound_remote_path=conn.outbound_remote_path,
        has_password=bool(conn.password_encrypted),
        has_credentials_vault_ref=bool(conn.credentials_vault_ref),
        active=conn.active,
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )
