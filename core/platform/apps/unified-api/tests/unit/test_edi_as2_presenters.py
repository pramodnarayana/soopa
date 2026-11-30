"""Unit tests for EDI AS2 HTTP presenters exposing public X.509 certificate metadata."""

from __future__ import annotations

from edi.adapters.outbound.security.certificates import (
    CryptographyCertificateGeneratorAdapter,
    CryptographyCertificateInspectorAdapter,
)
from edi.domain.partner.as2.connection import As2Connection

from unified_api.adapters.inbound.http.edi.presenters import to_as2_connection_response


def test_as2_connection_presenter_populates_active_signing_certificate_metadata() -> None:
    generator = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    _private_key_pem, cert_pem_bytes = generator.generate_self_signed_cert(
        common_name="as2.partner.example"
    )
    cert_pem = cert_pem_bytes.decode("utf-8")
    meta = inspector.inspect_pem_certificate(cert_pem).unwrap()

    conn = As2Connection.create(
        tenant_id="ten_test",
        trading_partner_id="tp_test",
        local_profile_id="as2p_test",
        name="Partner AS2",
        remote_as2_id="PARTNER_AS2",
        remote_url="https://as2.partner.example/receive",
        remote_signing_cert_pem=cert_pem,
        signing_cert_metadata=meta,
    ).unwrap()

    dto = to_as2_connection_response(conn, cert_inspector=inspector)

    assert dto.has_remote_signing_cert is True
    assert dto.signing_certificate is not None
    assert dto.signing_certificate.subject_cn == "as2.partner.example"
    assert dto.signing_certificate.serial_number == meta.serial_number
    assert dto.signing_certificate.sha256_fingerprint == meta.sha256_fingerprint
    assert dto.signing_certificate.not_before is not None
    assert dto.signing_certificate.not_after is not None
    assert "BEGIN CERTIFICATE" in dto.signing_certificate.pem
    assert "PRIVATE KEY" not in dto.signing_certificate.pem


def test_as2_connection_presenter_populates_rollover_certificate_metadata() -> None:
    generator = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    _priv1, cert1_bytes = generator.generate_self_signed_cert(common_name="old.partner.example")
    _priv2, cert2_bytes = generator.generate_self_signed_cert(common_name="new.partner.example")
    cert1_pem = cert1_bytes.decode("utf-8")
    cert2_pem = cert2_bytes.decode("utf-8")
    meta1 = inspector.inspect_pem_certificate(cert1_pem).unwrap()
    meta2 = inspector.inspect_pem_certificate(cert2_pem).unwrap()

    conn = As2Connection.create(
        tenant_id="ten_test",
        trading_partner_id="tp_test",
        local_profile_id="as2p_test",
        name="Partner AS2",
        remote_as2_id="PARTNER_AS2",
        remote_url="https://as2.partner.example/receive",
        remote_signing_cert_pem=cert1_pem,
        signing_cert_metadata=meta1,
    ).unwrap()
    conn.rotate_remote_signing_cert(
        cert_pem=cert2_pem,
        metadata=meta2,
    ).unwrap()

    dto = to_as2_connection_response(conn, cert_inspector=inspector)

    assert dto.has_prev_remote_signing_cert is True
    assert dto.signing_certificate is not None
    assert dto.signing_certificate.subject_cn == "new.partner.example"
    assert dto.prev_signing_certificate is not None
    assert dto.prev_signing_certificate.subject_cn == "old.partner.example"
    assert dto.prev_signing_certificate.sha256_fingerprint == meta1.sha256_fingerprint


def test_as2_connection_presenter_reuses_shared_certificate_payload() -> None:
    generator = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    _priv, cert_bytes = generator.generate_self_signed_cert(common_name="shared.partner.example")
    cert_pem = cert_bytes.decode("utf-8")
    meta = inspector.inspect_pem_certificate(cert_pem).unwrap()

    conn = As2Connection.create(
        tenant_id="ten_test",
        trading_partner_id="tp_test",
        local_profile_id="as2p_test",
        name="Partner AS2",
        remote_as2_id="PARTNER_AS2",
        remote_url="https://as2.partner.example/receive",
        remote_signing_cert_pem=cert_pem,
        signing_cert_metadata=meta,
        remote_encryption_cert_pem=cert_pem,
        encryption_cert_metadata=meta,
    ).unwrap()

    dto = to_as2_connection_response(conn, cert_inspector=inspector)

    assert dto.signing_certificate is not None
    assert dto.encryption_certificate is not None
    assert dto.signing_certificate == dto.encryption_certificate
