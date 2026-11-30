"""Unit Tests for X.509 PEM Certificate Inspection & Validation."""

from __future__ import annotations

from edi.adapters.outbound.security.certificates import (
    CryptographyCertificateGeneratorAdapter,
    CryptographyCertificateInspectorAdapter,
)
from edi.domain.exceptions import EdiErrorCode


def test_inspect_valid_generated_certificate_extracts_metadata() -> None:
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    _priv_bytes, cert_bytes = gen.generate_self_signed_cert("GREATLAKES_AS2")

    res = inspector.inspect_pem_certificate(cert_bytes.decode("utf-8"))
    assert res.is_ok
    meta = res.unwrap()
    assert meta.subject_cn == "GREATLAKES_AS2"
    assert len(meta.sha256_fingerprint) > 16
    assert not meta.is_expired()


def test_inspect_rejects_private_key_pem() -> None:
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    priv_bytes, _cert_bytes = gen.generate_self_signed_cert("GREATLAKES_AS2")

    res = inspector.inspect_pem_certificate(priv_bytes.decode("utf-8"))
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE


def test_inspect_rejects_malformed_pem() -> None:
    inspector = CryptographyCertificateInspectorAdapter()
    res = inspector.inspect_pem_certificate("not-a-valid-certificate")
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE


def test_validate_keypair_match_succeeds_for_matching_pair() -> None:
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    priv_bytes, cert_bytes = gen.generate_self_signed_cert("ACME_AS2")

    res = inspector.validate_keypair_match(cert_bytes.decode("utf-8"), priv_bytes)
    assert res.is_ok
    assert res.unwrap().subject_cn == "ACME_AS2"


def test_validate_keypair_match_rejects_mismatched_private_key() -> None:
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    _priv_a, cert_a = gen.generate_self_signed_cert("ACME_A")
    priv_b, _cert_b = gen.generate_self_signed_cert("ACME_B")

    res = inspector.validate_keypair_match(cert_a.decode("utf-8"), priv_b)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE
    assert "cryptographically match" in res.unwrap_err().message


def test_validate_keypair_match_rejects_corrupted_private_key() -> None:
    gen = CryptographyCertificateGeneratorAdapter()
    inspector = CryptographyCertificateInspectorAdapter()
    _priv, cert_bytes = gen.generate_self_signed_cert("ACME_AS2")

    res = inspector.validate_keypair_match(cert_bytes.decode("utf-8"), b"not-a-private-key")
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_CERTIFICATE
